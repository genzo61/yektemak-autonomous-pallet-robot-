"""Yeniden baslatma izni, sarj politikasi, robot olculeri ve olcuye bagli trafik (ROS'suz)."""

import pytest

from movera_fleet.fleet_core import FleetConfig, FleetCore
from movera_fleet.fleet_store import FleetStore
from movera_fleet.settings import Dims, FleetSettings

STATIONS = {
    "CH_1": {"x": 0.0, "y": 0.0, "yaw": 0.0, "type": "charge"},
    "CH_2": {"x": 0.0, "y": 20.0, "yaw": 0.0, "type": "charge"},
    "A": {"x": 10.0, "y": 0.0, "yaw": 0.0, "type": "inbound"},
    "B": {"x": 20.0, "y": 0.0, "yaw": 0.0, "type": "outbound"},
}
SMALL = {"robot_length": 0.8, "robot_width": 0.38, "load_length": 1.2, "load_width": 0.8}
CART = {"robot_length": 2.4, "robot_width": 1.4, "load_length": 2.8, "load_width": 2.0}


class Clock:
    t = 100.0

    def __call__(self):
        return self.t


def make(**kw):
    clock = Clock()
    core = FleetCore(STATIONS, {"r1": "CH_1", "r2": "CH_2"}, {"A": "p1"}, {}, FleetConfig(), clock, **kw)
    status(core, "r1")
    status(core, "r2", x=5.0, y=20.0)
    return core, clock


def status(core, name="r1", **kw):
    core.on_robot_status({"robot": name, "state": "idle", "x": 5.0, "y": 0.0, "battery": 100, **kw})


def kinds(core):
    return [a.kind for a in core.open_alarms()]


def gotos(core):
    return [t for t in core.tasks.values() if t.kind == "goto"]


def run(core, clock, seconds, **st):
    """Filoyu seconds kadar 1 Hz calistir; r1 ayni durumu bildirir."""
    for _ in range(seconds):
        clock.t += 1.0
        status(core, "r2", x=5.0, y=20.0)
        r = core.robots["r1"]
        status(core, **{**st, "state": "busy" if r.task_id else st.get("state", "idle")})
        core.tick()


# ---------------------------------------------------------------- yeniden baslatma izni
def pending_restart(**kw):
    """r1: acil durdurma basildi ve kaldirildi, ajan kilitli, izin bekleniyor."""
    core, clock = make(**kw)
    core.set_estop("r1", True)
    core.set_estop("r1", False)
    status(core, restart_required=True)
    core.estop_changes.clear()
    return core, clock


def reopened(path):
    return make(store=FleetStore(path))[0]


def test_permission_holds_lock_until_robot_confirms():
    core, _ = pending_restart()
    assert core.authorize_restart("r1") == (["r1"], None)
    assert core.robots["r1"].restart_required and not core.robot_available(core.robots["r1"])
    status(core, restart_required=True)  # izin henuz robota varmadi
    assert core.robots["r1"].restart_required
    status(core, restart_required=False)
    assert not core.robots["r1"].restart_required and core.estop_changes == []


@pytest.mark.parametrize("undelivered", [False, True])
def test_unconfirmed_permission_does_not_survive_fleet_restart(tmp_path, undelivered):
    db = str(tmp_path / "f.db")
    core, _ = pending_restart(store=FleetStore(db))
    core.authorize_restart("r1")
    if undelivered:
        core.restart_undelivered()
    again = reopened(db)
    assert again.robots["r1"].restart_required and again.restart_changes == []


def test_confirmed_permission_survives_fleet_restart(tmp_path):
    db = str(tmp_path / "f.db")
    core, _ = pending_restart(store=FleetStore(db))
    core.authorize_restart("r1")
    status(core, restart_required=False)
    assert not reopened(db).robots["r1"].restart_required


def test_lost_permission_expires_and_restarted_agent_is_locked():
    core, clock = pending_restart()
    core.authorize_restart("r1")
    clock.t += core.cfg.restart_confirm_timeout + 1.0
    status(core, restart_required=False)  # izin yolda kayboldu, ajan sonradan yeniden basladi
    assert core.robots["r1"].restart_required and core.estop_changes == [("r1", True)]


