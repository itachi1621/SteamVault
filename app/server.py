"""FastAPI web backend for Steam Screenshot Manager."""

from __future__ import annotations

import shutil
import sys
import threading
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import __version__
from .config import load_config, save_config
from .drive_service import drive_service
from .steam_discovery import (
    DiscoveryResult,
    detect_export_presets,
    discover_screenshots,
    ensure_clip_mp4,
    export_steam_clip_to_mp4,
    pick_folder_dialog,
    pick_save_file_dialog,
    reveal_in_file_manager,
)


def _resolve_static_dir() -> Path:
    # PyInstaller unpacks bundled data files into sys._MEIPASS at runtime
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS) / "app" / "static"  # type: ignore[attr-defined]
    return Path(__file__).resolve().parent / "static"


STATIC_DIR = _resolve_static_dir()

app = FastAPI(title="Steam Screenshot Manager", version=__version__)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

_state_lock = threading.Lock()
_cached_discovery: DiscoveryResult | None = None


def get_discovery(refresh: bool = False) -> DiscoveryResult:
    global _cached_discovery
    with _state_lock:
        if _cached_discovery is None or refresh:
            _cached_discovery = discover_screenshots()
        return _cached_discovery


def reset_discovery_cache() -> None:
    global _cached_discovery
    with _state_lock:
        _cached_discovery = None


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


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/discovery")
def api_discovery(refresh: bool = Query(default=False)) -> dict[str, Any]:
    result = get_discovery(refresh=refresh)
    return result.summary_dict()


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
