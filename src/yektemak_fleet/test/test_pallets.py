"""Palet takibi, hata kodlari, kurtarma alarmi, calisan gorev iptali (Faz 6 adim 2)."""

import os

import yaml

from yektemak_fleet.fleet_core import FleetConfig, FleetCore

HERE = os.path.dirname(os.path.abspath(__file__))
ST = yaml.safe_load(open(os.path.join(HERE, "..", "config", "stations.yaml")))


class Clock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t


def make():
    core = FleetCore(ST["stations"], {"robot1": "CH_1"}, ST["initial_pallets"],
                     {}, FleetConfig(), Clock())
    status(core)
    return core


def status(core, **kw):
    s = {"robot": "robot1", "state": "idle", "x": 0.5, "y": 1.5, "battery": 100, "loaded": False}
    s.update(kw)
    core.on_robot_status(s)


def running(core, pick="IN_1", drop="ST_3", **kw):
    status(core)                                     # robot bosta
    t, rej = core.create_order(pick, drop, **kw)
    assert rej is None
    assert core.dispatch() == [("robot1", t.id)]
    status(core, state="busy")
    assert t.state == "running"
    return t


def types(core):
    return [e["type"] for e in core.domain_events]


def test_pick_detected_from_status_then_delivered():
    core = make()
    t = running(core, external_ref="SO-1")
    status(core, state="busy", loaded=True, pallet="pallet_1")
    assert t.picked and core.pallets["pallet_1"].location == "robot:robot1"
    assert core.stations["IN_1"].pallet is None and core.stations["IN_1"].reserved_by == t.id
    status(core, state="busy", loaded=True, pallet="pallet_1")      # tekrar: ikinci olay yok
    core.on_task_result({"id": t.id, "ok": True, "pallet": "pallet_1"})
    assert t.state == "done" and t.failure_code is None
    assert core.pallets["pallet_1"].location == "station:ST_3"
    assert core.stations["ST_3"].pallet == "pallet_1"
    assert types(core) == ["order.accepted", "order.assigned", "pallet.moved", "order.picked",
                           "pallet.moved", "order.delivered"]
    moves = [e["data"] for e in core.domain_events if e["type"] == "pallet.moved"]
    assert [(m["from"], m["to"]) for m in moves] == [("station:IN_1", "robot:robot1"),
                                                     ("robot:robot1", "station:ST_3")]
    assert all(m["external_ref"] == "SO-1" and m["reason"] == "order" for m in moves)


def test_pick_missed_in_status_is_inferred_from_result():
    core = make()
    t = running(core)
    core.on_task_result({"id": t.id, "ok": True, "pallet": "pallet_1"})
    assert types(core).count("order.picked") == 1 and types(core)[-1] == "order.delivered"
    core.on_task_result({"id": t.id, "ok": True})       # tekrar gelen sonuc yok sayilir
    assert core.stats["done"] == 1 and types(core).count("order.delivered") == 1


def test_drop_failure_keeps_pallet_on_robot_and_raises_alarm():
    core = make()
    t = running(core)
    status(core, state="busy", loaded=True, pallet="pallet_1")
    core.on_task_result({"id": t.id, "ok": False, "picked": True, "pallet": "pallet_1",
                         "message": "birakma noktasina ulasilamadi"})
    assert t.state == "failed" and t.failure_code == "DROP_FAILED"
    assert core.pallets["pallet_1"].location == "robot:robot1"
    assert core.stations["ST_3"].reserved_by is None and core.stations["IN_1"].pallet is None
    (alarm,) = core.open_alarms()
    assert (alarm.kind, alarm.robot, alarm.pallet_id, alarm.task_id) == (
        "pallet_recovery", "robot1", "pallet_1", t.id)
    assert "alarm.raised" in types(core) and "order.failed" in types(core)
    # Palet tutan robot tasima almaz, ama goto alabilir
    status(core, state="idle", loaded=True, pallet="pallet_1")
    t2, _ = core.create_order("IN_2", "ST_4")
    assert core.dispatch() == []
    g, _ = core.create_goto("robot1", "CH_1")
    assert core.dispatch() == [("robot1", g.id)]
    assert t2.state == "queued"


