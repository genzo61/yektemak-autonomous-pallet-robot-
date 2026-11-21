"""Siparis modeli, kodlu dogrulama, oncelik/teslim saati sirasi, mod ve kapasite (Faz 6 adim 1)."""

import os

import pytest
import yaml

from yektemak_fleet.fleet_core import FleetConfig, FleetCore

HERE = os.path.dirname(os.path.abspath(__file__))
ST = yaml.safe_load(open(os.path.join(HERE, "..", "config", "stations.yaml")))


class Clock:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t


def make(mode="manual", capacities=None, robots=("robot1", "robot2")):
    sim, wall = Clock(1000.0), Clock(1_800_000_000.0)
    homes = {"robot1": "CH_1", "robot2": "CH_2"}
    core = FleetCore(ST["stations"], {r: homes[r] for r in robots}, ST["initial_pallets"],
                     {"storage": [19, -2.5, 0]}, FleetConfig(), sim, wall_clock=wall,
                     capacities=capacities, mode=mode)
    pos = {"robot1": (0.5, 1.5), "robot2": (0.5, -1.5)}
    for name in robots:
        x, y = pos[name]
        core.on_robot_status({"robot": name, "state": "idle", "x": x, "y": y, "battery": 100})
    return core, sim, wall


def one_robot():
    return make(robots=("robot1",))


def test_order_fields_and_pallet_metadata():
    core, _, wall = make()
    t, rej = core.create_order("IN_1", "ST_3", source="erp", external_ref="SO-1", priority=7,
                               deadline=wall.t + 600,
                               pallet={"id": "pallet_1", "sku": "SKU-42", "lot": "L1", "weight_kg": 300},
                               metadata={"line": 10})
    assert rej is None
    assert (t.external_ref, t.priority, t.pallet_id, t.source) == ("SO-1", 7, "pallet_1", "erp")
    assert t.metadata == {"line": 10} and core.by_ref["SO-1"] == t.id
    p = core.pallets["pallet_1"]
    assert (p.sku, p.lot, p.weight_kg, p.location) == ("SKU-42", "L1", 300, "station:IN_1")


def test_initial_pallets_are_in_ledger():
    core, _, _ = make()
    assert core.pallets["pallet_4"].location == "station:ST_1"
    assert {p.location for p in core.pallets.values()} == {
        f"station:{s}" for s in ST["initial_pallets"]}


@pytest.mark.parametrize("args,code,status,field", [
    (("IN_9", "ST_3"), "UNKNOWN_STATION", 422, "pick"),
    (("IN_1", "ST_9"), "UNKNOWN_STATION", 422, "drop"),
    (("IN_1", "IN_1"), "SAME_STATION", 422, "drop"),
    (("IN_1", "CH_1"), "NOT_PALLET_STATION", 422, "drop"),
    (("ST_3", "ST_4"), "PICK_EMPTY", 409, "pick"),
    (("IN_1", "ST_1"), "DROP_OCCUPIED", 409, "drop"),
])
def test_coded_rejections(args, code, status, field):
    core, _, _ = make()
    t, rej = core.create_order(*args)
    assert t is None and rej.code == code and rej.status == status and rej.field == field
    assert rej.message      # operator icin metin


def test_reserved_unknown_robot_mismatch_duplicate_invalid():
    core, _, _ = make()
    core.create_order("IN_1", "ST_3", external_ref="SO-1")
    rej = core.create_order("IN_1", "ST_4")[1]
    assert rej.code == "STATION_RESERVED" and rej.details["task_id"] == "T1"
    assert core.create_order("IN_2", "ST_4", robot="robot9")[1].code == "UNKNOWN_ROBOT"
    rej = core.create_order("IN_2", "ST_4", pallet={"id": "pallet_9"})[1]
    assert rej.code == "PALLET_MISMATCH" and rej.details["actual"] == "pallet_2"
    rej = core.create_order("IN_2", "ST_4", external_ref="SO-1")[1]
    assert rej.code == "DUPLICATE_EXTERNAL_REF" and rej.details["existing_order_id"] == "T1"
    for bad in (10, -1, True, "5"):
        assert core.create_order("IN_2", "ST_4", priority=bad)[1].code == "INVALID_FIELD"
    assert core.create_order("IN_2", "ST_4", deadline="yarin")[1].code == "INVALID_FIELD"
    assert core.create_order("IN_2", "ST_4", pallet={"weight_kg": -5})[1].code == "INVALID_FIELD"


def test_legacy_text_api_unchanged():
    core, _, _ = make()
    t, err = core.create_transport("ST_3", "ST_4")
    assert t is None and err == "ST_3 istasyonunda palet yok"
    assert core.validate_transport("IN_1", "ST_1", None) == "ST_1 istasyonu dolu"
    t, err = core.create_transport("IN_1", "ST_3")
    assert err is None and t.priority == 5 and t.source == "operator"


