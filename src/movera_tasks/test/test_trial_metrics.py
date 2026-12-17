import math

import pytest

from movera_tasks.trial_metrics import crab_angles, percentile, rect_circle_clearance, summarize


def test_clearance_front_side_corner_and_inside():
    # govde 2.4 x 1.4, orijinde, yon 0; daire r=0.25
    assert rect_circle_clearance(0, 0, 0, 1.2, 0.7, 2.0, 0.0, 0.25) == pytest.approx(0.55)
    assert rect_circle_clearance(0, 0, 0, 1.2, 0.7, 0.0, -1.5, 0.25) == pytest.approx(0.55)
    assert rect_circle_clearance(0, 0, 0, 1.2, 0.7, 1.5, 1.1, 0.0) == pytest.approx(0.5)
    assert rect_circle_clearance(0, 0, 0, 1.2, 0.7, 1.0, 0.0, 0.25) < 0          # temas


def test_clearance_rotated_robot():
    # 90 derece donuk govde: uzun eksen y boyunca
    assert rect_circle_clearance(5, 5, math.pi / 2, 1.2, 0.7, 5.0, 7.0, 0.25) == pytest.approx(0.55)
    assert rect_circle_clearance(5, 5, math.pi / 2, 1.2, 0.7, 7.0, 5.0, 0.25) == pytest.approx(1.05)


def test_crab_angles_forward_backward_sideways():
    fwd = [(0, 0, 0, 0), (1, 1, 0, 0)]
    back = [(0, 0, 0, 0), (1, -1, 0, 0)]
    side = [(0, 0, 0, 0), (1, 0, 1, 0)]
    slow = [(0, 0, 0, 0), (1, 0.1, 0, 0)]
    assert crab_angles(fwd) == [pytest.approx(0)]
    assert crab_angles(back) == [pytest.approx(0)]
    assert crab_angles(side) == [pytest.approx(90)]
    assert crab_angles(slow) == []


def test_percentile():
    assert percentile([], 50) is None
    assert percentile([3, 1, 2], 50) == 2
    assert percentile([0, 10], 95) == pytest.approx(9.5)


def test_summarize():
    trials = [
        {"ok": True, "goals": [{"ok": True, "time": 10, "error": 0.05}, {"ok": True, "time": 20, "error": 0.1}]},
        {"ok": False, "goals": [{"ok": True, "time": 12, "error": 0.07}, {"ok": False, "time": 50, "error": 4.0}]},
    ]
    s = summarize(trials)
    assert (s["trials"], s["trials_ok"], s["goals"], s["goals_ok"]) == (2, 1, 4, 3)
    assert s["goal_time_s"]["p50"] == 12
    assert s["arrival_error_m"]["max"] == pytest.approx(0.1)
    assert s["trial_time_s"]["p50"] == 30
