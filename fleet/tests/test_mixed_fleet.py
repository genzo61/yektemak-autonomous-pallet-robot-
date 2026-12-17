"""Karma filo: palet robotu + MOVERA Cart (sehpa) ayni sahada, gorev yuk tipine gore atanir."""

import pytest

from movera_fleet.fleet_core import FleetConfig, FleetCore


class Clock:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t


STATIONS = {
    "CH_1": {"x": 2.0, "y": -3.0, "yaw": 0.0, "type": "charge"},
    "CH_CART": {"x": 3.5, "y": 0.0, "yaw": 0.0, "type": "charge", "load": "stand"},
    "P_IN": {"x": 13.0, "y": -2.0, "yaw": 0.0, "type": "inbound"},
    "P_OUT": {"x": 36.0, "y": -2.0, "yaw": 0.0, "type": "outbound"},
    "DEPO_A": {"x": 9.0, "y": -6.2, "yaw": 0.0, "type": "inbound", "load": "stand"},
    "AVLU_1": {"x": 30.0, "y": -6.0, "yaw": 0.0, "type": "outbound", "load": "stand"},
}
PALLETS = {"P_IN": "pallet_1", "DEPO_A": "stand_A"}


def make(load_types=None, capacities=None):
    sim, wall = Clock(100.0), Clock(1_800_000_000.0)
    core = FleetCore(
        STATIONS,
        {"robot1": "CH_1", "cart1": "CH_CART"},
        PALLETS,
        {},
        FleetConfig(),
        sim,
        wall_clock=wall,
        capacities=capacities,
        load_types={"cart1": ["stand"]} if load_types is None else load_types,
    )
    # cart1 her iki yuke de robot1'den yakin: atama yine de yuk tipine gore olmali
    core.on_robot_status({"robot": "robot1", "state": "idle", "x": 40.0, "y": 0.0, "battery": 100})
    core.on_robot_status({"robot": "cart1", "state": "idle", "x": 11.0, "y": -3.0, "battery": 100})
    return core


def test_defaults_are_pallet():
    core = make()
    assert core.robots["robot1"].load_types == ["pallet"]
    assert core.robots["cart1"].load_types == ["stand"]
    assert core.stations["P_IN"].load == "pallet" and core.stations["DEPO_A"].load == "stand"


def test_dispatch_by_load_type():
    core = make()
    pal, rej = core.create_order("P_IN", "P_OUT")
    assert rej is None
    stand, rej = core.create_order("DEPO_A", "AVLU_1")
    assert rej is None
    assert sorted(core.dispatch()) == sorted([("robot1", pal.id), ("cart1", stand.id)])
    msgs = dict((r, m) for r, m in core.outbox)
    assert msgs["robot1"]["load_type"] == "pallet" and msgs["cart1"]["load_type"] == "stand"


def test_busy_cart_does_not_hand_stand_to_pallet_robot():
    core = make()
    core.robots["cart1"].state = "busy"
    t, _ = core.create_order("DEPO_A", "AVLU_1")
    assert core.dispatch() == []
    core.robots["cart1"].state = "idle"
    assert core.dispatch() == [("cart1", t.id)]


def test_rejections():
    core = make()
    rej = core.create_order("P_IN", "AVLU_1")[1]
    assert rej.code == "LOAD_MISMATCH" and rej.status == 422
    rej = core.create_order("DEPO_A", "AVLU_1", robot="robot1")[1]
    assert rej.code == "LOAD_TYPE_UNSUPPORTED" and rej.field == "robot"
    only_pallets = make(load_types={})
    rej = only_pallets.create_order("DEPO_A", "AVLU_1")[1]
    assert rej.code == "LOAD_TYPE_UNSUPPORTED" and rej.details == {"load_type": "stand"}


def test_capacity_checked_within_load_type():
    core = make(capacities={"robot1": 2000.0, "cart1": 500.0})
    assert core.create_order("DEPO_A", "AVLU_1", pallet={"weight_kg": 800})[1].code == "OVERWEIGHT"
    assert core.create_order("P_IN", "P_OUT", pallet={"weight_kg": 800})[1] is None


def test_invalid_load_type():
    with pytest.raises(ValueError):
        FleetCore({"X": {"x": 0, "y": 0, "yaw": 0, "type": "inbound", "load": "box"}}, {}, {}, {})
    with pytest.raises(ValueError):
        FleetCore(STATIONS, {"robot1": "CH_1"}, {}, {}, load_types={"robot1": ["box"]})


def test_auto_production_keeps_load_type():
    st = dict(
        STATIONS,
        ST_P={"x": 20, "y": 0, "yaw": 0, "type": "storage"},
        ST_S={"x": 20, "y": 4, "yaw": 0, "type": "storage", "load": "stand"},
    )
    core = FleetCore(
        st,
        {"robot1": "CH_1", "cart1": "CH_CART"},
        {"DEPO_A": "stand_A"},
        {},
        FleetConfig(),
        Clock(0.0),
        load_types={"cart1": ["stand"]},
    )
    core.on_robot_status({"robot": "cart1", "state": "idle", "battery": 100})
    core.on_robot_status({"robot": "robot1", "state": "idle", "battery": 100})
    core._auto_production()
    t = core.tasks[core.order[-1]]
    assert (t.pick, t.drop) == ("DEPO_A", "ST_S")
