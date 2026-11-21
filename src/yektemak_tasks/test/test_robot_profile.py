import pytest

from yektemak_tasks.robot_profile import (agent_params, check, derive, lift_pid, load_profile,
                                          payload_kg, polygon, port_world_name)


@pytest.mark.parametrize("name", ["small", "port_large"])
def test_profiles_are_physically_consistent(name):
    assert check(load_profile(name)) == []


def test_small_profile_reproduces_legacy_values():
    p = load_profile("small")
    d = derive(p, "corners")
    assert d["footprint_empty"] == [0.53, 0.25, -0.53, -0.25]
    assert d["footprint_loaded"] == [0.62, 0.42, -0.62, -0.42]
    assert d["load_box"] == [-0.66, 0.66, -0.46, 0.46]
    assert d["runner_spacing"] == pytest.approx(0.68)
    assert d["runner_end_to_center"] == pytest.approx(0.55)
    assert derive(p, "front_rear")["footprint_empty"][2] == pytest.approx(-0.42)


def test_lift_pid_formula():
    pid = lift_pid(load_profile("small"))
    # 6 kg platform + 55 kg palet, w = 26 rad/s, z = 0.65 -> eski elle ayar (40000 / 2000)
    assert pid["kp"] == pytest.approx(61 * 26 ** 2, rel=1e-3)
    assert pid["kd"] == pytest.approx(2 * 0.65 * 26 * 61, rel=1e-3)
    assert abs(pid["kp"] - 40000) / 40000 < 0.05


def test_large_profile_decisions():
    p = load_profile("port_large")
    d = derive(p)
    assert d["lateral_clearance"] == pytest.approx(0.10)        # her yanda 10 cm
    assert d["v_loaded"] == pytest.approx(1.0, abs=0.01)
    assert d["station_spacing_min"] > p["load"]["length"]
    assert d["dock_max_range"] > p["dock"]["predock_distance"] + p["load"]["runner_length"] / 2


def test_agent_params_and_names():
    a = agent_params(load_profile("port_large"))
    assert a["footprint_loaded"][0] == pytest.approx(1.22)
    assert all(isinstance(v, float) for v in a["footprint_empty"])
    assert polygon([1.0, 0.5, -1.0, -0.5]) == "[[1.0, 0.5], [1.0, -0.5], [-1.0, -0.5], [-1.0, 0.5]]"
    assert port_world_name("small") == "port"
    assert port_world_name("port_large") == "port_large"


def test_payload_capacity_per_profile():
    small, large = load_profile("small"), load_profile("port_large")
    assert payload_kg(small) == pytest.approx(500.0)
    assert payload_kg(large) == pytest.approx(2000.0)
    assert payload_kg(large) > payload_kg(small)
    assert payload_kg({"load": {"mass": 1}}) is None
    bad = dict(small, payload_kg=10.0)
    assert any("payload_kg" in e for e in check(bad))
