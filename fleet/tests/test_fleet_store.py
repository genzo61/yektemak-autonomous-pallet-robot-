"""Kalicilik: sqlite store, yeniden baslatma, yarim gorev uzlastirma, kalici e-stop,
duraklatilmis dispatch (Faz 6 adim 3)."""

import os
import sqlite3

import pytest
import yaml

from movera_fleet.fleet_core import FleetConfig, FleetCore
from movera_fleet.fleet_store import SCHEMA_VERSION, FleetStore, StoreError

HERE = os.path.dirname(os.path.abspath(__file__))
ST = yaml.safe_load(open(os.path.join(HERE, "data", "stations.yaml")))


class Clock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t


def boot(path, clock=None, stations=None, **kw):
    """Filo yoneticisinin acilisi: ayni db dosyasiyla yeni core."""
    clock = clock or Clock()
    store = FleetStore(str(path))
    core = FleetCore(stations or ST["stations"], {"robot1": "CH_1", "robot2": "CH_2"},
                     ST["initial_pallets"], {}, FleetConfig(), clock, wall_clock=clock,
                     store=store, **kw)
    return core, clock


def status(core, robot="robot1", **kw):
    pos = {"robot1": (0.5, 1.5), "robot2": (0.5, -1.5)}[robot]
    s = {"robot": robot, "state": "idle", "x": pos[0], "y": pos[1], "battery": 100, "loaded": False}
    s.update(kw)
    core.on_robot_status(s)


@pytest.fixture
def db(tmp_path):
    return tmp_path / "fleet.db"


# ---------------------------------------------------------------------- sema
def test_migration_sets_version_and_is_idempotent(db):
    s = FleetStore(str(db))
    assert s.version == SCHEMA_VERSION and s.integrity_ok()
    s.close()
    s2 = FleetStore(str(db))          # ikinci acilis migration'i tekrar calistirmaz
    assert s2.version == SCHEMA_VERSION
    s2.close()
    con = sqlite3.connect(str(db))
    con.execute(f"PRAGMA user_version={SCHEMA_VERSION + 1}")
    con.close()
    with pytest.raises(StoreError):
        FleetStore(str(db))


def test_commit_is_atomic(db):
    s = FleetStore(str(db))
    good = {"id": "T1", "kind": "transport", "state": "queued"}
    with pytest.raises(KeyError):
        s.commit({"tasks": [good, {"id": "T2"}]})          # ikinci satir bozuk
    assert s.get_task("T1") is None                        # ilki de yazilmadi
    s.commit({"tasks": [good], "events": [{"type": "x", "occurred_at": 1.0}]})
    assert s.get_task("T1")["state"] == "queued" and s.last_event_seq() == 1


# ---------------------------------------------------------------------- geri yukleme
def test_first_boot_is_not_paused_and_seeds_pallets(db):
    core, _ = boot(db)
    assert core.dispatch_enabled and not core.restored
    assert core.store.get_meta("initialized") is not None
    rows = core.store.conn.execute("SELECT id, location FROM pallets ORDER BY id").fetchall()
    assert dict(rows)["pallet_1"] == "station:IN_1" and len(rows) == len(ST["initial_pallets"])


def test_restart_preserves_tasks_pallets_counter_stats(db):
    core, clock = boot(db)
    status(core)
    status(core, "robot2")
    t1, _ = core.create_order("IN_1", "ST_3", external_ref="SO-1", priority=7,
                              pallet={"sku": "SKU-1", "weight_kg": 300})
    t2, _ = core.create_order("IN_2", "ST_4", external_ref="SO-2")
    core.create_order("IN_3", "PL_1", external_ref="SO-3")
    core.dispatch()
    core.on_task_result({"id": t1.id, "ok": True, "pallet": "pallet_1"})
    core.on_task_result({"id": t2.id, "ok": False, "picked": False, "message": "x"})
    core.store.close()

    clock.t += 50
    core2, _ = boot(db, clock)
    assert core2.restored
    assert core2.tasks["T1"].state == "done" and core2.tasks["T1"].priority == 7
    assert core2.tasks["T2"].failure_code == "PICK_FAILED"
    assert core2.tasks["T3"].state == "queued"
    assert core2.stations["IN_3"].reserved_by == "T3" and core2.stations["PL_1"].reserved_by == "T3"
    assert core2.pallets["pallet_1"].location == "station:ST_3"
    assert core2.pallets["pallet_1"].sku == "SKU-1" and core2.stations["ST_3"].pallet == "pallet_1"
    assert core2.stations["IN_1"].pallet is None
    assert core2.stats["done"] == 1 and core2.stats["failed"] == 1
    t4, _ = core2.create_order("ST_3", "ST_4")
    assert t4.id == "T4"                                     # ID sayaci kaldigi yerden
    assert core2.create_order("IN_2", "ST_2", external_ref="SO-1")[1].code == "DUPLICATE_EXTERNAL_REF"
    assert any("geri yuklendi" in e["text"] for e in core2.events)


