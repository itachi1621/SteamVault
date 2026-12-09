"""Tests for cross-platform Steam screenshot discovery."""

from pathlib import Path

from app.steam_discovery import discover_screenshots


def _build_mock_steam(tmp_path: Path) -> Path:
    steam = tmp_path / "Steam"
    steamapps = steam / "steamapps"
    steamapps.mkdir(parents=True)

    # Installed game manifest
    (steamapps / "appmanifest_413150.acf").write_text(
        '"AppState"\n{\n  "appid" "413150"\n  "name" "Stardew Valley"\n}\n',
        encoding="utf-8",
    )
    (steamapps / "appmanifest_999999.acf").write_text(
        '"AppState"\n{\n  "appid" "999999"\n  "name" "Empty Game"\n}\n',
        encoding="utf-8",
    )

    acc = steam / "userdata" / "12345678"
    (acc / "config").mkdir(parents=True)
    (acc / "config" / "localconfig.vdf").write_text(
        '"UserLocalConfigStore"\n{\n  "friends"\n  {\n    "PersonaName" "TestPlayer"\n  }\n}\n',
        encoding="utf-8",
    )

    s760 = acc / "760"
    remote = s760 / "remote"

    # Game with 2 screenshots + thumbnail
    g1_shots = remote / "413150" / "screenshots"
    (g1_shots / "thumbnails").mkdir(parents=True)
    (g1_shots / "20250412001401_1.jpg").write_bytes(b"\xff\xd8\xff\xe0fakejpg1")
    (g1_shots / "thumbnails" / "20250412001401_1.jpg").write_bytes(b"\xff\xd8\xff\xe0thumb1")
    (g1_shots / "20250413011206_1.png").write_bytes(b"\x89PNG\r\n\x1a\nfakepng2")

    # Game with empty screenshots folder (must NOT appear in game list)
    (remote / "999999" / "screenshots").mkdir(parents=True)

    # Non-Steam shortcut with 1 screenshot
    shortcut_id = "15600852250392526848"
    g2_shots = remote / shortcut_id / "screenshots"
    g2_shots.mkdir(parents=True)
    (g2_shots / "20241120224946_1.jpg").write_bytes(b"\xff\xd8\xff\xe0shortcutjpg")

    (s760 / "screenshots.vdf").write_text(
        f'''
        "screenshots"
        {{
            "shortcutnames"
            {{
                "{shortcut_id}" "Custom Non-Steam Game"
            }}
            "413150"
            {{
                "0"
                {{
                    "filename" "413150/screenshots/20250412001401_1.jpg"
                    "width" "1920"
                    "height" "1080"
                    "creation" "1744416841"
                }}
            }}
        }}
        ''',
        encoding="utf-8",
    )
    return steam


def test_discover_only_games_with_screenshots(tmp_path, monkeypatch):
    mock_steam = _build_mock_steam(tmp_path)
    monkeypatch.setattr("app.steam_discovery.find_steam_roots", lambda custom_paths=None: [mock_steam])

    res = discover_screenshots(resolve_online_names=False)
    assert res.total_screenshots == 3
    assert len(res.games) == 2

    names_by_id = {g.game_id: g.name for g in res.games}
    assert names_by_id["413150"] == "Stardew Valley"
    assert names_by_id["15600852250392526848"] == "Custom Non-Steam Game"
    assert "999999" not in names_by_id

    assert res.accounts[0]["persona_name"] == "TestPlayer"
    stardew_shots = res.screenshots_by_game["413150"]
    assert len(stardew_shots) == 2
    jpg = next(s for s in stardew_shots if s.filename.endswith(".jpg"))
    assert jpg.width == 1920
    assert jpg.height == 1080
    assert jpg.thumbnail_path is not None


def test_discover_steam_video_clips(tmp_path, monkeypatch):
    mock_steam = _build_mock_steam(tmp_path)
    clip_dir = mock_steam / "userdata" / "12345678" / "gamerecordings" / "clips" / "clip_downloaded_20260219_051613"
    stream_dir = clip_dir / "video" / "fg_413150_20260219_044213"
    stream_dir.mkdir(parents=True)
    (clip_dir / "thumbnail.jpg").write_bytes(b"\xff\xd8\xff\xe0vthumb")
    (stream_dir / "init-stream0.m4s").write_bytes(b"init0")
    (stream_dir / "chunk-stream0-00001.m4s").write_bytes(b"chunk0")
    (stream_dir / "session.mpd").write_text(
        '<?xml version="1.0"?><MPD mediaPresentationDuration="PT1M30.5S">'
        '<Period><AdaptationSet contentType="video" maxWidth="1920" maxHeight="1080"/></Period></MPD>',
        encoding="utf-8",
    )

    monkeypatch.setattr("app.steam_discovery.find_steam_roots", lambda custom_paths=None: [mock_steam])
    res = discover_screenshots(resolve_online_names=False)
    assert res.total_videos == 1
    stardew_items = res.screenshots_by_game["413150"]
    vids = [s for s in stardew_items if s.media_type == "video"]
    assert len(vids) == 1
    assert vids[0].filename == "clip_20260219_051613.mp4"
    assert vids[0].duration_seconds == 90.5
    assert vids[0].width == 1920
    assert vids[0].height == 1080