def test_relocate_recovers_pallet_and_resolves_alarm():
    core = make()
    t = running(core)
    core.on_task_result({"id": t.id, "ok": False, "picked": True, "pallet": "pallet_1"})
    status(core, loaded=True, pallet="pallet_1")
    p, rej = core.relocate_pallet("pallet_1", "ST_4", by="op1")
    assert p is None and rej.code == "ROBOT_STILL_LOADED" and rej.status == 409
    status(core, loaded=False, pallet=None)          # operator paleti elle indirdi
    p, rej = core.relocate_pallet("pallet_1", "ST_4", by="op1", note="forklift ile")
    assert rej is None and p.location == "station:ST_4" and core.stations["ST_4"].pallet == "pallet_1"
    assert core.open_alarms() == [] and list(core.alarms.values())[0].by == "op1"
    last_move = [e for e in core.domain_events if e["type"] == "pallet.moved"][-1]["data"]
    assert (last_move["from"], last_move["to"], last_move["reason"]) == (
        "robot:robot1", "station:ST_4", "manual")
    assert types(core)[-1] == "alarm.resolved"
    # robot artik tasima alabilir
    t2, _ = core.create_order("IN_2", "ST_3")
    assert core.dispatch() == [("robot1", t2.id)]


def test_relocate_rejections():
    core = make()
    assert core.relocate_pallet("pallet_x", "ST_3")[1].code == "NOT_FOUND"
    assert core.relocate_pallet("pallet_1", "ST_9")[1].code == "UNKNOWN_STATION"
    assert core.relocate_pallet("pallet_1", "CH_1")[1].code == "NOT_PALLET_STATION"
    assert core.relocate_pallet("pallet_1", "ST_1")[1].code == "DROP_OCCUPIED"
    core.create_order("IN_2", "ST_3")
    assert core.relocate_pallet("pallet_1", "ST_3")[1].code == "STATION_RESERVED"
    assert core.relocate_pallet("pallet_2", "ST_4")[1].code == "STATION_RESERVED"   # gorevdeki palet
    # bos istasyona serbest palet: tamam (envanter duzeltmesi)
    assert core.relocate_pallet("pallet_1", "ST_4")[1] is None
    assert core.stations["IN_1"].pallet is None


def test_pick_failure_leaves_pallet_at_station():
    core = make()
    t = running(core)
    core.on_task_result({"id": t.id, "ok": False, "picked": False, "message": "palet bulunamadi"})
    assert t.failure_code == "PICK_FAILED" and not t.picked
    assert core.pallets["pallet_1"].location == "station:IN_1"
    assert core.stations["IN_1"].pallet == "pallet_1" and core.stations["IN_1"].reserved_by is None
    assert core.open_alarms() == [] and "pallet.moved" not in types(core)


def test_agent_failure_code_passthrough_and_goto():
    core = make()
    t = running(core)
    core.on_task_result({"id": t.id, "ok": False, "code": "NAV_FAILED", "message": "yol yok"})
    assert t.failure_code == "NAV_FAILED"
    t2 = running(core, "IN_2", "ST_4")
    core.on_task_result({"id": t2.id, "ok": False, "code": "SACMA"})
    assert t2.failure_code == "PICK_FAILED"
    g, _ = core.create_goto("robot1", "CH_1")
    core.dispatch()
    core.on_task_result({"id": g.id, "ok": False})
    assert g.failure_code == "NAV_FAILED"


def test_cancel_queued_order():
    core = make()
    t, _ = core.create_order("IN_1", "ST_3", external_ref="SO-9")
    got, rej = core.cancel_order(t.id, by="erp")
    assert rej is None and got.state == "cancelled" and got.failure_code == "CANCELLED_BY_ERP"
    assert core.stations["IN_1"].reserved_by is None and core.stations["ST_3"].reserved_by is None
    assert types(core)[-1] == "order.cancelled" and core.stats["cancelled"] == 1
    assert core.agent_cmds == []