def test_events_and_log_are_persisted(db):
    core, _ = boot(db)
    core.create_order("IN_1", "ST_3", external_ref="SO-1")
    rows = core.store.events_after(0)
    assert [r["type"] for r in rows] == ["order.accepted"]
    assert core.domain_events == []                          # store'a aktarildi
    n = core.store.conn.execute("SELECT COUNT(*) FROM log WHERE text LIKE 'T1 olusturuldu%'").fetchone()[0]
    assert n == 1


def test_dispatch_paused_after_restore_until_operator(db):
    core, clock = boot(db)
    core.create_order("IN_1", "ST_3")
    core.store.close()
    core2, _ = boot(db, clock)
    status(core2)
    assert not core2.dispatch_enabled and core2.dispatch_paused_reason == "restore"
    assert core2.tick() == [] and core2.tasks["T1"].state == "queued"
    core2.set_dispatch(True, by="op1")
    assert core2.dispatch() == [("robot1", "T1")]


def test_resume_dispatch_on_restore_flag(db):
    boot(db)[0].store.close()
    core2, _ = boot(db, resume_dispatch_on_restore=True)
    assert core2.dispatch_enabled


def test_auto_production_waits_for_dispatch_approval(db):
    core, clock = boot(db, mode="auto")
    core.store.close()
    core2, _ = boot(db, clock, mode="auto")
    status(core2)
    status(core2, "robot2")
    core2.tick()
    assert core2.auto and not [t for t in core2.tasks.values() if t.source == "auto"]
    core2.set_dispatch(True)
    core2.tick()
    assert [t for t in core2.tasks.values() if t.source == "auto"]


def test_mode_persisted(db):
    core, clock = boot(db)
    core.set_mode("erp")
    core.store.close()
    core2, _ = boot(db, clock)           # parametre manual ama kayit erp
    assert core2.mode == "erp" and core2.auto is False


# ---------------------------------------------------------------------- e-stop
def test_estop_survives_restart_and_is_republished(db):
    core, clock = boot(db)
    assert core.set_estop("robot1", True, by="op1") is None
    assert core.estop_changes == [("robot1", True)]
    assert core.set_estop("robot9", True).code == "UNKNOWN_ROBOT"
    core.store.close()
    core2, _ = boot(db, clock)
    assert core2.robots["robot1"].estop is True and core2.robots["robot2"].estop is False
    assert ("robot1", True) in core2.estop_changes          # latched yeniden yayin
    status(core2, estop=False)                              # ajan yeniden basladi, e-stop bilmiyor
    assert core2.robots["robot1"].estop is True              # restart e-stop'u kaldirmaz
    core2.set_estop("all", False)
    core2.store.close()
    core3, _ = boot(db, clock)
    assert not any(r.estop for r in core3.robots.values())


# ---------------------------------------------------------------------- yarim gorevler
def running_then_restart(db, picked=False, timeout=60.0):
    core, clock = boot(db)
    status(core)
    t, _ = core.create_order("IN_1", "ST_3", external_ref="SO-1")
    core.dispatch()
    status(core, state="busy", loaded=picked, pallet="pallet_1" if picked else None)
    assert t.state == "running" and t.picked == picked
    core.store.close()
    clock.t += 30
    core2, _ = boot(db, clock, resume_timeout=timeout)
    assert core2.tasks[t.id].state == "running" and core2.robots["robot1"].task_id == t.id
    return core2, clock, t.id


def test_restored_task_continues_when_agent_reports_it(db):
    core2, clock, tid = running_then_restart(db)
    status(core2, state="busy", task_id=tid)
    assert tid not in core2._resume
    clock.t += 1000                       # zaman asimi artik etkisiz
    core2.tick()
    assert core2.tasks[tid].state == "running"
    core2.on_task_result({"id": tid, "ok": True, "pallet": "pallet_1"})
    assert core2.tasks[tid].state == "done" and core2.pallets["pallet_1"].location == "station:ST_3"


def test_restored_task_failed_when_agent_idle_not_loaded(db):
    core2, _, tid = running_then_restart(db)
    status(core2, state="idle", task_id=None)
    t = core2.tasks[tid]
    assert t.state == "failed" and t.failure_code == "FLEET_RESTART"
    assert core2.pallets["pallet_1"].location == "station:IN_1"      # alinmamisti
    assert core2.stations["IN_1"].reserved_by is None and core2.open_alarms() == []
    assert ("robot1", {"cmd": "cancel", "id": tid}) in core2.agent_cmds


