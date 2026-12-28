"""Cross-platform Steam installation and screenshot discovery (Linux & Windows)."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import VIDEO_CACHE_DIR, load_config, load_game_name_cache, save_game_name_cache
from .vdf_parser import parse_vdf_file

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}


@dataclass
class ScreenshotInfo:
    id: str
    filename: str
    path: str
    thumbnail_path: str | None
    game_id: str
    game_name: str
    account_id: str
    size_bytes: int
    created_at: float
    width: int | None = None
    height: int | None = None
    caption: str = ""
    media_type: str = "image"  # "image" | "video"
    duration_seconds: float | None = None
    clip_video_dir: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "filename": self.filename,
            "path": self.path,
            "has_thumbnail": self.thumbnail_path is not None,
            "game_id": self.game_id,
            "game_name": self.game_name,
            "account_id": self.account_id,
            "size_bytes": self.size_bytes,
            "created_at": self.created_at,
            "created_iso": datetime.fromtimestamp(self.created_at, tz=timezone.utc).isoformat(),
            "width": self.width,
            "height": self.height,
            "caption": self.caption,
            "media_type": self.media_type,
            "duration_seconds": self.duration_seconds,
        }


@dataclass
class GameInfo:
    game_id: str
    name: str
    is_shortcut: bool
    screenshot_count: int
    total_size_bytes: int
    latest_timestamp: float
    account_ids: list[str]
    screenshot_dirs: list[str]
    local_header_path: str | None = None
    cdn_header_url: str | None = None
    video_count: int = 0
    fallback_thumb_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "game_id": self.game_id,
            "name": self.name,
            "is_shortcut": self.is_shortcut,
            "screenshot_count": self.screenshot_count,
            "video_count": self.video_count,
            "image_count": max(0, self.screenshot_count - self.video_count),
            "total_size_bytes": self.total_size_bytes,
            "latest_timestamp": self.latest_timestamp,
            "account_ids": self.account_ids,
            "screenshot_dirs": self.screenshot_dirs,
            "has_local_header": self.local_header_path is not None,
            "cdn_header_url": self.cdn_header_url,
            "fallback_thumb_id": self.fallback_thumb_id,
        }


@dataclass
class DiscoveryResult:
    platform_name: str
    steam_roots: list[str]
    accounts: list[dict[str, Any]]
    games: list[GameInfo]
    screenshots_by_id: dict[str, ScreenshotInfo] = field(default_factory=dict)
    screenshots_by_game: dict[str, list[ScreenshotInfo]] = field(default_factory=dict)
    game_headers: dict[str, str] = field(default_factory=dict)

    @property
    def total_screenshots(self) -> int:
        return len(self.screenshots_by_id)

    @property
    def total_videos(self) -> int:
        return sum(1 for s in self.screenshots_by_id.values() if s.media_type == "video")

    @property
    def total_size_bytes(self) -> int:
        return sum(s.size_bytes for s in self.screenshots_by_id.values())

    def summary_dict(self) -> dict[str, Any]:
        return {
            "platform": self.platform_name,
            "steam_roots": self.steam_roots,
            "accounts": self.accounts,
            "total_games": len(self.games),
            "total_screenshots": self.total_screenshots,
            "total_videos": self.total_videos,
            "ffmpeg_available": shutil.which("ffmpeg") is not None,
            "total_size_bytes": self.total_size_bytes,
            "games": [g.to_dict() for g in self.games],
        }


def _make_screenshot_id(path: Path) -> str:
    # deterministic hash of the resolved path so we never pass raw filesystem paths in URLs
    return hashlib.sha256(str(path.resolve()).encode("utf-8")).hexdigest()[:20]


def _is_shortcut_id(game_id: str) -> bool:
    # non-Steam shortcuts get 64-bit IDs above 2^32
    try:
        return int(game_id) > 0xFFFFFFFF
    except ValueError:
        return True


def _get_windows_registry_steam_paths() -> list[Path]:
    """Query Windows Registry for Steam installation paths (no-op on Linux/macOS)."""
    if sys.platform != "win32":
        return []
    paths: list[Path] = []
    try:
        import winreg  # type: ignore[import-not-found]

        reg_locations = [
            (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Valve\Steam", "InstallPath"),
        ]
        for hive, subkey, value_name in reg_locations:
            try:
                with winreg.OpenKey(hive, subkey) as key:
                    val, _ = winreg.QueryValueEx(key, value_name)
                    if val:
                        paths.append(Path(val))
            except OSError:
                continue
    except Exception:
        pass
    return paths


def find_steam_roots(custom_paths: list[str] | None = None) -> list[Path]:
    """Discover all valid Steam root directories on Linux, Windows, or Docker."""
    candidates: list[Path] = []

    env_steam = os.environ.get("STEAMVAULT_STEAM_PATH", "").strip()
    if env_steam:
        for raw in env_steam.split(os.pathsep):
            if raw.strip():
                candidates.append(Path(raw.strip()).expanduser())

    if custom_paths:
        for raw in custom_paths:
            if raw and raw.strip():
                candidates.append(Path(raw.strip()).expanduser())

    # Standard Docker mount point
    candidates.append(Path("/steam"))

    home = Path.home()
    if sys.platform == "win32":
        candidates.extend(_get_windows_registry_steam_paths())
        program_files_x86 = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
        program_files = os.environ.get("ProgramFiles", r"C:\Program Files")
        candidates.extend(
            [
                Path(program_files_x86) / "Steam",
                Path(program_files) / "Steam",
                Path(r"C:\Steam"),
                Path(r"D:\Steam"),
                Path(r"D:\Program Files (x86)\Steam"),
                Path(r"E:\Steam"),
            ]
        )
    else:
        # Linux (and macOS fallback)
        candidates.extend(
            [
                home / ".local" / "share" / "Steam",
                home / ".steam" / "steam",
                home / ".steam" / "debian-installation",
                home / ".var" / "app" / "com.valvesoftware.Steam" / ".local" / "share" / "Steam",
                home / "snap" / "steam" / "common" / ".local" / "share" / "Steam",
                home / "Library" / "Application Support" / "Steam",
            ]
        )

    seen: set[Path] = set()
    valid_roots: list[Path] = []
    for cand in candidates:
        try:
            if not cand.exists() or not cand.is_dir():
                continue
            # resolve symlinks (e.g. ~/.steam/steam -> ~/.local/share/Steam) so we don't scan twice
            resolved = cand.resolve()
            if resolved in seen:
                continue
            if (resolved / "userdata").is_dir() or (resolved / "steamapps").is_dir():
                seen.add(resolved)
                valid_roots.append(resolved)
        except OSError:
            continue

    return valid_roots


def _collect_installed_game_names(steam_roots: list[Path]) -> dict[str, str]:
    """Read libraryfolders.vdf and appmanifest_*.acf files to map appid -> name."""
    names: dict[str, str] = {}
    library_dirs: set[Path] = set()

    for root in steam_roots:
        steamapps = root / "steamapps"
        if steamapps.is_dir():
            library_dirs.add(steamapps)
            lib_vdf = steamapps / "libraryfolders.vdf"
            if lib_vdf.is_file():
                parsed = parse_vdf_file(lib_vdf)
                folders = parsed.get("libraryfolders") or parsed.get("LibraryFolders") or {}
                if isinstance(folders, dict):
                    for entry in folders.values():
                        if isinstance(entry, dict) and "path" in entry:
                            lib_path = Path(str(entry["path"])) / "steamapps"
                            if lib_path.is_dir():
                                library_dirs.add(lib_path)

    for lib_dir in library_dirs:
        try:
            for acf in lib_dir.glob("appmanifest_*.acf"):
                parsed = parse_vdf_file(acf)
                app_state = parsed.get("AppState") or parsed.get("appstate") or {}
                if isinstance(app_state, dict):
                    appid = str(app_state.get("appid", "")).strip()
                    name = str(app_state.get("name", "")).strip()
                    if appid and name:
                        names[appid] = name
        except OSError:
            continue

    return names


def _find_local_header(steam_roots: list[Path], game_id: str) -> str | None:
    """Locate cached Steam library header art, including Steam's newer hashed subfolders."""
    preferred_names = (
        "library_header.jpg",
        "header.jpg",
        "library_hero.jpg",
        "library_capsule.jpg",
        "library_600x900.jpg",
    )
    for root in steam_roots:
        cache_dir = root / "appcache" / "librarycache"
        if not cache_dir.is_dir():
            continue

        # check legacy flat files first
        for flat in (
            cache_dir / f"{game_id}_header.jpg",
            cache_dir / f"{game_id}_library_hero.jpg",
            cache_dir / f"{game_id}_library_600x900.jpg",
        ):
            if flat.is_file():
                return str(flat)

        # newer Steam clients store art under librarycache/<appid>/ or <appid>/<sha1>/
        game_cache = cache_dir / game_id
        if game_cache.is_dir():
            for fname in preferred_names:
                direct = game_cache / fname
                if direct.is_file():
                    return str(direct)
            for fname in preferred_names:
                for match in game_cache.glob(f"*/{fname}"):
                    if match.is_file():
                        return str(match)
    return None


