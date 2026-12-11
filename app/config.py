"""Persistent configuration and local cache management."""

from __future__ import annotations

import json
import os
import secrets
import socket
import sys
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _resolve_data_dir() -> Path:
    # env var takes precedence (used by Docker); frozen builds go to OS config dir
    env_dir = os.environ.get("STEAMVAULT_DATA_DIR", "").strip()
    if env_dir:
        return Path(env_dir).expanduser()
    if getattr(sys, "frozen", False):
        if sys.platform == "win32":
            base = Path(os.environ.get("APPDATA") or (Path.home() / "AppData" / "Roaming"))
            return base / "SteamVault"
        if sys.platform == "darwin":
            return Path.home() / "Library" / "Application Support" / "SteamVault"
        xdg = os.environ.get("XDG_CONFIG_HOME")
        base = Path(xdg) if xdg else (Path.home() / ".config")
        return base / "SteamVault"
    return PROJECT_ROOT / ".data"


DATA_DIR = _resolve_data_dir()
CONFIG_FILE = DATA_DIR / "config.json"
GAME_CACHE_FILE = DATA_DIR / "game_names_cache.json"
HEADER_CACHE_FILE = DATA_DIR / "header_urls_cache.json"
CREDENTIALS_FILE = DATA_DIR / "credentials.json"
TOKEN_FILE = DATA_DIR / "token.json"
VIDEO_CACHE_DIR = DATA_DIR / "video_cache"

DEFAULT_CONFIG: dict[str, Any] = {
    "custom_steam_paths": [],
    "drive_root_folder": "Steam Screenshots",
    "resolve_online_names": True,
    "export_dir": os.environ.get("STEAMVAULT_EXPORT_DIR") or str(Path.home() / "Pictures" / "Steam Screenshots"),
    "export_organize_by_game": True,
    "export_skip_duplicates": True,
    "remote_sharing_enabled": False,
    "remote_port": 8766,
    "remote_require_pin": False,
    "remote_pin": "",
    "device_name": socket.gethostname() or "SteamVault",
    "remote_peers": [],
}


def ensure_remote_pin(cfg: dict[str, Any]) -> str:
    """Return existing 6-digit sharing PIN or generate and persist a new one."""
    pin = str(cfg.get("remote_pin", "")).strip()
    if pin:
        return pin
    pin = f"{secrets.randbelow(900000) + 100000}"
    cfg["remote_pin"] = pin
    save_config(cfg)
    return pin


def ensure_data_dir() -> Path:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    return DATA_DIR


def load_config() -> dict[str, Any]:
    ensure_data_dir()
    if not CONFIG_FILE.exists():
        return dict(DEFAULT_CONFIG)
    try:
        data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        # merge with defaults so newly added keys still exist for older config files
        merged = dict(DEFAULT_CONFIG)
        if isinstance(data, dict):
            merged.update(data)
        return merged
    except Exception:
        return dict(DEFAULT_CONFIG)


def save_config(cfg: dict[str, Any]) -> dict[str, Any]:
    ensure_data_dir()
    merged = dict(DEFAULT_CONFIG)
    merged.update(cfg)
    CONFIG_FILE.write_text(json.dumps(merged, indent=2), encoding="utf-8")
    return merged


def load_game_name_cache() -> dict[str, str]:
    ensure_data_dir()
    if not GAME_CACHE_FILE.exists():
        return {}
    try:
        data = json.loads(GAME_CACHE_FILE.read_text(encoding="utf-8"))
        return {str(k): str(v) for k, v in data.items()} if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_game_name_cache(cache: dict[str, str]) -> None:
    ensure_data_dir()
    GAME_CACHE_FILE.write_text(json.dumps(cache, indent=2, sort_keys=True), encoding="utf-8")


def load_header_url_cache() -> dict[str, str]:
    ensure_data_dir()
    if not HEADER_CACHE_FILE.exists():
        return {}
    try:
        data = json.loads(HEADER_CACHE_FILE.read_text(encoding="utf-8"))
        return {str(k): str(v) for k, v in data.items()} if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_header_url_cache(cache: dict[str, str]) -> None:
    ensure_data_dir()
    HEADER_CACHE_FILE.write_text(json.dumps(cache, indent=2, sort_keys=True), encoding="utf-8")