def test_cancel_running_before_pick():
    core = make()
    t = running(core)
    got, rej = core.cancel_order(t.id)
    assert rej is None and got.state == "cancelling"
    assert core.agent_cmds == [("robot1", {"cmd": "cancel", "id": t.id})]
    assert core.cancel_order(t.id)[1] is None and len(core.agent_cmds) == 1   # tekrar: yeni mesaj yok
    status(core, state="busy")
    assert t.state == "cancelling"                   # durum mesaji iptali ezmez
    core.on_task_result({"id": t.id, "ok": False, "cancelled": True, "picked": False})
    assert t.state == "cancelled" and t.failure_code == "CANCELLED_BY_OPERATOR"
    assert core.pallets["pallet_1"].location == "station:IN_1" and core.open_alarms() == []
    assert core.robots["robot1"].task_id is None


def test_cancel_running_while_loaded_keeps_pallet_and_alarms():
    core = make()
    t = running(core, external_ref="SO-3")
    status(core, state="busy", loaded=True, pallet="pallet_1")
    core.cancel_order(t.id, by="erp")
    core.on_task_result({"id": t.id, "ok": False, "cancelled": True, "picked": True})
    assert t.state == "cancelled" and t.failure_code == "CANCELLED_BY_ERP"
    assert core.pallets["pallet_1"].location == "robot:robot1"
    assert [a.kind for a in core.open_alarms()] == ["pallet_recovery"]


def test_late_cancel_completes_normally():
    core = make()
    t = running(core)
    core.cancel_order(t.id)
    core.on_task_result({"id": t.id, "ok": True, "pallet": "pallet_1"})
    assert t.state == "done" and t.failure_code is None
    assert core.pallets["pallet_1"].location == "station:ST_3"
    assert any("iptal gec kaldi" in e["text"] for e in core.events)


def test_cancel_errors_and_legacy_message():
    core = make()
    assert core.cancel_order("T99")[1].code == "NOT_FOUND"
    t = running(core)
    core.on_task_result({"id": t.id, "ok": True})
    rej = core.cancel_order(t.id)[1]
    assert rej.code == "ORDER_FINISHED" and rej.status == 409
    assert core.cancel(t.id)                          # eski arayuz metin doner


def test_resolve_alarm_twice():
    core = make()
    a = core.raise_alarm("pallet_unknown", "test", level="warn")
    assert core.resolve_alarm(a.id, "kontrol edildi", "op1")[1] is None
    assert core.resolve_alarm(a.id)[1].code == "ALARM_RESOLVED"
    assert core.resolve_alarm(999)[1].code == "NOT_FOUND"


def test_auto_ship_emits_pallet_moved():
    core = make()
    core.auto = True
    for n in ("IN_1", "IN_2", "IN_3"):
        core._move_pallet(core.stations[n].pallet, "unknown")   # mal kabul bosalsin
    core._move_pallet("pallet_4", "station:OUT_1")
    core.clock.t += core.cfg.auto_ship_time + 1
    core.robots["robot1"].last_seen = core.clock.t
    core.tick()
    ship = [e["data"] for e in core.domain_events
            if e["type"] == "pallet.moved" and e["data"]["reason"] == "auto_ship"]
    assert len(ship) == 1 and ship[0]["from"] == "station:OUT_1"
    assert ship[0]["to"].startswith("station:IN_")


def test_snapshot_has_phase6_fields_and_keeps_old_ones():
    core = make()
    t = running(core)
    core.on_task_result({"id": t.id, "ok": False, "picked": True, "pallet": "pallet_1"})
    core.set_estop("robot1", True)
    snap = core.snapshot()
    for old in ("t", "auto", "stats", "robots", "tasks", "stations", "locks", "holds", "lock_queue",
                "events"):
        assert old in snap
    assert snap["mode"] == "manual" and snap["dispatch_enabled"] is True
    assert snap["estop"] == {"robot1": True}
    assert [a["kind"] for a in snap["alarms"]] == ["pallet_recovery"]
    pal = {p["id"]: p["location"] for p in snap["pallets"]}
    assert pal["pallet_1"] == "robot:robot1" and pal["pallet_2"] == "station:IN_2"
    assert snap["tasks"][-1]["failure_code"] == "DROP_FAILED"
    import json
    json.dumps(snap)                      # /fleet/state JSON olarak yayinlanabilir
    for i in range(25):                   # cozulmus alarmlar sinirli
        a = core.raise_alarm("pallet_unknown", f"a{i}", level="warn")
        core.resolve_alarm(a.id)
    assert len(core.snapshot()["alarms"]) == 1 + 20
