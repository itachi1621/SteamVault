"""Tests for the Valve VDF/ACF parser."""

from app.vdf_parser import parse_vdf


def test_parse_appmanifest():
    sample = '''
    "AppState"
    {
        "appid"     "413150"
        "name"      "Stardew Valley"
        "StateFlags" "4"
    }
    '''
    parsed = parse_vdf(sample)
    assert parsed["AppState"]["appid"] == "413150"
    assert parsed["AppState"]["name"] == "Stardew Valley"


def test_parse_screenshots_vdf_with_shortcutnames():
    sample = '''
    // Steam screenshot manifest
    "screenshots"
    {
        "shortcutnames"
        {
            "15600852250392526848"   "My Indie Game"
        }
        "413150"
        {
            "0"
            {
                "filename"  "413150/screenshots/20250412001401_1.jpg"
                "width"     "1920"
                "height"    "1080"
                "creation"  "1744416841"
                "caption"   "Farm \\"Spring\\" Day 1"
            }
        }
    }
    '''
    parsed = parse_vdf(sample)
    assert parsed["screenshots"]["shortcutnames"]["15600852250392526848"] == "My Indie Game"
    entry = parsed["screenshots"]["413150"]["0"]
    assert entry["width"] == "1920"
    assert entry["caption"] == 'Farm "Spring" Day 1'