def test_restored_picked_task_agent_loaded_raises_recovery(db):
    core2, _, tid = running_then_restart(db, picked=True)
    assert core2.pallets["pallet_1"].location == "robot:robot1"
    status(core2, state="idle", task_id=None, loaded=True, pallet="pallet_1")
    assert core2.tasks[tid].failure_code == "FLEET_RESTART"
    assert core2.pallets["pallet_1"].location == "robot:robot1"
    assert [a.kind for a in core2.open_alarms()] == ["pallet_recovery"]


def test_restored_picked_task_agent_not_loaded_marks_unknown(db):
    core2, _, tid = running_then_restart(db, picked=True)
    status(core2, state="idle", task_id=None, loaded=False)
    assert core2.pallets["pallet_1"].location == "unknown"
    assert [a.kind for a in core2.open_alarms()] == ["pallet_unknown"]


def sim_sync(core):
    """Gazebo da bastan acildi (runtime.sync_sim_pallets)."""
    from types import SimpleNamespace

    from movera_fleet.runtime import FleetRuntime
    FleetRuntime.sync_sim_pallets(SimpleNamespace(core=core), ST["initial_pallets"])


def test_sim_restart_puts_carried_pallet_back_to_initial_station(db):
    # Gorev sirasinda her sey oldu; yeni Gazebo'da palet dunya dosyasindaki yerinde (IN_1), robot bos
    core2, _, tid = running_then_restart(db, picked=True)
    sim_sync(core2)
    assert core2.pallets["pallet_1"].location == "station:IN_1"
    assert core2.stations["IN_1"].pallet == "pallet_1"
    status(core2, state="idle", task_id=None, loaded=False)
    assert core2.tasks[tid].state == "failed"
    assert core2.pallets["pallet_1"].location == "station:IN_1" and core2.open_alarms() == []


def test_sim_restart_parks_pallet_when_initial_station_taken(db):
    core2, _, tid = running_then_restart(db, picked=True)
    core2._move_pallet("pallet_2", "station:IN_1")      # ilk istasyonunu baska palet almis
    core2.sim_actions.clear()
    sim_sync(core2)
    assert core2.pallets["pallet_1"].location == "robot:robot1"
    parked = [a for a in core2.sim_actions if a["pallet"] == "pallet_1"]
    assert parked and parked[0]["x"] <= -100.0
    assert core2.stations["IN_1"].pallet == "pallet_2"


def test_restored_task_robot_lost_after_timeout(db):
    core2, clock, tid = running_then_restart(db, timeout=60.0)
    clock.t += 30
    core2.tick()
    assert core2.tasks[tid].state == "running"
    clock.t += 31
    core2.tick()
    assert core2.tasks[tid].state == "failed" and core2.tasks[tid].failure_code == "ROBOT_LOST"


def test_old_agent_without_task_id_waits_for_timeout(db):
    core2, clock, tid = running_then_restart(db, timeout=60.0)
    status(core2, state="busy")                              # task_id alani yok (eski ajan)
    assert core2.tasks[tid].state == "running"
    clock.t += 61
    core2.tick()
    assert core2.tasks[tid].failure_code == "FLEET_RESTART"  # robot goruldu


def test_last_result_applied_once(db):
    core2, _, tid = running_then_restart(db)
    lr = {"id": tid, "ok": True, "pallet": "pallet_1", "robot": "robot1"}
    status(core2, state="idle", task_id=None, last_result=lr)
    assert core2.tasks[tid].state == "done" and core2.pallets["pallet_1"].location == "station:ST_3"
    status(core2, state="idle", task_id=None, last_result=lr)
    assert core2.stats["done"] == 1


def test_pallet_on_removed_station_becomes_unknown(db):
    core, clock = boot(db)
    core.store.close()
    smaller = {k: v for k, v in ST["stations"].items() if k != "ST_2"}
    core2, _ = boot(db, clock, stations=smaller)
    assert core2.pallets["pallet_5"].location == "unknown"
    assert [a.kind for a in core2.open_alarms()] == ["pallet_unknown"]


def test_memory_pruning_keeps_store_lookup(db):
    core, _ = boot(db)
    core.MEMORY_TASKS_MAX = 4
    status(core)
    for i in range(6):
        src, dst = ("IN_1", "ST_3") if i % 2 == 0 else ("ST_3", "IN_1")
        t, rej = core.create_order(src, dst, external_ref=f"SO-{i}")
        assert rej is None
        core.dispatch()
        core.on_task_result({"id": t.id, "ok": True})
        status(core)
    assert len(core.tasks) <= 4
    assert core.find_ref("SO-0") == "T1"
    assert core.create_order("IN_1", "ST_4", external_ref="SO-0")[1].code == "DUPLICATE_EXTERNAL_REF"