def _fetch_steam_store_name(game_id: str) -> str | None:
    """Best-effort lookup of a Steam game's name via Steam Store public API."""
    if _is_shortcut_id(game_id):
        return None
    url = f"https://store.steampowered.com/api/appdetails?appids={game_id}&filters=basic"
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "SteamScreenshotManager/1.0"},
    )
    try:
        with urllib.request.urlopen(req, timeout=3.5) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        entry = data.get(str(game_id), {})
        if entry.get("success") and isinstance(entry.get("data"), dict):
            name = entry["data"].get("name")
            if name:
                return str(name)
    except Exception:
        pass
    return None


def _parse_account_persona(steam_root: Path, account_id: str) -> str | None:
    """Try to read the Steam account's persona name from localconfig.vdf."""
    local_cfg = steam_root / "userdata" / account_id / "config" / "localconfig.vdf"
    if not local_cfg.is_file():
        return None
    parsed = parse_vdf_file(local_cfg)
    store = parsed.get("UserLocalConfigStore") or {}
    if isinstance(store, dict):
        friends = store.get("friends") or {}
        if isinstance(friends, dict):
            name = friends.get("PersonaName")
            if name:
                return str(name)
    return None


def _parse_iso_duration(val: str) -> float | None:
    """Parse ISO-8601 duration like PT3M48.971S or PT1H2M5S into seconds."""
    m = re.match(r"^PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+(?:\.\d+)?)S)?$", val.strip())
    if not m:
        return None
    hours = float(m.group(1) or 0)
    minutes = float(m.group(2) or 0)
    seconds = float(m.group(3) or 0)
    return hours * 3600 + minutes * 60 + seconds