def test_higher_priority_dispatched_first():
    core, _, _ = one_robot()
    low, _ = core.create_order("IN_1", "ST_3", priority=2)
    high, _ = core.create_order("IN_2", "ST_4", priority=8)
    assert core.dispatch() == [("robot1", high.id)]
    assert core.tasks[low.id].state == "queued"


def test_earlier_deadline_wins_at_equal_priority():
    core, _, wall = one_robot()
    late, _ = core.create_order("IN_1", "ST_3", deadline=wall.t + 3600)
    soon, _ = core.create_order("IN_2", "ST_4", deadline=wall.t + 600)
    core.create_order("IN_3", "PL_1")                   # teslim saatsiz en sona
    assert [t.id for t in core.queued_in_dispatch_order()] == [soon.id, late.id, "T3"]
    assert core.dispatch() == [("robot1", soon.id)]


def test_deadline_uses_wall_clock_not_sim_clock():
    core, sim, wall = one_robot()
    urgent, _ = core.create_order("IN_1", "ST_3", priority=9)
    due, _ = core.create_order("IN_2", "ST_4", priority=1, deadline=wall.t + 600)
    sim.t += 10_000                     # sim zamani ilerledi, duvar saati ayni: gecmis degil
    assert core.queued_in_dispatch_order()[0].id == urgent.id
    assert not any("teslim saati gecti" in e["text"] for e in core.events)
    wall.t += 601                       # duvar saati gecti: oncelikten bagimsiz one alinir
    order = core.queued_in_dispatch_order()
    assert order[0].id == due.id
    core.queued_in_dispatch_order()
    assert sum("teslim saati gecti" in e["text"] for e in core.events) == 1   # tek uyari
    assert core.dispatch() == [("robot1", due.id)]


def test_capacity_heavy_pallet_goes_to_large_robot():
    core, _, _ = make(capacities={"robot1": 500.0, "robot2": 2000.0})
    # robot1 IN_1'e daha yakin degil; ikisini de IN_3'e esit uzakliga getirmek yerine
    # robot1'i palete yanastir: yine de agir palet robot2'ye gitmeli
    core.robots["robot1"].x, core.robots["robot1"].y = 11.0, -7.0
    t, rej = core.create_order("IN_3", "ST_3", pallet={"weight_kg": 1500})
    assert rej is None
    assert core.dispatch() == [("robot2", t.id)]
    light, _ = core.create_order("IN_1", "ST_4", pallet={"weight_kg": 200})
    assert core.dispatch() == [("robot1", light.id)]


def test_overweight_rejections():
    core, _, _ = make(capacities={"robot1": 500.0, "robot2": 2000.0})
    rej = core.create_order("IN_1", "ST_3", pallet={"weight_kg": 3000})[1]
    assert rej.code == "OVERWEIGHT" and rej.status == 409 and rej.details["max_payload_kg"] == 2000.0
    assert core.create_order("IN_1", "ST_3", robot="robot1",
                             pallet={"weight_kg": 1500})[1].code == "OVERWEIGHT"
    # defterdeki agirlik da kontrol edilir
    core.pallets["pallet_2"].weight_kg = 2500
    assert core.create_order("IN_2", "ST_3")[1].code == "OVERWEIGHT"
    # kapasite verilmemis robot sinirsiz sayilir
    free, _, _ = make()
    assert free.create_order("IN_1", "ST_3", pallet={"weight_kg": 9999})[1] is None


def test_mode_auto_rejects_erp_orders():
    core, _, _ = make(mode="auto")
    assert core.auto is True
    rej = core.create_order("IN_1", "ST_3", source="erp", external_ref="SO-1")[1]
    assert rej.code == "MODE_CONFLICT" and rej.status == 409
    assert core.create_order("IN_1", "ST_3", source="operator")[1] is None
    assert core.set_auto(False)                       # auto modunda kapatilamaz


def test_mode_erp_blocks_auto_production():
    core, _, _ = make(mode="erp")
    assert core.set_auto(True) and core.auto is False
    core.auto = True                                  # biri dogrudan acsa bile calismaz
    core.tick()
    assert not [t for t in core.tasks.values() if t.source == "auto"]
    assert core.create_order("IN_1", "ST_3", source="erp")[1] is None


def test_mode_switching():
    core, _, _ = make()
    assert core.set_auto(True) is None and core.auto
    core.tick()
    assert [t for t in core.tasks.values() if t.source == "auto"]
    assert core.set_mode("erp") is None and core.auto is False
    assert core.set_mode("bogus")
    with pytest.raises(ValueError):
        make(mode="bogus")
