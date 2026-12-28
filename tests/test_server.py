"""API integration tests for the FastAPI server."""

from fastapi.testclient import TestClient

from app import server
from tests.test_steam_discovery import _build_mock_steam


def test_api_discovery_gallery_export_and_delete(tmp_path, monkeypatch):
    mock_steam = _build_mock_steam(tmp_path)
    monkeypatch.setattr("app.steam_discovery.find_steam_roots", lambda custom_paths=None: [mock_steam])
    server.reset_discovery_cache()

    client = TestClient(server.app)

    # Index page loads
    r = client.get("/")
    assert r.status_code == 200
    assert "SteamVault" in r.text

    # Discovery returns only the 2 games with screenshots
    disc = client.get("/api/discovery?refresh=true").json()
    assert disc["total_games"] == 2
    assert disc["total_screenshots"] == 3

    # Fetch screenshots for Stardew Valley
    g = client.get("/api/games/413150/screenshots").json()
    assert g["game"]["name"] == "Stardew Valley"
    assert len(g["screenshots"]) == 2
    shot_id = g["screenshots"][0]["id"]

    # Thumbnail & full image endpoints work
    assert client.get(f"/api/screenshots/{shot_id}/thumb").status_code == 200
    assert client.get(f"/api/screenshots/{shot_id}/image").status_code == 200

    # Export single screenshot works
    export_dir = tmp_path / "exports"
    exp = client.post(
        "/api/screenshots/export",
        json={"screenshot_ids": [shot_id], "destination_dir": str(export_dir), "organize_by_game": True},
    )
    assert exp.status_code == 200
    assert exp.json()["copied"] == 1
    assert exp.json()["skipped"] == 0
    assert any((export_dir / "Stardew Valley").iterdir())

    # Export whole game skips already-copied file and copies the remaining one
    exp_game = client.post(
        "/api/screenshots/export",
        json={"game_id": "413150", "destination_dir": str(export_dir), "organize_by_game": True, "skip_duplicates": True},
    )
    assert exp_game.status_code == 200
    assert exp_game.json()["copied"] == 1
    assert exp_game.json()["skipped"] == 1

    # Presets endpoint returns local/cloud options
    presets = client.get("/api/export/presets")
    assert presets.status_code == 200
    assert len(presets.json()["presets"]) >= 1

    # Save-As endpoint writes file to user-selected path
    save_target = tmp_path / "saved_shot.jpg"
    monkeypatch.setattr("app.server.pick_save_file_dialog", lambda default_name, initial_dir=None: str(save_target))
    save_res = client.post("/api/screenshots/save-as", json={"screenshot_id": shot_id})
    assert save_res.status_code == 200
    assert save_res.json()["saved"] is True
    assert save_target.is_file()

    # Download-selected endpoint for multiple items
    dl_dir = tmp_path / "downloads"
    all_ids = [s["id"] for s in g["screenshots"]]
    monkeypatch.setattr("app.server.pick_folder_dialog", lambda initial_dir=None: str(dl_dir))
    dl_res = client.post("/api/screenshots/download-selected", json={"screenshot_ids": all_ids})
    assert dl_res.status_code == 200
    assert dl_res.json()["saved"] == 2
    assert len(list(dl_dir.iterdir())) == 2

    # Delete removes the screenshot and updates discovery count
    del_res = client.post("/api/screenshots/delete", json={"screenshot_ids": [shot_id]})
    assert del_res.status_code == 200
    assert del_res.json()["deleted"] == 1

    disc_after = client.get("/api/discovery").json()
    assert disc_after["total_screenshots"] == 2


def test_drive_credentials_validation():
    client = TestClient(server.app)
    r = client.post(
        "/api/drive/credentials",
        files={"file": ("bad.json", b'{"not": "oauth"}', "application/json")},
    )
    assert r.status_code == 400
    assert "installed" in r.json()["detail"]


