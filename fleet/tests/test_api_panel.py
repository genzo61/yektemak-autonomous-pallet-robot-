"""Panel icin eklenen API uclari: elle siparis, goto, simulasyon, zaman cizelgesi, analitik
(dashboard-v2 adim 2)."""

import pytest

from test_api_v2 import Api, code


@pytest.fixture
def api(tmp_path):
    a = Api(tmp_path / "fleet.db")
    yield a
    a.stop()


def finish(api, oid, ok=True, **res):
    with api.svc.lock:
        api.core.dispatch()
        t = api.core.tasks[oid]
        api.core.on_robot_status({"robot": t.robot, "state": "busy", "loaded": ok or res.get("picked", False)})
        api.clock.t += 120
        api.core.on_task_result({"id": oid, "ok": ok, **res})


def test_operator_order_without_external_ref(api):
    s, b, h = api.req("POST", "/api/v2/operator/orders", {"pick": "IN_1", "drop_location": "FAC-ST-03",
                                                          "priority": 8}, role="operator")
    assert s == 201 and b["source"] == "operator" and b["external_ref"] is None and b["priority"] == 8
    assert b["metadata"]["created_by"] == "operator-client" and h["Location"].endswith(b["id"])
    assert api.req("POST", "/api/v2/operator/orders", {"pick": "IN_2", "drop": "ST_4"}, role="viewer")[0] == 403
    r = api.req("POST", "/api/v2/operator/orders", {"pick": "ST_3", "drop": "ST_4"}, role="operator")
    assert r[0] == 409 and code(r) == "PICK_EMPTY"
    # auto modunda ERP siparisi reddedilir ama operator siparisi acik
    api.req("POST", "/api/v2/admin/mode", {"mode": "auto"}, role="admin")
    assert api.req("POST", "/api/v2/operator/orders", {"pick": "IN_2", "drop": "ST_4"}, role="operator")[0] == 201


def test_auto_switch_is_operator_level(api):
    assert api.req("POST", "/api/v2/admin/auto", {"on": True})[0] == 403
    s, b, _ = api.req("POST", "/api/v2/admin/auto", {"on": True}, role="operator")
    assert s == 200 and b["auto"] is True


def test_goto(api):
    s, b, _ = api.req("POST", "/api/v2/robots/robot1/goto", {}, role="operator")
    assert s == 201 and b["target"] == "CH_1"                       # bos hedef: kendi sarj yeri
    assert api.req("POST", "/api/v2/robots/robot2/goto", {"target": "ST_3"}, role="operator")[1]["target"] == "ST_3"
    assert api.req("POST", "/api/v2/robots/robot9/goto", {}, role="operator")[0] == 404
    assert api.req("POST", "/api/v2/robots/robot1/goto", {"target": "YOK"}, role="operator")[0] == 422
    assert api.req("POST", "/api/v2/robots/robot1/goto", {}, role="erp")[0] == 403


def test_sim_controls(api):
    r = api.req("POST", "/api/v2/sim/base_station", {"down": True}, role="operator")
    assert r[0] == 409 and code(r) == "SIM_UNAVAILABLE"
    got = []
    api.svc.sim_hook = got.append
    assert api.req("POST", "/api/v2/sim/base_station", {"down": True}, role="operator")[0] == 200
    s, b, _ = api.req("POST", "/api/v2/sim/environment", {"weather": "fog", "actors": False,
                                                          "obstacle": "spawn", "x": 2.5, "y": 10},
                      role="operator")
    assert s == 200 and got == [{"cmd": "base_station", "down": True},
                                {"cmd": "environment", "weather": "fog", "obstacle": "spawn", "x": 2.5,
                                 "y": 10.0, "actors": False}]
    assert api.req("POST", "/api/v2/sim/environment", {"weather": "kar"}, role="operator")[0] == 422
    assert api.req("POST", "/api/v2/sim/environment", {}, role="operator")[0] == 422
    assert api.req("POST", "/api/v2/sim/base_station", {"down": "evet"}, role="operator")[0] == 422
    assert api.req("POST", "/api/v2/sim/base_station", {"down": True}, role="erp")[0] == 403
    assert api.req("POST", "/api/v2/sim/hava", {}, role="operator")[0] == 404


def test_order_timeline(api):
    _, o, _ = api.req("POST", "/api/v2/orders", {"external_ref": "SO-T", "pick": "IN_1", "drop": "ST_3"})
    api.req("POST", "/api/v2/orders", {"external_ref": "SO-U", "pick": "IN_2", "drop": "ST_4"})
    finish(api, o["id"])
    s, b, _ = api.req("GET", f"/api/v2/orders/{o['id']}/timeline")
    types = [e["type"] for e in b["items"]]
    assert s == 200 and types == ["order.accepted", "order.assigned", "pallet.moved", "order.picked",
                                  "pallet.moved", "order.delivered"]
    assert all(e["data"]["order_id"] == o["id"] for e in b["items"])
    assert b["items"][-1]["data"]["to"]["erp_location"] == "FAC-ST-03"
    assert api.req("GET", "/api/v2/orders/T999/timeline")[0] == 404


def test_analytics(api):
    ids = []
    for ref, (p, d) in (("A1", ("IN_1", "ST_3")), ("A2", ("IN_2", "ST_4")), ("A3", ("IN_3", "PL_1"))):
        ids.append(api.req("POST", "/api/v2/orders", {"external_ref": ref, "pick": p, "drop": d})[1]["id"])
    finish(api, ids[0])
    finish(api, ids[1])
    finish(api, ids[2], ok=False, picked=False, message="palet yok")
    s, b, _ = api.req("GET", "/api/v2/analytics?hours=6")
    assert s == 200 and b["hours"] == 6 and len(b["throughput"]) == 7
    assert b["done"] == 2 and b["failed"] == 1 and b["failure_codes"] == {"PICK_FAILED": 1}
    assert b["duration_s"]["mean"] and b["duration_s"]["mean"] >= 120
    assert sum(r["done"] for r in b["robots"]) == 2
    assert all(0 <= r["utilization"] <= 1 for r in b["robots"])
    api.clock.t += 7 * 3600                                    # pencere disina cikti
    assert api.req("GET", "/api/v2/analytics?hours=6")[1]["done"] == 0
    assert api.req("GET", "/api/v2/analytics?hours=abc")[0] == 422
