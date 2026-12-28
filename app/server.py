"""FastAPI web backend for Steam Screenshot Manager."""

from __future__ import annotations

import concurrent.futures
import json
import re
import secrets
import shutil
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import __version__
from .config import (
    ensure_remote_pin,
    load_config,
    load_header_url_cache,
    save_config,
    save_header_url_cache,
)
from .drive_service import drive_service
from .remote_service import (
    disable_os_background_service,
    enable_os_background_service,
    remote_manager,
    scan_lan_peers,
)
from .steam_discovery import (
    DiscoveryResult,
    compute_library_fingerprint,
    copy_image_to_clipboard,
    detect_export_presets,
    discover_screenshots,
    ensure_clip_mp4,
    export_steam_clip_to_mp4,
    pick_folder_dialog,
    pick_save_file_dialog,
    reveal_in_file_manager,
)
from .updater import apply_update, check_for_update


def _resolve_static_dir() -> Path:
    # PyInstaller unpacks bundled data files into sys._MEIPASS at runtime
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS) / "app" / "static"  # type: ignore[attr-defined]
    return Path(__file__).resolve().parent / "static"


STATIC_DIR = _resolve_static_dir()

app = FastAPI(title="Steam Screenshot Manager", version=__version__)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

# remote LAN clients are restricted to read-only browsing and media streaming
_REMOTE_ALLOWED_PATTERNS = [
    re.compile(r"^/api/share/ping$"),
    re.compile(r"^/api/changes$"),
    re.compile(r"^/api/discovery$"),
    re.compile(r"^/api/games/[^/]+/(screenshots|header)$"),
    re.compile(r"^/api/screenshots/[^/]+/(thumb|image|video)$"),
]


@app.middleware("http")
async def remote_pin_guard(request: Request, call_next: Any) -> Any:
    client_host = request.client.host if request.client else ""
    is_loopback = client_host in ("127.0.0.1", "::1", "localhost", "testclient", "")
    path = request.url.path

    # allow local desktop UI freely; enforce read-only scope (and optional PIN) for LAN requests
    if not is_loopback or path == "/api/share/ping":
        if not any(pat.match(path) for pat in _REMOTE_ALLOWED_PATTERNS):
            return JSONResponse({"detail": "Endpoint not allowed over remote connection"}, status_code=403)
        cfg = load_config()
        if cfg.get("remote_require_pin", False):
            expected_pin = ensure_remote_pin(cfg)
            provided_pin = (request.headers.get("X-SteamVault-Pin") or request.query_params.get("pin") or "").strip()
            if not provided_pin or not secrets.compare_digest(provided_pin, expected_pin):
                return JSONResponse({"detail": "Invalid or missing SteamVault PIN"}, status_code=401)

    return await call_next(request)

_state_lock = threading.Lock()
_cached_discovery: DiscoveryResult | None = None
_cached_fingerprint: str = ""
_last_fingerprint_check: float = 0.0
_FINGERPRINT_CHECK_INTERVAL = 2.0


def get_discovery(refresh: bool = False, check_changes: bool = False) -> DiscoveryResult:
    global _cached_discovery, _cached_fingerprint, _last_fingerprint_check
    with _state_lock:
        now = time.monotonic()
        should_check = check_changes or (
            _cached_discovery is not None and (now - _last_fingerprint_check) >= _FINGERPRINT_CHECK_INTERVAL
        )
        if _cached_discovery is None or refresh:
            _cached_fingerprint = compute_library_fingerprint()
            _cached_discovery = discover_screenshots()
            _last_fingerprint_check = now
        elif should_check:
            current_fp = compute_library_fingerprint()
            _last_fingerprint_check = now
            if current_fp != _cached_fingerprint:
                _cached_fingerprint = current_fp
                _cached_discovery = discover_screenshots()
        return _cached_discovery


def reset_discovery_cache() -> None:
    global _cached_discovery, _cached_fingerprint, _last_fingerprint_check
    with _state_lock:
        _cached_discovery = None
        _cached_fingerprint = ""
        _last_fingerprint_check = 0.0


class SettingsUpdate(BaseModel):
    custom_steam_paths: list[str] | None = None
    drive_root_folder: str | None = None
    resolve_online_names: bool | None = None
    export_dir: str | None = None
    export_organize_by_game: bool | None = None
    export_skip_duplicates: bool | None = None


class RevealRequest(BaseModel):
    screenshot_id: str | None = None
    game_id: str | None = None
    folder_path: str | None = None


class DeleteRequest(BaseModel):
    screenshot_ids: list[str]


class ExportRequest(BaseModel):
    screenshot_ids: list[str] = []
    game_id: str | None = None
    destination_dir: str | None = None
    organize_by_game: bool = True
    skip_duplicates: bool = True


class PickFolderRequest(BaseModel):
    initial_dir: str | None = None


class SaveAsRequest(BaseModel):
    screenshot_id: str


class DownloadSelectedRequest(BaseModel):
    screenshot_ids: list[str]


class DriveUploadRequest(BaseModel):
    screenshot_ids: list[str] = []
    game_id: str | None = None
    root_folder: str | None = None
    skip_duplicates: bool = True


class RemoteToggleRequest(BaseModel):
    enabled: bool
    os_service: bool | None = None


class RemoteConfigRequest(BaseModel):
    device_name: str | None = None
    remote_port: int | None = None
    require_pin: bool | None = None
    remote_pin: str | None = None
    regenerate_pin: bool = False


