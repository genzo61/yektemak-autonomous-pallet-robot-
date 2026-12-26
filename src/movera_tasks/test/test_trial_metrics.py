import importlib.util
import math
import os

import pytest
import yaml

from movera_tasks.trial_metrics import crab_angles, fleet_trial, percentile, rect_circle_clearance, summarize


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


# ---------------------------------------------------------------- fleet_result.yaml
def fleet_result(**kw):
    order = {"ref": "O1", "id": "T1", "state": "done", "robot": "cart1", "accepted_s": 5.0, "finished_s": 65.0}
    r = {"orders": 1, "done": 1, "rejections": 1, "rejections_ok": 1, "ok": True, "order_list": [order],
         "rejection_list": [{"ref": "R1", "expected": "LOAD_MISMATCH", "got": "LOAD_MISMATCH"}]}
    r.update(kw)
    return r


PLAN = {"orders": [{"external_ref": "O1"}], "expect_rejected": [{"external_ref": "R1"}]}


def test_fleet_success():
    r = fleet_trial(fleet_result(), PLAN)
    assert r["ok"] and r["problems"] == []
    assert r["goals"][0]["time"] == 60.0 and r["fleet"]["robots"] == ["cart1"]


def test_fleet_missing_delivery_found_from_plan():
    r = fleet_trial(fleet_result(), {"orders": [{"external_ref": "O1"}, {"external_ref": "O2"}]})
    assert not r["ok"] and r["fleet"]["missing"] == 1


@pytest.mark.parametrize("state,outcome", [("failed", "failed"), ("cancelled", "cancelled"),
                                           ("running", "timed_out"), ("rejected", "rejected")])
def test_fleet_outcomes_reported_separately(state, outcome):
    order = {"ref": "O1", "id": None if state == "rejected" else "T1", "state": state, "robot": "cart1"}
    r = fleet_trial(fleet_result(order_list=[order], done=0, ok=False), PLAN)
    assert not r["ok"] and r["fleet"][outcome] == 1 and r["goals"][0]["outcome"] == outcome


def test_fleet_unexpected_acceptance_fails():
    rej = [{"ref": "R1", "expected": "LOAD_MISMATCH", "got": "ACCEPTED"}]
    r = fleet_trial(fleet_result(rejection_list=rej, rejections_ok=0, ok=False), PLAN)
    assert not r["ok"] and r["fleet"]["rejections_wrong"] == 1


@pytest.mark.parametrize("bad", [None, [], "x", {}, {"ok": True}, fleet_result(done=2), fleet_result(ok=False),
                                 fleet_result(order_list=[]), fleet_result(order_list=None),
                                 fleet_result(rejection_list=[]), fleet_result(orders=3)])
def test_fleet_broken_or_inconsistent_result_is_failure(bad):
    r = fleet_trial(bad, PLAN)
    assert not r["ok"] and r["problems"]


def _run_trials():
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "tools", "run_trials.py")
    spec = importlib.util.spec_from_file_location("run_trials", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_run_trials_reads_fleet_result(tmp_path):
    rt = _run_trials()
    (tmp_path / "fleet_layout.yaml").write_text(yaml.safe_dump(PLAN))
    (tmp_path / "fleet_result.yaml").write_text(yaml.safe_dump(fleet_result()))
    assert rt.trial_result(str(tmp_path))["ok"]


def test_run_trials_missing_or_broken_file_is_failure(tmp_path):
    rt = _run_trials()
    r = rt.trial_result(str(tmp_path))
    assert not r["ok"] and r["problems"]
    (tmp_path / "fleet_result.yaml").write_text("ok: [true")
    r = rt.trial_result(str(tmp_path))
    assert not r["ok"] and r["problems"]


def test_run_trials_nav_result_still_supported(tmp_path):
    goal = {"succeeded": True, "sim_time_s": 10.0, "arrival_error_cm": 4.0}
    (tmp_path / "nav_result.yaml").write_text(yaml.safe_dump({"goals": [goal]}))
    r = _run_trials().trial_result(str(tmp_path))
    assert r["ok"] and r["goals"][0]["error"] == 0.04
