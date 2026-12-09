"""Persistent configuration and local cache management."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / ".data"
CONFIG_FILE = DATA_DIR / "config.json"
GAME_CACHE_FILE = DATA_DIR / "game_names_cache.json"
CREDENTIALS_FILE = DATA_DIR / "credentials.json"
TOKEN_FILE = DATA_DIR / "token.json"

DEFAULT_CONFIG: dict[str, Any] = {
    "custom_steam_paths": [],
    "drive_root_folder": "Steam Screenshots",
    "resolve_online_names": True,
    "export_dir": str(Path.home() / "Pictures" / "Steam Screenshots"),
    "export_organize_by_game": True,
    "export_skip_duplicates": True,
}


def ensure_data_dir() -> Path:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    return DATA_DIR


def load_config() -> dict[str, Any]:
    ensure_data_dir()
    if not CONFIG_FILE.exists():
        return dict(DEFAULT_CONFIG)
    try:
        data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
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