class RemotePeerRequest(BaseModel):
    name: str | None = None
    url: str
    pin: str = ""


class ClipboardCopyRequest(BaseModel):
    screenshot_id: str
    peer_id: str | None = None


class MixedDownloadRequest(BaseModel):
    items: list[dict[str, Any]]  # [{id, filename, media_type, game_name, machine_id}]
    destination_dir: str | None = None
    organize_by_game: bool = False
    skip_duplicates: bool = True
    mode: str = "download"  # "download" | "export"


class RemoteDownloadRequest(BaseModel):
    peer_id: str
    items: list[dict[str, Any]]  # [{id, filename, media_type, game_name}]
    destination_dir: str | None = None
    organize_by_game: bool = False
    mode: str = "download"  # "download" | "export"


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/changes")
def api_changes(since: str | None = Query(default=None)) -> dict[str, Any]:
    """Fast change-detection endpoint for desktop and mobile auto-refresh.

    Computes a directory mtime/count fingerprint in milliseconds. Only rescans the
    library when something actually changed on disk.
    """
    result = get_discovery(check_changes=True)
    revision = _cached_fingerprint
    return {
        "revision": revision,
        "changed": bool(since and since != revision),
        "total_games": len(result.games),
        "total_screenshots": result.total_screenshots,
        "total_videos": result.total_videos,
    }


@app.get("/api/discovery")
def api_discovery(refresh: bool = Query(default=False)) -> dict[str, Any]:
    result = get_discovery(refresh=refresh, check_changes=True)
    data = result.summary_dict()
    data["revision"] = _cached_fingerprint
    return data


@app.get("/api/games/{game_id}/screenshots")
def api_game_screenshots(
    game_id: str,
    account_id: str | None = Query(default=None),
) -> dict[str, Any]:
    result = get_discovery()
    game = next((g for g in result.games if g.game_id == game_id), None)
    if not game:
        raise HTTPException(status_code=404, detail="Game not found")

    shots = result.screenshots_by_game.get(game_id, [])
    if account_id:
        shots = [s for s in shots if s.account_id == account_id]

    return {
        "game": game.to_dict(),
        "screenshots": [s.to_dict() for s in shots],
    }


@app.get("/api/games/{game_id}/header")
def api_game_header(game_id: str) -> FileResponse:
    result = get_discovery()
    header_path = result.game_headers.get(game_id)
    if not header_path or not Path(header_path).is_file():
        raise HTTPException(status_code=404, detail="Local header not found")
    return FileResponse(header_path, headers={"Cache-Control": "public, max-age=86400"})


@app.get("/api/games/{game_id}/cover")
def api_game_cover(game_id: str) -> Any:
    """Resolve official Steam header art for any game ID (local cache or Steam Store API)."""
    result = get_discovery()
    header_path = result.game_headers.get(game_id)
    if header_path and Path(header_path).is_file():
        return FileResponse(header_path, headers={"Cache-Control": "public, max-age=86400"})

    # non-Steam 64-bit shortcuts have no Steam Store page
    try:
        if int(game_id) > 0xFFFFFFFF:
            raise HTTPException(status_code=404, detail="No Store cover for non-Steam shortcut")
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="Invalid app ID") from exc

    cache = load_header_url_cache()
    url = cache.get(game_id)
    if not url:
        api_url = f"https://store.steampowered.com/api/appdetails?appids={urllib.parse.quote(game_id)}&filters=basic"
        req = urllib.request.Request(api_url, headers={"User-Agent": f"SteamVault/{__version__}"})
        try:
            with urllib.request.urlopen(req, timeout=4.0) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
            entry = data.get(str(game_id), {})
            if entry.get("success") and isinstance(entry.get("data"), dict):
                url = str(entry["data"].get("header_image") or "")
                if url:
                    cache[game_id] = url
                    save_header_url_cache(cache)
        except Exception:
            pass

    if not url:
        raise HTTPException(status_code=404, detail="Cover art not found")
    return RedirectResponse(url, status_code=302, headers={"Cache-Control": "public, max-age=86400"})


@app.get("/api/screenshots/{shot_id}/thumb")
def api_screenshot_thumb(shot_id: str) -> FileResponse:
    result = get_discovery()
    shot = result.screenshots_by_id.get(shot_id)
    if not shot:
        raise HTTPException(status_code=404, detail="Screenshot not found")
    # fallback to the full image if Steam didn't generate a thumbnail for this file
    path = shot.thumbnail_path if (shot.thumbnail_path and Path(shot.thumbnail_path).is_file()) else shot.path
    if not Path(path).is_file():
        raise HTTPException(status_code=404, detail="Screenshot file missing on disk")
    return FileResponse(path, headers={"Cache-Control": "public, max-age=3600"})


@app.get("/api/screenshots/{shot_id}/image")
def api_screenshot_image(shot_id: str) -> FileResponse:
    result = get_discovery()
    shot = result.screenshots_by_id.get(shot_id)
    if not shot:
        raise HTTPException(status_code=404, detail="Media item not found")
    if shot.media_type == "video":
        return api_screenshot_video(shot_id)
    if not Path(shot.path).is_file():
        raise HTTPException(status_code=404, detail="Screenshot not found")
    return FileResponse(shot.path, headers={"Cache-Control": "public, max-age=3600"})


