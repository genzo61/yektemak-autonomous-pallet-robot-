"""Sarj dogrulamasi ve pil kabul kurallari."""

import json
import math

import pytest

from movera_tasks.approach import energy_ok, is_home_charge, loaded_decision, task_admission
from movera_tasks.charging import ChargeMonitor, charge_outcome, parse_feedback

HOME = [1.0, 2.0, 0.0]
CHARGE = {"id": "T1", "kind": "goto", "pose": HOME, "purpose": "charge", "source": "system"}
MOVE = {"id": "T2", "kind": "transport"}
FB = json.dumps({"contact": True, "charging": True, "current_a": 20.0})


# ---------------------------------------------------------------- gorev kabulu
def admit(task, battery, dist=10.0, lock=False, loaded=False):
    return task_admission(task, battery, lock, HOME, dist, 0.1, loaded)[0]


def test_critical_battery_blocks_transport_but_allows_own_charger():
    assert admit(MOVE, 14) == "BATTERY_CRITICAL"
    assert admit(CHARGE, 14) is None


def test_charge_lock_blocks_transport_until_resume():
    assert admit(MOVE, 30, lock=True) == "BATTERY_CRITICAL"
    assert admit(CHARGE, 30, lock=True) is None


def test_system_source_or_purpose_does_not_authorize_other_target():
    other = {**CHARGE, "pose": [9.0, 9.0, 0.0]}
    assert admit(other, 14) == "CHARGE_TARGET_UNAUTHORIZED"
    assert admit(other, 90) == "CHARGE_TARGET_UNAUTHORIZED"
    del other["purpose"]
    assert admit(other, 14) == "BATTERY_CRITICAL"


def test_insufficient_energy_refuses_charge_trip():
    assert admit(CHARGE, 5, dist=100.0) == "ENERGY_INSUFFICIENT"


@pytest.mark.parametrize("pose", [None, [1.0, 2.0], ["a", 2, 0], [math.nan, 2.0, 0.0], [1.0, 2.0, math.pi]])
def test_malformed_or_wrong_pose_is_not_home(pose):
    assert not is_home_charge({**CHARGE, "pose": pose}, HOME)


def test_energy_check_rejects_nan():
    assert not energy_ok(math.nan, 1.0, 0.1) and not energy_ok(50.0, math.nan, 0.1)


def test_loaded_robot_finishes_or_stops_safely():
    assert loaded_decision(50, 20, 0.1, False) == "ok"
    assert loaded_decision(14, 20, 0.1, False) == "finish"
    assert loaded_decision(5, 100, 0.1, False) == "hold"


def test_loaded_robot_stops_when_energy_is_short_above_critical():
    # %16 pil, 40 m: gereken 40 * 1.3 * 0.25 * 1.4 + 2 = %20.2
    assert loaded_decision(16, 40, 0.25, False) == "hold"
    assert loaded_decision(21, 40, 0.25, False) == "ok"


@pytest.mark.parametrize("battery, code", [(16, "ENERGY_INSUFFICIENT"), (26, "ENERGY_INSUFFICIENT"), (28, None)])
def test_transport_needs_energy_for_pick_drop_and_return(battery, code):
    # 10 m bos (%3.25) + 40 m yuklu (%18.2) + istasyona donus 10 m bos (%3.25) + yedek (%2) = %26.7
    task = {**MOVE, "pick_pose": [10.0, 0.0, 0.0], "drop_pose": [50.0, 0.0, 0.0]}
    home = (60.0, 0.0, 0.0)
    got = task_admission(task, battery, False, home, 60.0, 0.25, xy=(0.0, 0.0))
    assert got[0] == code


# ---------------------------------------------------------------- sarj dogrulamasi
def test_arrival_without_docking_is_failure():
    assert charge_outcome(False, False, False, 50)[0] == "DOCK_FAILED"


def test_docked_without_current_is_failure():
    assert charge_outcome(True, True, False, 50)[0] == "CHARGE_NOT_CONFIRMED"
    assert charge_outcome(True, False, False, 50)[0] == "CHARGE_NOT_CONFIRMED"


def test_success_needs_current_or_full_battery():
    assert charge_outcome(True, True, True, 50)[0] is None
    assert charge_outcome(True, True, False, 100)[0] is None


def test_simulated_contact_lost_when_robot_slips():
    m = ChargeMonitor()
    m.set_docked((1.0, 1.0))
    assert m.charging(0.0, (1.05, 1.0), 50)
    assert not m.contact(0.0, (1.2, 1.0)) and not m.charging(0.0, (1.2, 1.0), 50)


def test_hardware_needs_fresh_measurement():
    m = ChargeMonitor(source="hardware")
    m.set_docked((0.0, 0.0))
    assert not m.contact(10.0, (0.0, 0.0))                 # hic olcum yok
    m.on_feedback(10.0, parse_feedback(FB))
    assert m.charging(11.0, (0.0, 0.0), 50)
    assert not m.charging(12.5, (0.0, 0.0), 50)            # bayat
    assert not m.charging(9.0, (0.0, 0.0), 50)             # saat geri gitti
    assert m.view(11.0, (0.0, 0.0), 50)["source"] == "hardware"


@pytest.mark.parametrize("fb", [{}, {"current_a": None}, {"current_a": 0}, {"current_a": 0.2}, {"current_a": -20.0}])
def test_hardware_charging_flag_without_current_is_not_charging(fb):
    m = ChargeMonitor(source="hardware")
    m.set_docked((0.0, 0.0))
    m.on_feedback(1.0, parse_feedback(json.dumps({"contact": True, "charging": True, **fb})))
    assert m.contact(1.0, (0.0, 0.0)) and not m.charging(1.0, (0.0, 0.0), 50)


def test_not_docked_never_charges():
    m = ChargeMonitor(source="hardware")
    m.on_feedback(10.0, parse_feedback(FB))
    assert not m.charging(10.0, (0.0, 0.0), 50)


@pytest.mark.parametrize("text", ["", "x", "[]", "{}", '{"contact": 1, "charging": true}',
                                  '{"contact": true, "charging": true, "current_a": NaN}'])
def test_invalid_feedback_rejected(text):
    assert parse_feedback(text) is None


def test_unknown_source_rejected():
    with pytest.raises(ValueError):
        ChargeMonitor(source="tahmin")


def test_contact_lost_only_after_contact_was_made():
    m = ChargeMonitor(source="hardware")
    m.set_docked((0.0, 0.0))
    assert not m.lost(1.0, (0.0, 0.0))                     # temas hic kurulmadi: kopma degil
    m.on_feedback(2.0, parse_feedback(FB))
    assert not m.lost(2.0, (0.0, 0.0)) and m.charging(2.0, (0.0, 0.0), 50)   # olcum sonradan geldi
    assert m.lost(5.0, (0.0, 0.0))                         # olcum kesildi
    m.undock()
    assert not m.lost(6.0, (0.0, 0.0))