def _parse_mpd_metadata(mpd_path: Path) -> tuple[float | None, int | None, int | None]:
    """Read duration, width, and height from a Steam Game Recording session.mpd."""
    try:
        tree = ET.parse(mpd_path)
        root = tree.getroot()
        duration = _parse_iso_duration(root.attrib.get("mediaPresentationDuration", ""))
        width: int | None = None
        height: int | None = None
        for elem in root.iter():
            tag = elem.tag.split("}")[-1]
            if tag == "AdaptationSet" and elem.attrib.get("contentType") == "video":
                w = elem.attrib.get("maxWidth")
                h = elem.attrib.get("maxHeight")
                if w and w.isdigit():
                    width = int(w)
                if h and h.isdigit():
                    height = int(h)
                break
        return duration, width, height
    except Exception:
        return None, None, None


def _parse_clip_timestamp(name: str) -> float | None:
    m = re.search(r"(\d{8})_(\d{6})", name)
    if not m:
        return None
    try:
        dt = datetime.strptime(f"{m.group(1)}{m.group(2)}", "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except ValueError:
        return None


def export_steam_clip_to_mp4(clip_video_dir: Path, output_mp4: Path) -> Path:
    # Steam stores clips as DASH init + chunk .m4s segments; concat them manually before
    # feeding ffmpeg so we don't rely on ffmpeg being built with libxml2 DASH support
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError(
            "ffmpeg is required to export Steam video clips to MP4. "
            "Install ffmpeg (e.g. 'sudo apt install ffmpeg' on Linux or 'winget install Gyan.FFmpeg' on Windows)."
        )

    init_v = clip_video_dir / "init-stream0.m4s"
    chunks_v = sorted(clip_video_dir.glob("chunk-stream0-*.m4s"))
    if not init_v.is_file() or not chunks_v:
        raise FileNotFoundError(f"No Steam video segments found in {clip_video_dir}")

    init_a = clip_video_dir / "init-stream1.m4s"
    chunks_a = sorted(clip_video_dir.glob("chunk-stream1-*.m4s"))
    has_audio = init_a.is_file() and bool(chunks_a)

    output_mp4.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="steamvault_mux_") as tmpdir:
        tmp = Path(tmpdir)
        vid_concat = tmp / "video.m4s"
        with vid_concat.open("wb") as out_f:
            out_f.write(init_v.read_bytes())
            for ch in chunks_v:
                out_f.write(ch.read_bytes())

        cmd = [ffmpeg, "-y", "-loglevel", "error", "-i", str(vid_concat)]
        if has_audio:
            aud_concat = tmp / "audio.m4s"
            with aud_concat.open("wb") as out_f:
                out_f.write(init_a.read_bytes())
                for ch in chunks_a:
                    out_f.write(ch.read_bytes())
            cmd.extend(["-i", str(aud_concat)])

        cmd.extend(["-c", "copy", "-movflags", "+faststart", str(output_mp4)])
        proc = subprocess.run(cmd, capture_output=True, text=True, env=_clean_subprocess_env())
        if proc.returncode != 0:
            raise RuntimeError(f"ffmpeg mux failed: {proc.stderr.strip() or 'unknown error'}")

    return output_mp4