def test_remote_sharing_status_and_pin_guard():
    client = TestClient(server.app)
    status = client.get("/api/remote/status")
    assert status.status_code == 200
    pin = status.json()["pin"]
    assert len(pin) >= 6

    # quick connect mode (require_pin=False) allows ping without PIN
    client.post("/api/remote/config", json={"require_pin": False})
    assert client.get("/api/share/ping").status_code == 200

    # hardened mode (require_pin=True) blocks missing/wrong PIN and accepts valid PIN
    client.post("/api/remote/config", json={"require_pin": True})
    assert client.get("/api/share/ping").status_code == 401
    assert client.get("/api/share/ping", headers={"X-SteamVault-Pin": "000000"}).status_code == 401
    ok = client.get("/api/share/ping", headers={"X-SteamVault-Pin": pin})
    assert ok.status_code == 200
    assert ok.json()["ok"] is True

    # reset back to default quick connect
    client.post("/api/remote/config", json={"require_pin": False})

    # unified all-machines discovery works
    all_disc = client.get("/api/machines/discovery")
    assert all_disc.status_code == 200
    assert len(all_disc.json()["machines"]) >= 1


def test_update_version_parsing():
    from app.updater import parse_version

    assert parse_version("v1.2.0") > parse_version("1.1.0")
    assert parse_version("v1.1.0") == parse_version("1.1.0")
    assert parse_version("v2.0.0") > parse_version("1.9.9")


def test_incremental_change_detection(tmp_path, monkeypatch):
    mock_steam = _build_mock_steam(tmp_path)
    monkeypatch.setattr("app.steam_discovery.find_steam_roots", lambda custom_paths=None: [mock_steam])
    server.reset_discovery_cache()

    client = TestClient(server.app)

    # Initial discovery & revision
    c0 = client.get("/api/changes").json()
    assert c0["total_games"] == 2
    assert c0["total_screenshots"] == 3
    rev0 = c0["revision"]
    assert rev0

    # Unchanged library reports changed=False without rescanning
    c_same = client.get(f"/api/changes?since={rev0}").json()
    assert c_same["changed"] is False
    assert c_same["revision"] == rev0

    # Add a new screenshot to an existing game (Stardew Valley: 413150)
    shots_dir = mock_steam / "userdata" / "12345678" / "760" / "remote" / "413150" / "screenshots"
    (shots_dir / "20261227230000_1.jpg").write_bytes(b"\xff\xd8\xff\xd9")

    c1 = client.get(f"/api/changes?since={rev0}").json()
    assert c1["changed"] is True
    assert c1["revision"] != rev0
    assert c1["total_screenshots"] == 4

    # Add a brand-new game with a screenshot
    new_game_shots = mock_steam / "userdata" / "12345678" / "760" / "remote" / "1091500" / "screenshots"
    new_game_shots.mkdir(parents=True)
    (new_game_shots / "20261227230100_1.png").write_bytes(b"\x89PNG\r\n\x1a\n")

    c2 = client.get(f"/api/changes?since={c1['revision']}").json()
    assert c2["changed"] is True
    assert c2["total_games"] == 3
    assert c2["total_screenshots"] == 5


def test_refresh_linux_desktop_icon(tmp_path, monkeypatch):
    import sys
    from app.updater import _refresh_linux_desktop_icon

    if not sys.platform.startswith("linux"):
        return

    fake_home = tmp_path / "home"
    app_dir = fake_home / ".local" / "share" / "applications"
    app_dir.mkdir(parents=True)
    desktop = app_dir / "steamvault.desktop"
    desktop.write_text("[Desktop Entry]\nName=SteamVault\nIcon=/old/path/steamvault.svg\n", encoding="utf-8")

    assets_dir = tmp_path / "assets"
    assets_dir.mkdir()
    (assets_dir / "steamvault.png").write_bytes(b"\x89PNG\r\n\x1a\nNEWICON")

    monkeypatch.setattr("pathlib.Path.home", lambda: fake_home)
    assert _refresh_linux_desktop_icon(assets_dir) is True

    installed = fake_home / ".local" / "share" / "icons" / "hicolor" / "256x256" / "apps" / "steamvault.png"
    assert installed.read_bytes() == b"\x89PNG\r\n\x1a\nNEWICON"
    assert f"Icon={installed}" in desktop.read_text(encoding="utf-8")