@app.get("/api/screenshots/{shot_id}/video")
def api_screenshot_video(shot_id: str) -> FileResponse:
    result = get_discovery()
    shot = result.screenshots_by_id.get(shot_id)
    if not shot or shot.media_type != "video":
        raise HTTPException(status_code=404, detail="Video clip not found")
    try:
        mp4_path = ensure_clip_mp4(shot)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return FileResponse(
        mp4_path,
        media_type="video/mp4",
        filename=shot.filename,
        headers={"Cache-Control": "public, max-age=3600"},
    )


@app.post("/api/screenshots/reveal")
def api_reveal(req: RevealRequest) -> dict[str, Any]:
    result = get_discovery()
    target: str | None = None
    if req.screenshot_id:
        shot = result.screenshots_by_id.get(req.screenshot_id)
        if not shot:
            raise HTTPException(status_code=404, detail="Screenshot not found")
        target = shot.path
    elif req.game_id:
        game = next((g for g in result.games if g.game_id == req.game_id), None)
        if not game or not game.screenshot_dirs:
            raise HTTPException(status_code=404, detail="Game folder not found")
        target = game.screenshot_dirs[0]
    elif req.folder_path:
        target = str(Path(req.folder_path).expanduser())
    else:
        raise HTTPException(status_code=400, detail="Provide screenshot_id, game_id, or folder_path")

    try:
        reveal_in_file_manager(target)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Could not open file manager: {exc}") from exc

    return {"ok": True, "path": target}


@app.post("/api/screenshots/delete")
def api_delete(req: DeleteRequest) -> dict[str, Any]:
    if not req.screenshot_ids:
        raise HTTPException(status_code=400, detail="No screenshots selected")

    result = get_discovery()
    deleted = 0
    errors: list[str] = []

    for sid in req.screenshot_ids:
        shot = result.screenshots_by_id.get(sid)
        if not shot:
            continue
        try:
            target_path = Path(shot.path)
            if shot.media_type == "video":
                if target_path.is_dir():
                    shutil.rmtree(target_path)
            else:
                if target_path.is_file():
                    target_path.unlink()
                if shot.thumbnail_path:
                    thumb = Path(shot.thumbnail_path)
                    if thumb.is_file():
                        thumb.unlink()
            deleted += 1
        except OSError as exc:
            errors.append(f"{shot.filename}: {exc}")

    # Refresh cache after deletion
    get_discovery(refresh=True)
    return {"deleted": deleted, "errors": errors}


@app.get("/api/export/presets")
def api_export_presets() -> dict[str, Any]:
    cfg = load_config()
    presets = detect_export_presets()
    return {
        "export_dir": cfg.get("export_dir"),
        "export_organize_by_game": cfg.get("export_organize_by_game", True),
        "export_skip_duplicates": cfg.get("export_skip_duplicates", True),
        "presets": presets,
    }


@app.post("/api/system/pick-folder")
def api_pick_folder(req: PickFolderRequest) -> dict[str, Any]:
    selected = pick_folder_dialog(req.initial_dir)
    return {"path": selected}


@app.post("/api/screenshots/save-as")
def api_save_as(req: SaveAsRequest) -> dict[str, Any]:
    # pywebview/WebKit2GTK ignores <a download>, so we trigger a native OS Save dialog instead
    result = get_discovery()
    shot = result.screenshots_by_id.get(req.screenshot_id)
    if not shot:
        raise HTTPException(status_code=404, detail="Media item not found")

    dest_str = pick_save_file_dialog(shot.filename)
    if not dest_str:
        return {"saved": False, "cancelled": True}

    dest = Path(dest_str).expanduser()
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        if shot.media_type == "video":
            mp4_src = ensure_clip_mp4(shot)
            shutil.copy2(mp4_src, dest)
        else:
            src = Path(shot.path)
            if not src.is_file():
                raise HTTPException(status_code=404, detail="Screenshot file missing on disk")
            shutil.copy2(src, dest)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to save file: {exc}") from exc

    return {"saved": True, "cancelled": False, "path": str(dest)}


@app.post("/api/screenshots/download-selected")
def api_download_selected(req: DownloadSelectedRequest) -> dict[str, Any]:
    """Download 1 item via native Save As dialog, or multiple items into a chosen folder (default ~/Downloads)."""
    if not req.screenshot_ids:
        raise HTTPException(status_code=400, detail="No items selected")

    result = get_discovery()
    shots = [result.screenshots_by_id[sid] for sid in req.screenshot_ids if sid in result.screenshots_by_id]
    if not shots:
        raise HTTPException(status_code=404, detail="Selected media items not found")

    if len(shots) == 1:
        res = api_save_as(SaveAsRequest(screenshot_id=shots[0].id))
        return {
            "saved": 1 if res.get("saved") else 0,
            "cancelled": bool(res.get("cancelled")),
            "path": res.get("path"),
            "errors": [],
        }

    downloads = Path.home() / "Downloads"
    initial = str(downloads) if downloads.is_dir() else str(Path.home())
    dest_str = pick_folder_dialog(initial)
    if not dest_str:
        return {"saved": 0, "cancelled": True, "path": None, "errors": []}

    dest_dir = Path(dest_str).expanduser()
    dest_dir.mkdir(parents=True, exist_ok=True)
    saved = 0
    errors: list[str] = []

    for shot in shots:
        try:
            dst = dest_dir / shot.filename
            if shot.media_type == "video":
                mp4_src = ensure_clip_mp4(shot)
                shutil.copy2(mp4_src, dst)
            else:
                src = Path(shot.path)
                if not src.is_file():
                    continue
                shutil.copy2(src, dst)
            saved += 1
        except Exception as exc:
            errors.append(f"{shot.filename}: {exc}")

    return {"saved": saved, "cancelled": False, "path": str(dest_dir), "errors": errors}