def ensure_clip_mp4(shot: ScreenshotInfo) -> Path:
    """Return a cached playable .mp4 for a Steam video clip, muxing on demand."""
    if shot.media_type != "video" or not shot.clip_video_dir:
        raise ValueError("Item is not a Steam video clip")
    VIDEO_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cached = VIDEO_CACHE_DIR / f"{shot.id}.mp4"
    if cached.is_file() and cached.stat().st_size > 0:
        return cached
    return export_steam_clip_to_mp4(Path(shot.clip_video_dir), cached)


def _discover_account_clips(
    account_dir: Path,
    account_id: str,
    screenshots_by_id: dict[str, ScreenshotInfo],
    raw_game_screenshots: dict[str, list[ScreenshotInfo]],
    game_accounts: dict[str, set[str]],
    game_dirs: dict[str, set[str]],
) -> int:
    """Scan userdata/<account>/gamerecordings/clips for Steam Game Recording clips."""
    clips_dir = account_dir / "gamerecordings" / "clips"
    if not clips_dir.is_dir():
        return 0

    found_count = 0
    for clip_dir in sorted(clips_dir.iterdir()):
        if not clip_dir.is_dir():
            continue
        video_root = clip_dir / "video"
        if not video_root.is_dir():
            continue

        # Find the stream folder containing session.mpd or init-stream0.m4s
        stream_dir: Path | None = None
        for sub in sorted(video_root.iterdir()):
            if sub.is_dir() and ((sub / "session.mpd").is_file() or (sub / "init-stream0.m4s").is_file()):
                stream_dir = sub
                break
        if not stream_dir:
            continue

        # stream folder (fg_<appid>_...) has the real app ID even for clip_downloaded_* folders
        game_id: str | None = None
        m_sub = re.match(r"^(?:fg|bg)_(\d+)_", stream_dir.name)
        if m_sub:
            game_id = m_sub.group(1)
        else:
            m_clip = re.match(r"^clip_(\d+)_", clip_dir.name)
            if m_clip:
                game_id = m_clip.group(1)
        if not game_id:
            continue

        mpd = stream_dir / "session.mpd"
        duration, width, height = _parse_mpd_metadata(mpd) if mpd.is_file() else (None, None, None)

        thumb = clip_dir / "thumbnail.jpg"
        thumb_path = str(thumb) if thumb.is_file() else None

        size_bytes = sum(f.stat().st_size for f in stream_dir.glob("*.m4s") if f.is_file())
        created_ts = _parse_clip_timestamp(clip_dir.name) or _parse_clip_timestamp(stream_dir.name)
        if created_ts is None:
            try:
                created_ts = clip_dir.stat().st_mtime
            except OSError:
                created_ts = 0.0

        shot_id = _make_screenshot_id(clip_dir)
        if shot_id in screenshots_by_id:
            continue

        ts_match = re.search(r"(\d{8}_\d{6})", clip_dir.name)
        mp4_name = f"clip_{ts_match.group(1)}.mp4" if ts_match else f"{clip_dir.name}.mp4"

        shot = ScreenshotInfo(
            id=shot_id,
            filename=mp4_name,
            path=str(clip_dir),
            thumbnail_path=thumb_path,
            game_id=game_id,
            game_name="",
            account_id=account_id,
            size_bytes=size_bytes,
            created_at=created_ts,
            width=width,
            height=height,
            media_type="video",
            duration_seconds=duration,
            clip_video_dir=str(stream_dir),
        )
        screenshots_by_id[shot_id] = shot
        raw_game_screenshots.setdefault(game_id, []).append(shot)
        game_accounts.setdefault(game_id, set()).add(account_id)
        game_dirs.setdefault(game_id, set()).add(str(clips_dir))
        found_count += 1

    return found_count