def test_bridge_reconnect_drops_permission_and_relocks_agent():
    core, _ = pending_restart()
    core.authorize_restart("r1")
    core.bridge_reset()
    assert core.restart_changes == []
    status(core, restart_required=False)
    assert core.estop_changes == [("r1", True)]
    core.bridge_reset()  # yeniden kilitleme komutu da yolda kaybolabilir
    status(core, restart_required=False)
    assert core.estop_changes == [("r1", True)]


def test_estop_release_alone_does_not_allow_dispatch():
    core, _ = make()
    core.set_estop("r1", True)
    core.set_estop("r1", False)
    assert core.robots["r1"].restart_required and not core.robot_available(core.robots["r1"])
    core.create_transport("A", "B", robot="r1")
    assert core.dispatch() == []
    assert core.authorize_restart("r1") == (["r1"], None)
    assert core.restart_changes == ["r1"]
    assert core.dispatch() == []
    status(core, restart_required=False)  # robot izni onayladi
    assert [r for r, _ in core.dispatch()] == ["r1"]


def test_restart_refused_while_estop_active_and_never_queued():
    core, _ = make()
    core.set_estop("r1", True)
    done, rej = core.authorize_restart("r1")
    assert done == [] and rej.code == "ESTOP_ACTIVE"
    assert core.authorize_restart("all") == ([], None)
    assert core.restart_changes == []
    core.set_estop("r1", False)
    assert core.robots["r1"].restart_required


def test_restart_rejects_unknown_and_offline_robot():
    core, _ = make()
    assert core.authorize_restart("yok")[1].code == "UNKNOWN_ROBOT"
    core.set_estop("r1", True)
    core.set_estop("r1", False)
    core.robots["r1"].state = "offline"
    assert core.authorize_restart("r1")[1].code == "ROBOT_OFFLINE"
    assert core.robots["r1"].restart_required


def test_new_estop_cancels_undelivered_permission():
    core, _ = make()
    core.set_estop("r1", True)
    core.set_estop("r1", False)
    core.authorize_restart("r1")
    core.set_estop("r1", True)
    assert core.restart_changes == []


def test_undelivered_permission_is_withdrawn():
    core, _ = make()
    core.set_estop("r1", True)
    core.set_estop("r1", False)
    core.authorize_restart("r1")
    core.restart_undelivered()
    assert core.robots["r1"].restart_required and core.restart_changes == []


def test_restarted_agent_is_locked_again():
    core, _ = make()
    core.set_estop("r1", True)
    core.set_estop("r1", False)
    core.estop_changes.clear()
    status(core, restart_required=False)  # ajan yeniden basladi, kilidi bilmiyor
    assert core.estop_changes == [("r1", True)]
    status(core, restart_required=False)
    assert core.estop_changes == [("r1", True)]  # tekrar tekrar gonderilmez
    status(core, estop=True, restart_required=True)
    assert core.estop_changes == [("r1", True), ("r1", False)]
    assert core.robots["r1"].restart_required


# ---------------------------------------------------------------- pil / sarj
def test_failed_charge_return_is_limited_and_alarms_once():
    core, clock = make()
    for _ in range(300):
        run(core, clock, 1, battery=12)
        t = core.robots["r1"].task_id
        if t:
            core.on_task_result({"id": t, "ok": False, "code": "DOCK_FAILED", "message": "hizalanamadi"})
            status(core, battery=12)
    assert len(gotos(core)) == 3
    assert {t.failure_code for t in gotos(core)} == {"DOCK_FAILED"}
    assert kinds(core).count("charge_failed") == 1


def test_charge_message_carries_purpose_and_own_home():
    core, clock = make()
    run(core, clock, 2, battery=12)
    msg = [m for r, m in core.outbox if r == "r1"][-1]
    assert msg["purpose"] == "charge" and msg["target"] == "CH_1" and msg["pose"] == [0.0, 0.0, 0.0]


def test_energy_insufficient_is_not_retried():
    core, clock = make()
    run(core, clock, 2, battery=3)
    core.on_task_result({"id": core.robots["r1"].task_id, "ok": False, "code": "ENERGY_INSUFFICIENT", "message": "x"})
    run(core, clock, 200, battery=3)
    assert len(gotos(core)) == 1 and kinds(core) == ["charge_failed"]