@app.post("/api/screenshots/export")
def api_export(req: ExportRequest) -> dict[str, Any]:
    result = get_discovery()
    shots = []
    if req.screenshot_ids:
        for sid in req.screenshot_ids:
            shot = result.screenshots_by_id.get(sid)
            if shot:
                shots.append(shot)
    elif req.game_id:
        shots = list(result.screenshots_by_game.get(req.game_id, []))

    if not shots:
        raise HTTPException(status_code=400, detail="No screenshots selected")

    cfg = load_config()
    raw_dest = (req.destination_dir or cfg.get("export_dir") or "").strip()
    if not raw_dest:
        raise HTTPException(status_code=400, detail="No destination folder configured")

    dest_root = Path(raw_dest).expanduser()
    try:
        dest_root.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise HTTPException(status_code=400, detail=f"Invalid destination folder: {exc}") from exc

    copied = 0
    skipped = 0
    errors: list[str] = []
    last_target_dir = dest_root

    for shot in shots:
        try:
            if req.organize_by_game:
                safe_game = shot.game_name.replace("/", "-").replace("\\", "-").strip() or shot.game_id
                target_dir = dest_root / safe_game
                target_dir.mkdir(parents=True, exist_ok=True)
            else:
                target_dir = dest_root
            last_target_dir = target_dir
            dst = target_dir / shot.filename

            if shot.media_type == "video":
                if not shot.clip_video_dir:
                    continue
                if req.skip_duplicates and dst.is_file() and dst.stat().st_size > 0:
                    skipped += 1
                    continue
                export_steam_clip_to_mp4(Path(shot.clip_video_dir), dst)
                copied += 1
            else:
                src = Path(shot.path)
                if not src.is_file():
                    continue
                if req.skip_duplicates and dst.is_file() and dst.stat().st_size == src.stat().st_size:
                    skipped += 1
                    continue
                shutil.copy2(src, dst)
                copied += 1
        except Exception as exc:
            errors.append(f"{shot.filename}: {exc}")

    # single-game export opens that game's subfolder directly; multi-game opens the root
    unique_games = {s.game_id for s in shots}
    open_folder = str(last_target_dir) if (req.organize_by_game and len(unique_games) == 1) else str(dest_root)
    return {
        "copied": copied,
        "skipped": skipped,
        "total": len(shots),
        "destination": open_folder,
        "errors": errors,
    }


@app.get("/api/settings")
def api_get_settings() -> dict[str, Any]:
    return load_config()


@app.post("/api/settings")
def api_save_settings(payload: SettingsUpdate) -> dict[str, Any]:
    cfg = load_config()
    needs_rescan = False
    if payload.custom_steam_paths is not None:
        cfg["custom_steam_paths"] = [p.strip() for p in payload.custom_steam_paths if p.strip()]
        needs_rescan = True
    if payload.drive_root_folder is not None:
        cfg["drive_root_folder"] = payload.drive_root_folder.strip() or "Steam Screenshots"
    if payload.resolve_online_names is not None:
        cfg["resolve_online_names"] = payload.resolve_online_names
        needs_rescan = True
    if payload.export_dir is not None and payload.export_dir.strip():
        cfg["export_dir"] = payload.export_dir.strip()
    if payload.export_organize_by_game is not None:
        cfg["export_organize_by_game"] = payload.export_organize_by_game
    if payload.export_skip_duplicates is not None:
        cfg["export_skip_duplicates"] = payload.export_skip_duplicates

    saved = save_config(cfg)
    if needs_rescan:
        get_discovery(refresh=True)
    return saved


@app.get("/api/drive/status")
def api_drive_status() -> dict[str, Any]:
    return drive_service.get_status()


@app.post("/api/drive/credentials")
async def api_drive_credentials(file: UploadFile = File(...)) -> dict[str, Any]:
    content = await file.read()
    try:
        drive_service.save_credentials_json(content)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return drive_service.get_status()


@app.post("/api/drive/auth")
def api_drive_auth() -> dict[str, Any]:
    try:
        return drive_service.start_auth_flow()
    except FileNotFoundError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/drive/disconnect")
def api_drive_disconnect() -> dict[str, Any]:
    drive_service.disconnect()
    return drive_service.get_status()


