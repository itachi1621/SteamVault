"""Google Drive OAuth2 authentication and screenshot upload service."""

from __future__ import annotations

import json
import mimetypes
import threading
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

try:
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload

    GOOGLE_DRIVE_AVAILABLE = True
except ImportError:
    Request = None  # type: ignore[assignment]
    Credentials = None  # type: ignore[assignment]
    InstalledAppFlow = None  # type: ignore[assignment]
    build = None  # type: ignore[assignment]
    MediaFileUpload = None  # type: ignore[assignment]
    GOOGLE_DRIVE_AVAILABLE = False

from .config import CREDENTIALS_FILE, PROJECT_ROOT, TOKEN_FILE, ensure_data_dir, load_config
from .steam_discovery import ScreenshotInfo, ensure_clip_mp4

# drive.file only grants access to files/folders this app creates
SCOPES = ["https://www.googleapis.com/auth/drive.file"]


@dataclass
class UploadJob:
    job_id: str
    status: str = "queued"  # queued | running | completed | failed
    total: int = 0
    uploaded: int = 0
    skipped: int = 0
    failed: int = 0
    current_file: str = ""
    folder_url: str | None = None
    errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        done = self.uploaded + self.skipped + self.failed
        percent = int((done / self.total) * 100) if self.total > 0 else 100
        return {
            "job_id": self.job_id,
            "status": self.status,
            "total": self.total,
            "uploaded": self.uploaded,
            "skipped": self.skipped,
            "failed": self.failed,
            "completed": done,
            "percent": percent,
            "current_file": self.current_file,
            "folder_url": self.folder_url,
            "errors": self.errors,
        }


