import json

from movera_tasks.status_text import format_status, survey_text


def test_empty():
    assert format_status() == []


def test_full_status():
    loc = json.dumps({"source": "FUSED", "zone_name": "depo", "lidar_dev": 0.12, "gnss_dev": 0.0,
                      "gnss_mode": "FIX", "speed_limit": 50.0})
    gnss = json.dumps({"mode": "FIX", "sigma": 0.02, "sats": 18})
    lines = format_status(loc, gnss, "Sehpa olculdu", loaded=True, speed=-0.41)
    assert lines == ["Konum: FUSED (depo), sapma lidar 12 cm",
                     "GNSS: FIX 2 cm, 18 uydu",
                     "Hiz 0.41 m/s, sinir %50, YUKLU",
                     "Gorev: Sehpa olculdu"]


def test_gnss_mode_from_arbiter_when_no_quality_topic():
    assert format_status(loc={"source": "LIDAR", "zone": 1, "gnss_mode": "NONE"}) == [
        "Konum: LIDAR (1)", "GNSS: NONE"]


def test_bad_json_and_long_mission_text():
    lines = format_status(loc="bozuk{", gnss="[1, 2]", mission="x " * 60)
    assert len(lines) == 1
    assert lines[0].startswith("Gorev: ") and lines[0].endswith("...")
    assert len(lines[0]) <= len("Gorev: ") + 48


def test_unlimited_speed_not_shown():
    assert format_status(loc={"source": "GNSS", "speed_limit": 0.0}, speed=0.5) == [
        "Konum: GNSS (?)", "Hiz 0.50 m/s"]


def test_survey_text():
    assert survey_text("progress 0.38") == "Haritalama rotasi %38"
    assert survey_text("progress x") == "progress x"
    assert survey_text("SURVEY_DONE") == "SURVEY_DONE"