@app.post("/api/drive/upload")
def api_drive_upload(req: DriveUploadRequest) -> dict[str, Any]:
    result = get_discovery()
    shots = []
    if req.screenshot_ids:
        for sid in req.screenshot_ids:
            shot = result.screenshots_by_id.get(sid)
            if shot:
                shots.append(shot)
    elif req.game_id:
        shots = list(result.screenshots_by_game.get(req.game_id, []))

    if not shots:
        raise HTTPException(status_code=400, detail="No valid screenshots found to upload")

    try:
        job = drive_service.start_upload(
            screenshots=shots,
            root_folder_name=req.root_folder,
            skip_duplicates=req.skip_duplicates,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return job.to_dict()


@app.get("/api/drive/jobs/{job_id}")
def api_drive_job(job_id: str) -> dict[str, Any]:
    job = drive_service.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Upload job not found")
    return job.to_dict()


# --- Remote LAN Sharing & Peer Access ---


def _find_peer(peer_id: str) -> dict[str, Any]:
    cfg = load_config()
    for peer in cfg.get("remote_peers", []):
        if peer.get("id") == peer_id:
            return peer
    raise HTTPException(status_code=404, detail="Remote device not found")


def _remote_request(peer: dict[str, Any], path: str, timeout: float = 15.0, extra_headers: dict[str, str] | None = None) -> Any:
    base = str(peer["url"]).rstrip("/")
    url = f"{base}{path}"
    headers = {"X-SteamVault-Pin": str(peer.get("pin", ""))}
    if extra_headers:
        headers.update(extra_headers)
    req = urllib.request.Request(url, headers=headers)
    try:
        return urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.HTTPError as exc:
        detail = f"Remote error ({exc.code})"
        try:
            body = json.loads(exc.read().decode("utf-8", errors="ignore"))
            if isinstance(body, dict) and body.get("detail"):
                detail = str(body["detail"])
        except Exception:
            pass
        raise HTTPException(status_code=exc.code, detail=detail) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Could not reach remote device: {exc}") from exc


@app.get("/api/share/ping")
def api_share_ping() -> dict[str, Any]:
    cfg = load_config()
    return {
        "ok": True,
        "device_name": cfg.get("device_name") or "SteamVault",
        "version": __version__,
    }


@app.get("/api/remote/status")
def api_remote_status() -> dict[str, Any]:
    return remote_manager.get_status()


@app.post("/api/remote/toggle")
def api_remote_toggle(req: RemoteToggleRequest) -> dict[str, Any]:
    cfg = load_config()
    port = int(cfg.get("remote_port", 8766))
    try:
        if req.os_service is True:
            # stop in-app listener first so the OS service can bind the port cleanly
            remote_manager.stop_in_app(persist=False)
            enable_os_background_service(port)
            cfg["remote_sharing_enabled"] = True
            save_config(cfg)
            return remote_manager.get_status()
        if req.os_service is False:
            disable_os_background_service(port)
            if not req.enabled:
                return remote_manager.stop_in_app(persist=True)
            return remote_manager.start_in_app(app)

        if req.enabled:
            return remote_manager.start_in_app(app)
        # turning sharing off stops both the in-app listener and any OS background service
        disable_os_background_service(port)
        return remote_manager.stop_in_app(persist=True)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/remote/config")
def api_remote_config(req: RemoteConfigRequest) -> dict[str, Any]:
    cfg = load_config()
    was_running = remote_manager.get_status()["in_app_running"]
    os_active = remote_manager.get_status()["os_service"].get("active", False)
    port_changed = False

    if req.device_name is not None and req.device_name.strip():
        cfg["device_name"] = req.device_name.strip()
    if req.remote_port is not None and 1024 <= req.remote_port <= 65535:
        if int(cfg.get("remote_port", 8766)) != req.remote_port:
            cfg["remote_port"] = req.remote_port
            port_changed = True
    if req.require_pin is not None:
        cfg["remote_require_pin"] = req.require_pin
    if req.regenerate_pin:
        cfg["remote_pin"] = f"{secrets.randbelow(900000) + 100000}"
    elif req.remote_pin is not None and req.remote_pin.strip():
        cfg["remote_pin"] = req.remote_pin.strip()

    save_config(cfg)

    if port_changed and os_active:
        disable_os_background_service(int(cfg["remote_port"]))
        enable_os_background_service(int(cfg["remote_port"]))
    elif port_changed and was_running:
        remote_manager.stop_in_app(persist=False)
        remote_manager.start_in_app(app)

    return remote_manager.get_status()


@app.get("/api/remote/scan")
def api_remote_scan() -> dict[str, Any]:
    return {"discovered": scan_lan_peers()}


@app.post("/api/remote/peers")
def api_remote_add_peer(req: RemotePeerRequest) -> dict[str, Any]:
    raw_url = req.url.strip().rstrip("/")
    if not raw_url.startswith(("http://", "https://")):
        raw_url = f"http://{raw_url}"
    pin = (req.pin or "").strip()

    # verify connectivity (and PIN if the remote host enforces hardening) before saving
    test_peer = {"url": raw_url, "pin": pin}
    with _remote_request(test_peer, "/api/share/ping", timeout=5.0) as resp:
        info = json.loads(resp.read().decode("utf-8", errors="replace"))

    device_name = (req.name or "").strip() or str(info.get("device_name") or raw_url)
    cfg = load_config()
    peers: list[dict[str, Any]] = list(cfg.get("remote_peers", []))

    existing = next((p for p in peers if p.get("url") == raw_url), None)
    if existing:
        existing["name"] = device_name
        existing["pin"] = pin
        peer_entry = existing
    else:
        peer_entry = {
            "id": uuid.uuid4().hex[:10],
            "name": device_name,
            "url": raw_url,
            "pin": pin,
        }
        peers.append(peer_entry)

    cfg["remote_peers"] = peers
    save_config(cfg)
    return {"peer": peer_entry, "peers": peers}


@app.delete("/api/remote/peers/{peer_id}")
def api_remote_delete_peer(peer_id: str) -> dict[str, Any]:
    cfg = load_config()
    peers = [p for p in cfg.get("remote_peers", []) if p.get("id") != peer_id]
    cfg["remote_peers"] = peers
    save_config(cfg)
    return {"peers": peers}


@app.get("/api/remote/peers/{peer_id}/discovery")
def api_remote_peer_discovery(peer_id: str, refresh: bool = Query(default=False)) -> dict[str, Any]:
    peer = _find_peer(peer_id)
    qs = "?refresh=true" if refresh else ""
    with _remote_request(peer, f"/api/discovery{qs}", timeout=20.0) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


@app.get("/api/remote/peers/{peer_id}/games/{game_id}/screenshots")
def api_remote_peer_game_shots(
    peer_id: str,
    game_id: str,
    account_id: str | None = Query(default=None),
) -> dict[str, Any]:
    peer = _find_peer(peer_id)
    qs = f"?account_id={urllib.parse.quote(account_id)}" if account_id else ""
    with _remote_request(peer, f"/api/games/{urllib.parse.quote(game_id)}/screenshots{qs}", timeout=20.0) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


@app.get("/api/remote/peers/{peer_id}/games/{game_id}/header")
def api_remote_peer_header(peer_id: str, game_id: str) -> StreamingResponse:
    peer = _find_peer(peer_id)
    resp = _remote_request(peer, f"/api/games/{urllib.parse.quote(game_id)}/header", timeout=15.0)
    ctype = resp.headers.get("Content-Type", "image/jpeg")

    def _gen() -> Any:
        with resp:
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                yield chunk

    return StreamingResponse(_gen(), media_type=ctype)


@app.get("/api/remote/peers/{peer_id}/screenshots/{shot_id}/{kind}")
def api_remote_peer_media(peer_id: str, shot_id: str, kind: str, request: Request) -> StreamingResponse:
    if kind not in ("thumb", "image", "video"):
        raise HTTPException(status_code=400, detail="Invalid media kind")
    peer = _find_peer(peer_id)
    extra: dict[str, str] = {}
    if "range" in request.headers:
        extra["Range"] = request.headers["range"]
    # videos may need a few seconds for first-time ffmpeg muxing on the remote device
    timeout = 90.0 if kind == "video" else 20.0
    resp = _remote_request(peer, f"/api/screenshots/{urllib.parse.quote(shot_id)}/{kind}", timeout=timeout, extra_headers=extra)
    ctype = resp.headers.get("Content-Type", "application/octet-stream")
    out_headers: dict[str, str] = {}
    for h in ("Content-Length", "Content-Range", "Accept-Ranges"):
        val = resp.headers.get(h)
        if val:
            out_headers[h] = val

    def _gen() -> Any:
        with resp:
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                yield chunk

    return StreamingResponse(_gen(), status_code=resp.status, media_type=ctype, headers=out_headers)


@app.post("/api/remote/download")
def api_remote_download(req: RemoteDownloadRequest) -> dict[str, Any]:
    """Download or copy selected photos/videos from a remote SteamVault device to this machine."""
    if not req.items:
        raise HTTPException(status_code=400, detail="No remote items selected")
    peer = _find_peer(req.peer_id)

    if req.mode == "download" and len(req.items) == 1:
        item = req.items[0]
        fname = str(item.get("filename") or "screenshot.jpg")
        dest_str = pick_save_file_dialog(fname)
        if not dest_str:
            return {"saved": 0, "cancelled": True, "path": None, "errors": []}
        dest = Path(dest_str).expanduser()
        dest.parent.mkdir(parents=True, exist_ok=True)
        kind = "video" if item.get("media_type") == "video" else "image"
        timeout = 120.0 if kind == "video" else 30.0
        with _remote_request(peer, f"/api/screenshots/{urllib.parse.quote(str(item['id']))}/{kind}", timeout=timeout) as resp:
            with dest.open("wb") as out_f:
                shutil.copyfileobj(resp, out_f)
        return {"saved": 1, "cancelled": False, "path": str(dest), "errors": []}

    if req.destination_dir:
        dest_dir = Path(req.destination_dir).expanduser()
    else:
        downloads = Path.home() / "Downloads"
        initial = str(downloads) if downloads.is_dir() else str(Path.home())
        picked = pick_folder_dialog(initial)
        if not picked:
            return {"saved": 0, "cancelled": True, "path": None, "errors": []}
        dest_dir = Path(picked).expanduser()

    dest_dir.mkdir(parents=True, exist_ok=True)
    saved = 0
    errors: list[str] = []

    for item in req.items:
        fname = str(item.get("filename") or f"{item.get('id', 'file')}.jpg")
        try:
            if req.organize_by_game:
                gname = str(item.get("game_name") or "Steam").replace("/", "-").replace("\\", "-").strip() or "Steam"
                target_dir = dest_dir / gname
                target_dir.mkdir(parents=True, exist_ok=True)
            else:
                target_dir = dest_dir
            dst = target_dir / fname
            kind = "video" if item.get("media_type") == "video" else "image"
            timeout = 120.0 if kind == "video" else 30.0
            with _remote_request(peer, f"/api/screenshots/{urllib.parse.quote(str(item['id']))}/{kind}", timeout=timeout) as resp:
                with dst.open("wb") as out_f:
                    shutil.copyfileobj(resp, out_f)
            saved += 1
        except Exception as exc:
            errors.append(f"{fname}: {exc}")

    return {"saved": saved, "cancelled": False, "path": str(dest_dir), "errors": errors}


@app.post("/api/screenshots/copy-clipboard")
def api_copy_clipboard(req: ClipboardCopyRequest) -> dict[str, Any]:
    """Copy a local or remote screenshot image to the OS clipboard."""
    if req.peer_id:
        peer = _find_peer(req.peer_id)
        with tempfile.TemporaryDirectory(prefix="steamvault_clip_") as tmpdir:
            tmp_path = Path(tmpdir) / "clipboard_image.jpg"
            with _remote_request(peer, f"/api/screenshots/{urllib.parse.quote(req.screenshot_id)}/image", timeout=20.0) as resp:
                ctype = (resp.headers.get("Content-Type") or "").lower()
                if "png" in ctype:
                    tmp_path = Path(tmpdir) / "clipboard_image.png"
                with tmp_path.open("wb") as out_f:
                    shutil.copyfileobj(resp, out_f)
            try:
                copy_image_to_clipboard(tmp_path)
            except Exception as exc:
                raise HTTPException(status_code=500, detail=str(exc)) from exc
        return {"ok": True}

    result = get_discovery()
    shot = result.screenshots_by_id.get(req.screenshot_id)
    if not shot:
        raise HTTPException(status_code=404, detail="Screenshot not found")
    if shot.media_type == "video":
        raise HTTPException(status_code=400, detail="Clipboard copy is for screenshots; use Download or Copy to Folder for videos")
    try:
        copy_image_to_clipboard(Path(shot.path))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return {"ok": True}


@app.get("/api/machines/discovery")
def api_machines_discovery(refresh: bool = Query(default=False)) -> dict[str, Any]:
    """Aggregate games and stats across This Device and all reachable remote peers."""
    cfg = load_config()
    local_name = cfg.get("device_name") or "This Device"
    local_res = get_discovery(refresh=refresh).summary_dict()

    peers = cfg.get("remote_peers", [])
    qs = "?refresh=true" if refresh else ""
    remote_results: list[tuple[dict[str, Any], dict[str, Any] | None]] = []

    def _fetch(peer: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any] | None]:
        try:
            with _remote_request(peer, f"/api/discovery{qs}", timeout=4.0) as resp:
                return peer, json.loads(resp.read().decode("utf-8", errors="replace"))
        except Exception:
            return peer, None

    if peers:
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(8, len(peers))) as pool:
            remote_results = list(pool.map(_fetch, peers))

    merged_games: dict[str, dict[str, Any]] = {}
    machines: list[dict[str, Any]] = [{"id": "local", "name": local_name, "online": True}]
    offline_peers: list[str] = []

    def _merge_source(source_id: str, source_name: str, data: dict[str, Any]) -> None:
        for g in data.get("games", []):
            gid = str(g["game_id"])
            if gid not in merged_games:
                entry = dict(g)
                entry["machines"] = [{"id": source_id, "name": source_name}]
                entry["machine_ids"] = [source_id]
                entry["primary_source_id"] = source_id
                merged_games[gid] = entry
            else:
                cur = merged_games[gid]
                cur["screenshot_count"] = cur.get("screenshot_count", 0) + g.get("screenshot_count", 0)
                cur["video_count"] = cur.get("video_count", 0) + g.get("video_count", 0)
                cur["image_count"] = cur.get("image_count", 0) + g.get("image_count", 0)
                cur["total_size_bytes"] = cur.get("total_size_bytes", 0) + g.get("total_size_bytes", 0)
                cur["latest_timestamp"] = max(cur.get("latest_timestamp", 0), g.get("latest_timestamp", 0))
                if source_id not in cur["machine_ids"]:
                    cur["machine_ids"].append(source_id)
                    cur["machines"].append({"id": source_id, "name": source_name})

    _merge_source("local", local_name, local_res)

    total_shots = local_res.get("total_screenshots", 0)
    total_videos = local_res.get("total_videos", 0)
    total_size = local_res.get("total_size_bytes", 0)

    for peer, pdata in remote_results:
        pid = str(peer["id"])
        pname = str(peer.get("name") or peer.get("url"))
        if pdata is None:
            machines.append({"id": pid, "name": pname, "online": False})
            offline_peers.append(pname)
            continue
        machines.append({"id": pid, "name": pname, "online": True})
        _merge_source(pid, pname, pdata)
        total_shots += pdata.get("total_screenshots", 0)
        total_videos += pdata.get("total_videos", 0)
        total_size += pdata.get("total_size_bytes", 0)

    games_list = sorted(
        merged_games.values(),
        key=lambda g: (g.get("latest_timestamp", 0), g.get("screenshot_count", 0)),
        reverse=True,
    )

    return {
        "platform": "All Machines",
        "steam_roots": local_res.get("steam_roots", []),
        "accounts": [],
        "machines": machines,
        "offline_peers": offline_peers,
        "total_games": len(games_list),
        "total_screenshots": total_shots,
        "total_videos": total_videos,
        "total_size_bytes": total_size,
        "games": games_list,
    }