class GoogleDriveService:
    """Manages Google Drive OAuth2 credentials and background upload jobs."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._auth_in_progress = False
        self._auth_error: str | None = None
        self._jobs: dict[str, UploadJob] = {}

    def _resolve_credentials_file(self) -> Path | None:
        # check app data dir first, then fall back to project root for manual drops
        if CREDENTIALS_FILE.is_file():
            return CREDENTIALS_FILE
        root_creds = PROJECT_ROOT / "credentials.json"
        if root_creds.is_file():
            return root_creds
        return None

    def save_credentials_json(self, content: bytes) -> None:
        """Validate and store a Google OAuth 2.0 client secrets JSON file."""
        try:
            parsed = json.loads(content.decode("utf-8"))
        except Exception as exc:
            raise ValueError(f"Invalid JSON file: {exc}") from exc

        if not isinstance(parsed, dict) or not ("installed" in parsed or "web" in parsed):
            raise ValueError(
                "Invalid Google OAuth credentials file. Expected a Desktop App credentials.json "
                "from Google Cloud Console containing an 'installed' section."
            )

        ensure_data_dir()
        CREDENTIALS_FILE.write_text(json.dumps(parsed, indent=2), encoding="utf-8")

    def _load_credentials(self) -> Any:
        if not GOOGLE_DRIVE_AVAILABLE or not TOKEN_FILE.is_file():
            return None
        try:
            creds = Credentials.from_authorized_user_file(str(TOKEN_FILE), SCOPES)
            if creds and creds.expired and creds.refresh_token:
                creds.refresh(Request())
                TOKEN_FILE.write_text(creds.to_json(), encoding="utf-8")
            if creds and creds.valid:
                return creds
        except Exception:
            return None
        return None

    def get_status(self) -> dict[str, Any]:
        creds_path = self._resolve_credentials_file()
        creds = self._load_credentials()
        cfg = load_config()
        return {
            "has_credentials": creds_path is not None,
            "credentials_path": str(creds_path) if creds_path else str(CREDENTIALS_FILE),
            "authenticated": creds is not None,
            "auth_in_progress": self._auth_in_progress,
            "auth_error": self._auth_error,
            "drive_root_folder": cfg.get("drive_root_folder", "Steam Screenshots"),
        }

    def start_auth_flow(self) -> dict[str, Any]:
        """Launch OAuth2 browser consent flow in a background thread."""
        if not GOOGLE_DRIVE_AVAILABLE:
            raise FileNotFoundError(
                "Google Drive libraries are not installed in agent-only mode. Install requirements.txt for Drive uploads."
            )
        creds_path = self._resolve_credentials_file()
        if not creds_path:
            raise FileNotFoundError(
                "No Google OAuth credentials.json found. Upload your Desktop App credentials.json first."
            )

        with self._lock:
            if self._auth_in_progress:
                return {"started": True, "message": "Authentication already in progress."}
            self._auth_in_progress = True
            self._auth_error = None

        def _worker() -> None:
            try:
                flow = InstalledAppFlow.from_client_secrets_file(str(creds_path), SCOPES)
                # port=0 lets the OS pick a free loopback port for the OAuth callback
                creds = flow.run_local_server(
                    port=0,
                    open_browser=True,
                    success_message="Connected to Steam Screenshot Manager! You can close this tab.",
                )
                ensure_data_dir()
                TOKEN_FILE.write_text(creds.to_json(), encoding="utf-8")
            except Exception as exc:
                with self._lock:
                    self._auth_error = str(exc)
            finally:
                with self._lock:
                    self._auth_in_progress = False

        threading.Thread(target=_worker, daemon=True).start()
        return {"started": True, "message": "Browser opened for Google Drive authorization."}

    def disconnect(self) -> None:
        if TOKEN_FILE.is_file():
            TOKEN_FILE.unlink()
        with self._lock:
            self._auth_error = None

    def _find_or_create_folder(self, service: Any, name: str, parent_id: str | None = None) -> tuple[str, str]:
        safe_name = name.replace("'", "\\'")
        query = (
            f"mimeType='application/vnd.google-apps.folder' "
            f"and name='{safe_name}' and trashed=false"
        )
        if parent_id:
            query += f" and '{parent_id}' in parents"
        else:
            query += " and 'root' in parents"

        resp = (
            service.files()
            .list(q=query, spaces="drive", fields="files(id, name, webViewLink)", pageSize=5)
            .execute()
        )
        files = resp.get("files", [])
        if files:
            folder_id = files[0]["id"]
            link = files[0].get("webViewLink") or f"https://drive.google.com/drive/folders/{folder_id}"
            return folder_id, link

        metadata: dict[str, Any] = {
            "name": name,
            "mimeType": "application/vnd.google-apps.folder",
        }
        if parent_id:
            metadata["parents"] = [parent_id]

        created = (
            service.files()
            .create(body=metadata, fields="id, webViewLink")
            .execute()
        )
        folder_id = created["id"]
        link = created.get("webViewLink") or f"https://drive.google.com/drive/folders/{folder_id}"
        return folder_id, link

    def _file_exists_in_folder(self, service: Any, filename: str, folder_id: str) -> bool:
        safe_name = filename.replace("'", "\\'")
        query = f"name='{safe_name}' and '{folder_id}' in parents and trashed=false"
        resp = service.files().list(q=query, spaces="drive", fields="files(id)", pageSize=1).execute()
        return bool(resp.get("files"))

    def start_upload(
        self,
        screenshots: list[ScreenshotInfo],
        root_folder_name: str | None = None,
        skip_duplicates: bool = True,
    ) -> UploadJob:
        creds = self._load_credentials()
        if not creds:
            raise PermissionError("Google Drive is not connected. Please sign in first.")
        if not screenshots:
            raise ValueError("No screenshots selected for upload.")

        cfg = load_config()
        target_root = (root_folder_name or cfg.get("drive_root_folder") or "Steam Screenshots").strip()
        if not target_root:
            target_root = "Steam Screenshots"

        job = UploadJob(job_id=uuid.uuid4().hex[:12], status="queued", total=len(screenshots))
        with self._lock:
            self._jobs[job.job_id] = job

        def _upload_worker() -> None:
            job.status = "running"
            try:
                # cache_discovery=False avoids noisy oauth2client file_cache warnings
                service = build("drive", "v3", credentials=creds, cache_discovery=False)
                root_id, root_url = self._find_or_create_folder(service, target_root)
                job.folder_url = root_url

                game_folder_cache: dict[str, tuple[str, str]] = {}
                unique_games = {s.game_name for s in screenshots}

                for shot in screenshots:
                    job.current_file = f"{shot.game_name} / {shot.filename}"
                    try:
                        # strip path separators from game names before creating Drive subfolders
                        game_folder_name = shot.game_name.replace("/", "-").replace("\\", "-").strip() or shot.game_id
                        if game_folder_name not in game_folder_cache:
                            game_folder_cache[game_folder_name] = self._find_or_create_folder(
                                service, game_folder_name, parent_id=root_id
                            )
                        folder_id, folder_url = game_folder_cache[game_folder_name]
                        # if everything is from one game, link straight to that game's folder
                        if len(unique_games) == 1:
                            job.folder_url = folder_url

                        if skip_duplicates and self._file_exists_in_folder(service, shot.filename, folder_id):
                            job.skipped += 1
                            continue

                        if shot.media_type == "video":
                            upload_path = str(ensure_clip_mp4(shot))
                            mime_type = "video/mp4"
                        else:
                            upload_path = shot.path
                            mime_type, _ = mimetypes.guess_type(shot.path)
                            mime_type = mime_type or "image/jpeg"

                        media = MediaFileUpload(
                            upload_path,
                            mimetype=mime_type,
                            resumable=True,
                        )
                        metadata = {
                            "name": shot.filename,
                            "parents": [folder_id],
                            "description": f"Steam screenshot from {shot.game_name} (App ID: {shot.game_id})",
                        }
                        service.files().create(body=metadata, media_body=media, fields="id").execute()
                        job.uploaded += 1
                    except Exception as exc:
                        job.failed += 1
                        job.errors.append(f"{shot.filename}: {exc}")

                job.current_file = ""
                job.status = "completed" if job.failed < job.total else "failed"
            except Exception as exc:
                job.status = "failed"
                job.errors.append(str(exc))
                job.current_file = ""

        threading.Thread(target=_upload_worker, daemon=True).start()
        return job

    def get_job(self, job_id: str) -> UploadJob | None:
        with self._lock:
            return self._jobs.get(job_id)


drive_service = GoogleDriveService()