def _parse_timestamp_from_filename(filename: str) -> float | None:
    """Parse Steam screenshot filename format YYYYMMDDHHMMSS_N.jpg."""
    stem = Path(filename).stem
    part = stem.split("_")[0]
    if len(part) == 14 and part.isdigit():
        try:
            dt = datetime.strptime(part, "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc)
            return dt.timestamp()
        except ValueError:
            return None
    return None


def compute_library_fingerprint(custom_paths: list[str] | None = None) -> str:
    """Compute a fast SHA-1 fingerprint of Steam screenshot and clip directories.

    Checks directory mtimes and entry counts without reading or stat-ing individual
    screenshot files, so unchanged libraries return in a few milliseconds while new
    screenshots, clips, or newly captured games change the fingerprint immediately.
    """
    if custom_paths is None:
        cfg = load_config()
        custom_paths = cfg.get("custom_steam_paths", [])

    steam_roots = find_steam_roots(custom_paths)
    hasher = hashlib.sha1()

    def _record_dir(path: Path) -> None:
        try:
            st = path.stat()
            with os.scandir(path) as it:
                count = sum(1 for _ in it)
            hasher.update(f"D|{path}|{st.st_mtime_ns}|{count}\n".encode("utf-8", errors="ignore"))
        except OSError:
            pass

    def _record_file(path: Path) -> None:
        try:
            st = path.stat()
            hasher.update(f"F|{path}|{st.st_mtime_ns}|{st.st_size}\n".encode("utf-8", errors="ignore"))
        except OSError:
            pass

    for root in steam_roots:
        userdata_dir = root / "userdata"
        if not userdata_dir.is_dir():
            continue
        _record_dir(userdata_dir)

        try:
            accounts = sorted(userdata_dir.iterdir())
        except OSError:
            continue

        for account_dir in accounts:
            if not account_dir.is_dir() or not account_dir.name.isdigit():
                continue

            s760 = account_dir / "760"
            vdf_path = s760 / "screenshots.vdf"
            if vdf_path.is_file():
                _record_file(vdf_path)

            remote_dir = s760 / "remote"
            if remote_dir.is_dir():
                _record_dir(remote_dir)
                try:
                    game_dirs = sorted(remote_dir.iterdir())
                except OSError:
                    game_dirs = []
                for game_dir in game_dirs:
                    if not game_dir.is_dir():
                        continue
                    shots_dir = game_dir / "screenshots"
                    if shots_dir.is_dir():
                        _record_dir(shots_dir)

            clips_dir = account_dir / "gamerecordings" / "clips"
            if clips_dir.is_dir():
                _record_dir(clips_dir)

    return hasher.hexdigest()[:16]


def discover_screenshots(
    custom_paths: list[str] | None = None,
    resolve_online_names: bool | None = None,
) -> DiscoveryResult:
    """Scan Steam roots and return all games that have screenshots and their images."""
    cfg = load_config()
    if custom_paths is None:
        custom_paths = cfg.get("custom_steam_paths", [])
    if resolve_online_names is None:
        resolve_online_names = bool(cfg.get("resolve_online_names", True))

    steam_roots = find_steam_roots(custom_paths)
    installed_names = _collect_installed_game_names(steam_roots)
    cached_names = load_game_name_cache()
    cache_dirty = False

    shortcut_names: dict[str, str] = {}
    accounts_info: list[dict[str, Any]] = []
    raw_game_screenshots: dict[str, list[ScreenshotInfo]] = {}
    game_accounts: dict[str, set[str]] = {}
    game_dirs: dict[str, set[str]] = {}
    screenshots_by_id: dict[str, ScreenshotInfo] = {}

    for root in steam_roots:
        userdata_dir = root / "userdata"
        if not userdata_dir.is_dir():
            continue

        for account_dir in sorted(userdata_dir.iterdir()):
            if not account_dir.is_dir() or not account_dir.name.isdigit():
                continue

            account_id = account_dir.name
            s760 = account_dir / "760"
            remote_dir = s760 / "remote"
            has_clips_dir = (account_dir / "gamerecordings" / "clips").is_dir()
            if not remote_dir.is_dir() and not has_clips_dir:
                continue

            # Parse screenshots.vdf for shortcut names & screenshot metadata
            vdf_meta: dict[str, dict[str, Any]] = {}
            vdf_path = s760 / "screenshots.vdf"
            if vdf_path.is_file():
                parsed_vdf = parse_vdf_file(vdf_path)
                root_block = parsed_vdf.get("screenshots") or parsed_vdf.get("Screenshots") or {}
                if isinstance(root_block, dict):
                    snames = root_block.get("shortcutnames") or {}
                    if isinstance(snames, dict):
                        for sid, sname in snames.items():
                            if sname:
                                shortcut_names[str(sid)] = str(sname)
                    for gid, entries in root_block.items():
                        if gid.lower() == "shortcutnames" or not isinstance(entries, dict):
                            continue
                        for entry in entries.values():
                            if isinstance(entry, dict) and "filename" in entry:
                                fname = Path(str(entry["filename"])).name
                                vdf_meta[f"{gid}/{fname}"] = entry

            account_shot_count = 0
            if remote_dir.is_dir():
                for game_dir in sorted(remote_dir.iterdir()):
                    if not game_dir.is_dir():
                        continue
                    game_id = game_dir.name
                    shots_dir = game_dir / "screenshots"
                    if not shots_dir.is_dir():
                        continue

                    thumbs_dir = shots_dir / "thumbnails"
                    found_in_dir: list[ScreenshotInfo] = []

                    try:
                        entries = sorted(shots_dir.iterdir())
                    except OSError:
                        continue

                    for img_path in entries:
                        if not img_path.is_file():
                            continue
                        if img_path.suffix.lower() not in IMAGE_EXTENSIONS:
                            continue

                        try:
                            stat = img_path.stat()
                        except OSError:
                            continue

                        thumb_candidate = thumbs_dir / img_path.name
                        thumb_path = str(thumb_candidate) if thumb_candidate.is_file() else None

                        meta = vdf_meta.get(f"{game_id}/{img_path.name}", {})
                        width = int(meta["width"]) if str(meta.get("width", "")).isdigit() else None
                        height = int(meta["height"]) if str(meta.get("height", "")).isdigit() else None
                        caption = str(meta.get("caption", "")).strip()

                        created_ts: float
                        if str(meta.get("creation", "")).isdigit():
                            created_ts = float(meta["creation"])
                        else:
                            parsed_ts = _parse_timestamp_from_filename(img_path.name)
                            created_ts = parsed_ts if parsed_ts is not None else stat.st_mtime

                        shot_id = _make_screenshot_id(img_path)
                        if shot_id in screenshots_by_id:
                            continue

                        shot = ScreenshotInfo(
                            id=shot_id,
                            filename=img_path.name,
                            path=str(img_path),
                            thumbnail_path=thumb_path,
                            game_id=game_id,
                            game_name="",  # filled after name resolution
                            account_id=account_id,
                            size_bytes=stat.st_size,
                            created_at=created_ts,
                            width=width,
                            height=height,
                            caption=caption,
                        )
                        found_in_dir.append(shot)
                        screenshots_by_id[shot_id] = shot

                    if found_in_dir:
                        account_shot_count += len(found_in_dir)
                        raw_game_screenshots.setdefault(game_id, []).extend(found_in_dir)
                        game_accounts.setdefault(game_id, set()).add(account_id)
                        game_dirs.setdefault(game_id, set()).add(str(shots_dir))

            account_shot_count += _discover_account_clips(
                account_dir,
                account_id,
                screenshots_by_id,
                raw_game_screenshots,
                game_accounts,
                game_dirs,
            )

            accounts_info.append(
                {
                    "account_id": account_id,
                    "persona_name": _parse_account_persona(root, account_id) or f"Account {account_id}",
                    "steam_root": str(root),
                    "screenshot_count": account_shot_count,
                }
            )

    # only keep games that actually have at least one screenshot or video clip
    games: list[GameInfo] = []
    game_headers: dict[str, str] = {}

    for game_id, shots in raw_game_screenshots.items():
        if not shots:
            continue

        is_shortcut = _is_shortcut_id(game_id)
        name = (
            installed_names.get(game_id)
            or shortcut_names.get(game_id)
            or cached_names.get(game_id)
        )

        if not name and not is_shortcut and resolve_online_names:
            fetched = _fetch_steam_store_name(game_id)
            if fetched:
                name = fetched
                cached_names[game_id] = fetched
                cache_dirty = True

        if not name:
            name = f"Non-Steam Shortcut ({game_id[-6:]})" if is_shortcut else f"Steam App {game_id}"

        # Sort screenshots newest first
        shots.sort(key=lambda s: s.created_at, reverse=True)
        for s in shots:
            s.game_name = name

        local_header = _find_local_header(steam_roots, game_id)
        if local_header:
            game_headers[game_id] = local_header

        cdn_url = (
            None
            if is_shortcut
            else f"https://shared.fastly.steamstatic.com/store_item_assets/steam/apps/{game_id}/header.jpg"
        )

        games.append(
            GameInfo(
                game_id=game_id,
                name=name,
                is_shortcut=is_shortcut,
                screenshot_count=len(shots),
                video_count=sum(1 for s in shots if s.media_type == "video"),
                total_size_bytes=sum(s.size_bytes for s in shots),
                latest_timestamp=shots[0].created_at,
                account_ids=sorted(game_accounts.get(game_id, set())),
                screenshot_dirs=sorted(game_dirs.get(game_id, set())),
                local_header_path=local_header,
                cdn_header_url=cdn_url,
                fallback_thumb_id=shots[0].id if shots else None,
            )
        )

    if cache_dirty:
        save_game_name_cache(cached_names)

    # Sort games by latest screenshot timestamp descending
    games.sort(key=lambda g: (g.latest_timestamp, g.screenshot_count), reverse=True)

    return DiscoveryResult(
        platform_name=platform.system(),
        steam_roots=[str(r) for r in steam_roots],
        accounts=accounts_info,
        games=games,
        screenshots_by_id=screenshots_by_id,
        screenshots_by_game=raw_game_screenshots,
        game_headers=game_headers,
    )


def detect_export_presets() -> list[dict[str, str]]:
    """Auto-detect local Google Drive / cloud sync folders and standard Pictures folder."""
    presets: list[dict[str, str]] = []
    seen: set[str] = set()
    home = Path.home()

    def _add(label: str, path: Path, kind: str) -> None:
        key = str(path)
        if key not in seen:
            seen.add(key)
            presets.append({"label": label, "path": key, "kind": kind})

    if sys.platform == "win32":
        for drive_letter in ("G", "H", "I", "D", "E"):
            my_drive = Path(f"{drive_letter}:\\My Drive")
            if my_drive.is_dir():
                _add(f"Google Drive ({drive_letter}:\\My Drive)", my_drive / "Steam Screenshots", "google_drive")
        for cand in (home / "Google Drive", home / "My Drive"):
            if cand.is_dir():
                _add("Google Drive", cand / "Steam Screenshots", "google_drive")
        onedrive = Path(os.environ.get("OneDrive", str(home / "OneDrive")))
        if onedrive.is_dir():
            _add("OneDrive", onedrive / "Pictures" / "Steam Screenshots", "cloud")
    else:
        # GNOME Online Accounts Google Drive mount (Linux)
        try:
            uid = os.getuid()
            gvfs_dir = Path(f"/run/user/{uid}/gvfs")
            if gvfs_dir.is_dir():
                for entry in sorted(gvfs_dir.iterdir()):
                    if entry.name.startswith("google-drive:") and entry.is_dir():
                        _add("Google Drive (GNOME Online Accounts)", entry / "Steam Screenshots", "google_drive")
        except Exception:
            pass

        for name in ("Google Drive", "GoogleDrive", "Insync", "Drive"):
            cand = home / name
            if cand.is_dir():
                _add(f"Google Drive (~/{name})", cand / "Steam Screenshots", "google_drive")

        for name in ("OneDrive", "Dropbox", "Nextcloud"):
            cand = home / name
            if cand.is_dir():
                _add(f"{name} (~/{name})", cand / "Steam Screenshots", "cloud")

    _add("Pictures / Steam Screenshots", home / "Pictures" / "Steam Screenshots", "local")
    _add("Desktop / Steam Screenshots", home / "Desktop" / "Steam Screenshots", "local")
    return presets


def _clean_subprocess_env() -> dict[str, str]:
    """Restore original LD_LIBRARY_PATH when running inside a PyInstaller bundle on Linux."""
    env = os.environ.copy()
    if getattr(sys, "frozen", False) and sys.platform != "win32":
        orig = env.get("LD_LIBRARY_PATH_ORIG")
        if orig is not None:
            env["LD_LIBRARY_PATH"] = orig
        else:
            env.pop("LD_LIBRARY_PATH", None)
    return env


def pick_folder_dialog(initial_dir: str | None = None) -> str | None:
    """Open a native OS folder selection dialog on Linux or Windows."""
    start_dir = str(Path(initial_dir).expanduser()) if initial_dir else str(Path.home())
    if not Path(start_dir).is_dir():
        start_dir = str(Path.home())

    if sys.platform != "win32" and sys.platform != "darwin":
        # Prefer zenity or kdialog on Linux for native desktop integration
        import shutil as _shutil

        clean_env = _clean_subprocess_env()
        if _shutil.which("zenity"):
            try:
                proc = subprocess.run(
                    ["zenity", "--file-selection", "--directory", "--title=Select Screenshot Destination Folder", f"--filename={start_dir}/"],
                    capture_output=True,
                    text=True,
                    timeout=120,
                    env=clean_env,
                )
                if proc.returncode == 0 and proc.stdout.strip():
                    return proc.stdout.strip()
                return None
            except Exception:
                pass
        if _shutil.which("kdialog"):
            try:
                proc = subprocess.run(
                    ["kdialog", "--getexistingdirectory", start_dir, "--title", "Select Screenshot Destination Folder"],
                    capture_output=True,
                    text=True,
                    timeout=120,
                    env=clean_env,
                )
                if proc.returncode == 0 and proc.stdout.strip():
                    return proc.stdout.strip()
                return None
            except Exception:
                pass

    # Cross-platform fallback via Tkinter (works on Windows, Linux, macOS)
    try:
        import tkinter as tk
        from tkinter import filedialog

        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        selected = filedialog.askdirectory(
            initialdir=start_dir,
            title="Select Screenshot Destination Folder",
        )
        root.destroy()
        return selected or None
    except Exception:
        return None


def pick_save_file_dialog(default_name: str, initial_dir: str | None = None) -> str | None:
    """Open a native OS Save File dialog on Linux or Windows."""
    downloads = Path.home() / "Downloads"
    start_dir = str(Path(initial_dir).expanduser()) if initial_dir else (str(downloads) if downloads.is_dir() else str(Path.home()))
    if not Path(start_dir).is_dir():
        start_dir = str(Path.home())
    suggested = str(Path(start_dir) / default_name)

    if sys.platform != "win32" and sys.platform != "darwin":
        clean_env = _clean_subprocess_env()
        if shutil.which("zenity"):
            try:
                proc = subprocess.run(
                    [
                        "zenity",
                        "--file-selection",
                        "--save",
                        "--confirm-overwrite",
                        "--title=Save Steam Media As",
                        f"--filename={suggested}",
                    ],
                    capture_output=True,
                    text=True,
                    timeout=120,
                    env=clean_env,
                )
                if proc.returncode == 0 and proc.stdout.strip():
                    return proc.stdout.strip()
                return None
            except Exception:
                pass
        if shutil.which("kdialog"):
            try:
                proc = subprocess.run(
                    ["kdialog", "--getsavefilename", suggested],
                    capture_output=True,
                    text=True,
                    timeout=120,
                    env=clean_env,
                )
                if proc.returncode == 0 and proc.stdout.strip():
                    return proc.stdout.strip()
                return None
            except Exception:
                pass

    try:
        import tkinter as tk
        from tkinter import filedialog

        ext = Path(default_name).suffix or ""
        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        selected = filedialog.asksaveasfilename(
            initialdir=start_dir,
            initialfile=default_name,
            defaultextension=ext,
            title="Save Steam Media As",
        )
        root.destroy()
        return selected or None
    except Exception:
        return None


def copy_image_to_clipboard(image_path: Path) -> None:
    """Copy an image file to the OS clipboard on Linux (Wayland/X11) or Windows."""
    if not image_path.is_file():
        raise FileNotFoundError(f"Image not found: {image_path}")

    if sys.platform == "win32":
        ps_path = str(image_path).replace("'", "''")
        script = (
            "Add-Type -AssemblyName System.Windows.Forms; "
            "Add-Type -AssemblyName System.Drawing; "
            f"$img = [System.Drawing.Image]::FromFile('{ps_path}'); "
            "[System.Windows.Forms.Clipboard]::SetImage($img); "
            "$img.Dispose()"
        )
        proc = subprocess.run(["powershell", "-NoProfile", "-STA", "-Command", script], capture_output=True, text=True)
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr.strip() or "Failed to copy image to Windows clipboard")
        return

    if sys.platform == "darwin":
        script = f'set the clipboard to (read (POSIX file "{image_path}") as JPEG picture)'
        proc = subprocess.run(["osascript", "-e", script], capture_output=True, text=True)
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr.strip() or "Failed to copy image to macOS clipboard")
        return

    # Linux: prefer GTK clipboard (works on both Wayland and X11 without extra tools),
    # then fall back to wl-copy / xclip
    clean_env = _clean_subprocess_env()
    mime = "image/png" if image_path.suffix.lower() == ".png" else "image/jpeg"

    if os.environ.get("WAYLAND_DISPLAY") and shutil.which("wl-copy"):
        with image_path.open("rb") as f:
            proc = subprocess.run(["wl-copy", "--type", mime], stdin=f, env=clean_env)
        if proc.returncode == 0:
            return

    if shutil.which("xclip"):
        proc = subprocess.run(
            ["xclip", "-selection", "clipboard", "-t", mime, "-i", str(image_path)],
            env=clean_env,
            capture_output=True,
            text=True,
        )
        if proc.returncode == 0:
            return

    # last resort: try wl-copy even if WAYLAND_DISPLAY wasn't set
    if shutil.which("wl-copy"):
        with image_path.open("rb") as f:
            proc = subprocess.run(["wl-copy", "--type", mime], stdin=f, env=clean_env)
        if proc.returncode == 0:
            return

    raise RuntimeError("No clipboard utility found. Install 'wl-clipboard' (Wayland) or 'xclip' (X11).")


def reveal_in_file_manager(target_path: str) -> None:
    """Open a file or directory in the OS file manager (Linux or Windows)."""
    path = Path(target_path).expanduser()
    if not path.exists():
        raise FileNotFoundError(f"Path does not exist: {target_path}")

    if sys.platform == "win32":
        if path.is_file():
            subprocess.Popen(["explorer", "/select,", str(path)])
        else:
            os.startfile(str(path))  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        if path.is_file():
            subprocess.Popen(["open", "-R", str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            subprocess.Popen(["open", str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        folder = path.parent if path.is_file() else path
        subprocess.Popen(
            ["xdg-open", str(folder)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
            start_new_session=True,
            env=_clean_subprocess_env(),
        )