def test_resolving_alarm_allows_new_attempt():
    core, clock = make()
    run(core, clock, 2, battery=3)
    core.on_task_result({"id": core.robots["r1"].task_id, "ok": False, "code": "ENERGY_INSUFFICIENT", "message": "x"})
    core.resolve_alarm(core.open_alarms()[0].id, "robot tasindi", "op")
    run(core, clock, 2, battery=3)
    assert len(gotos(core)) == 2


def test_charging_clears_alarm_and_counter():
    core, clock = make()
    run(core, clock, 2, battery=12)
    core.on_task_result({"id": core.robots["r1"].task_id, "ok": False, "code": "DOCK_FAILED", "message": "x"})
    assert kinds(core) == ["charge_failed"]
    run(core, clock, 1, battery=13, state="charging")
    assert kinds(core) == [] and core.charge_attempts == {}


def test_loaded_robot_is_not_sent_to_charger():
    core, clock = make()
    run(core, clock, 20, battery=12, loaded=True)
    assert gotos(core) == [] and kinds(core).count("battery_loaded") == 1


def test_occupied_charger_alarms_instead_of_sending():
    core, clock = make()
    for _ in range(20):
        clock.t += 1.0
        status(core, "r2", x=0.2, y=0.0)
        status(core, battery=12)
        core.tick()
    assert gotos(core) == [] and kinds(core) == ["charger_blocked"]
    run(core, clock, 2, battery=12)  # istasyon bosaldi
    assert len(gotos(core)) == 1 and kinds(core) == []


def test_agent_charge_lock_blocks_transport():
    core, _ = make()
    status(core, battery=39, charge_lock=True)
    assert not core.robot_available(core.robots["r1"])


def test_lost_charge_contact_raises_alarm():
    core, _ = make()
    status(core, state="charging", charge={"docked": True, "contact": True, "charging": True, "fault": None})
    status(core, charge={"docked": False, "contact": False, "charging": False, "fault": "CONTACT_LOST"})
    assert kinds(core) == ["charge_failed"]


# ---------------------------------------------------------------- olculer
def settings(**kw):
    return FleetSettings.load(None, stations_file="x", robots=["r1", "r2"], homes=["CH_1", "CH_2"], **kw)


def test_mixed_fleet_dims_and_envelope():
    s = settings(robot_dims={"r1": SMALL, "r2": CART}, robot_profiles={"r1": "small", "r2": "movera_cart"})
    assert s.dims_of("r1").robot_length == 0.8 and s.dims_of("r2").load_length == 2.8
    dims, profile = s.fleet_view()
    assert dims.model_dump() == CART and profile == "mixed"


def test_explicit_fleet_dims_win_for_old_clients():
    s = settings(dims=SMALL, robot_dims={"r1": SMALL, "r2": CART})
    assert s.fleet_view()[0].model_dump() == SMALL


def test_no_robot_dims_keeps_old_behaviour():
    s = settings()
    assert s.fleet_view() == (Dims(), "small") and s.dims_of("r1") == Dims()


@pytest.mark.parametrize("bad", [0.0, -1.0, float("nan"), float("inf")])
def test_invalid_dims_rejected(bad):
    with pytest.raises(ValueError):
        Dims(robot_length=bad)


def test_snapshot_has_robot_dims():
    core, _ = make(dims={"r1": SMALL, "r2": CART}, profiles={"r1": "small", "r2": "movera_cart"})
    robots = {r["name"]: r for r in core.snapshot()["robots"]}
    assert robots["r2"]["dims"] == CART and robots["r1"]["profile"] == "small"


def test_traffic_hold_distance_covers_loaded_cart():
    core, _ = make(dims={"r1": SMALL, "r2": CART})
    a, b = core.robots["r1"], core.robots["r2"]
    empty = core.hold_distance(a, b)
    b.loaded = True
    # yuklu araba (2.8 x 2.0): dis yaricap 1.72 m; kucuk robot 0.44 m
    assert core.hold_distance(a, b) == pytest.approx(1.720 + 0.443 + 0.5, abs=0.01) and core.hold_distance(a, b) > empty


def test_traffic_hold_distance_unchanged_without_dims():
    core, _ = make()
    assert core.hold_distance(core.robots["r1"], core.robots["r2"]) == core.cfg.traffic_hold_dist