@app.get("/api/machines/games/{game_id}/screenshots")
def api_machines_game_shots(game_id: str) -> dict[str, Any]:
    """Fetch a game's screenshots/videos across This Device and all reachable remote peers."""
    cfg = load_config()
    local_name = cfg.get("device_name") or "This Device"
    local_disc = get_discovery()

    combined_shots: list[dict[str, Any]] = []
    game_meta: dict[str, Any] | None = None
    machines_present: list[dict[str, str]] = []

    local_game = next((g for g in local_disc.games if g.game_id == game_id), None)
    if local_game:
        game_meta = local_game.to_dict()
        machines_present.append({"id": "local", "name": local_name})
        for s in local_disc.screenshots_by_game.get(game_id, []):
            d = s.to_dict()
            d["machine_id"] = "local"
            d["machine_name"] = local_name
            d["media_base"] = "/api"
            combined_shots.append(d)

    peers = cfg.get("remote_peers", [])

    def _fetch_game(peer: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any] | None]:
        try:
            with _remote_request(peer, f"/api/games/{urllib.parse.quote(game_id)}/screenshots", timeout=5.0) as resp:
                return peer, json.loads(resp.read().decode("utf-8", errors="replace"))
        except Exception:
            return peer, None

    if peers:
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(8, len(peers))) as pool:
            for peer, pdata in pool.map(_fetch_game, peers):
                if not pdata:
                    continue
                pid = str(peer["id"])
                pname = str(peer.get("name") or peer.get("url"))
                machines_present.append({"id": pid, "name": pname})
                if game_meta is None:
                    game_meta = dict(pdata["game"])
                else:
                    pg = pdata["game"]
                    game_meta["screenshot_count"] += pg.get("screenshot_count", 0)
                    game_meta["video_count"] = game_meta.get("video_count", 0) + pg.get("video_count", 0)
                    game_meta["image_count"] = game_meta.get("image_count", 0) + pg.get("image_count", 0)
                    game_meta["total_size_bytes"] += pg.get("total_size_bytes", 0)
                    game_meta["latest_timestamp"] = max(game_meta.get("latest_timestamp", 0), pg.get("latest_timestamp", 0))
                for s in pdata.get("screenshots", []):
                    d = dict(s)
                    d["machine_id"] = pid
                    d["machine_name"] = pname
                    d["media_base"] = f"/api/remote/peers/{urllib.parse.quote(pid)}"
                    combined_shots.append(d)

    if game_meta is None:
        raise HTTPException(status_code=404, detail="Game not found on any reachable machine")

    combined_shots.sort(key=lambda s: s.get("created_at", 0), reverse=True)
    game_meta["machines"] = machines_present
    return {"game": game_meta, "screenshots": combined_shots}


@app.post("/api/machines/download")
def api_machines_download(req: MixedDownloadRequest) -> dict[str, Any]:
    """Download or copy a mixed selection of local and remote items in one operation."""
    if not req.items:
        raise HTTPException(status_code=400, detail="No items selected")

    local_disc = get_discovery()

    # single item Save As
    if req.mode == "download" and len(req.items) == 1:
        item = req.items[0]
        mid = str(item.get("machine_id") or "local")
        if mid != "local":
            return api_remote_download(RemoteDownloadRequest(peer_id=mid, items=[item], mode="download"))
        res = api_save_as(SaveAsRequest(screenshot_id=str(item["id"])))
        return {
            "saved": 1 if res.get("saved") else 0,
            "cancelled": bool(res.get("cancelled")),
            "path": res.get("path"),
            "errors": [],
        }

    if req.destination_dir:
        dest_dir = Path(req.destination_dir).expanduser()
    else:
        downloads = Path.home() / "Downloads"
        initial = str(downloads) if downloads.is_dir() else str(Path.home())
        picked = pick_folder_dialog(initial)
        if not picked:
            return {"saved": 0, "cancelled": True, "path": None, "errors": []}
        dest_dir = Path(picked).expanduser()

    dest_dir.mkdir(parents=True, exist_ok=True)
    saved = 0
    skipped = 0
    errors: list[str] = []

    for item in req.items:
        mid = str(item.get("machine_id") or "local")
        fname = str(item.get("filename") or f"{item.get('id', 'file')}.jpg")
        try:
            if req.organize_by_game:
                gname = str(item.get("game_name") or "Steam").replace("/", "-").replace("\\", "-").strip() or "Steam"
                target_dir = dest_dir / gname
                target_dir.mkdir(parents=True, exist_ok=True)
            else:
                target_dir = dest_dir
            dst = target_dir / fname

            if mid == "local":
                shot = local_disc.screenshots_by_id.get(str(item["id"]))
                if not shot:
                    continue
                if shot.media_type == "video":
                    if req.skip_duplicates and dst.is_file() and dst.stat().st_size > 0:
                        skipped += 1
                        continue
                    export_steam_clip_to_mp4(Path(shot.clip_video_dir or ""), dst)
                else:
                    src = Path(shot.path)
                    if req.skip_duplicates and dst.is_file() and dst.stat().st_size == src.stat().st_size:
                        skipped += 1
                        continue
                    shutil.copy2(src, dst)
                saved += 1
            else:
                peer = _find_peer(mid)
                if req.skip_duplicates and dst.is_file() and dst.stat().st_size > 0:
                    skipped += 1
                    continue
                kind = "video" if item.get("media_type") == "video" else "image"
                timeout = 120.0 if kind == "video" else 30.0
                with _remote_request(peer, f"/api/screenshots/{urllib.parse.quote(str(item['id']))}/{kind}", timeout=timeout) as resp:
                    with dst.open("wb") as out_f:
                        shutil.copyfileobj(resp, out_f)
                saved += 1
        except Exception as exc:
            errors.append(f"{fname}: {exc}")

    return {"saved": saved, "skipped": skipped, "cancelled": False, "path": str(dest_dir), "errors": errors}


@app.get("/api/update/check")
def api_update_check() -> dict[str, Any]:
    return check_for_update()


@app.post("/api/update/apply")
def api_update_apply() -> dict[str, Any]:
    try:
        return apply_update()
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
