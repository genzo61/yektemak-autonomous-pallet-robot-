"""API v2: gercek HTTP sunucusu (port 0) uzerinden sozlesme testleri (Faz 6 adim 5)."""

import http.client
import json
import os
import re
import threading

import pytest
import yaml

from movera_fleet.api.export import build_schema
from movera_fleet.api.server import make_server
from movera_fleet.auth import ApiKeys
from movera_fleet.fleet_core import FleetConfig, FleetCore
from movera_fleet.fleet_service import FleetService
from movera_fleet.fleet_store import FleetStore
from movera_fleet.locations import LocationMap

HERE = os.path.dirname(os.path.abspath(__file__))
CFG = os.path.join(HERE, "data")
ST = yaml.safe_load(open(os.path.join(CFG, "stations.yaml")))
KEYS = {"erp": "k-erp-1234567890", "operator": "k-op-1234567890", "admin": "k-admin-1234567890",
        "technician": "k-tech-1234567890", "viewer": "k-view-1234567890"}
ORIGIN = "http://panel.local"


class Clock:
    def __init__(self, t=1_800_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


class Api:
    def __init__(self, db, clock=None):
        self.clock = clock or Clock()
        self.core = FleetCore(ST["stations"], {"robot1": "CH_1", "robot2": "CH_2"},
                              ST["initial_pallets"], {}, FleetConfig(), self.clock, wall_clock=self.clock,
                              store=FleetStore(str(db)), resume_dispatch_on_restore=True)
        for name, (x, y) in {"robot1": (0.5, 1.5), "robot2": (0.5, -1.5)}.items():
            self.core.on_robot_status({"robot": name, "state": "idle", "x": x, "y": y, "battery": 100})
        locs = LocationMap.load(os.path.join(CFG, "erp_locations.yaml"), self.core.stations)
        self.svc = FleetService(self.core, locs)
        keys = ApiKeys()
        for role, k in KEYS.items():
            keys.add_key(k, f"{role}-client", role)
        self.server = make_server(self.svc, keys, "127.0.0.1", 0, cors_origins=[ORIGIN])
        self.server.start()
        self.port = self.server.server_address[1]

    def req(self, method, path, body=None, role="erp", headers=None, raw=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        h = dict(headers or {})
        if role:
            h["Authorization"] = f"Bearer {KEYS[role]}"
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        if data is not None:
            h["Content-Type"] = "application/json"
        c.request(method, path, body=data, headers=h)
        r = c.getresponse()
        text = r.read()
        c.close()
        return r.status, (json.loads(text) if text else None), dict(r.getheaders())

    def stop(self):
        self.server.stop()
        self.core.store.close()


@pytest.fixture
def api(tmp_path):
    a = Api(tmp_path / "fleet.db")
    yield a
    a.stop()


def order(ref="SO-1", **kw):
    b = {"external_ref": ref, "pick": "IN_1", "drop": "ST_3"}
    b.update(kw)
    return b


def code(resp):
    return resp[1]["error"]["code"]


# ---------------------------------------------------------------------- kimlik / rol
def test_healthz_is_public(api):
    for path in ("/healthz", "/api/v2/healthz"):
        s, b, _ = api.req("GET", path, role=None)
        assert s == 200 and b["ok"] and b["db"] and "version" in b


def test_401_without_or_with_wrong_key(api):
    s, b, h = api.req("GET", "/api/v2/orders", role=None)
    assert s == 401 and b["error"]["code"] == "UNAUTHORIZED" and h["WWW-Authenticate"].startswith("Bearer")
    s, b, _ = api.req("GET", "/api/v2/orders", role=None, headers={"Authorization": "Bearer yanlis"})
    assert s == 401
    s, _, _ = api.req("GET", "/api/v2/orders", role=None, headers={"Authorization": f"Basic {KEYS['erp']}"})
    assert s == 401


@pytest.mark.parametrize("method,path,body,erp,operator,admin,technician,viewer", [
    ("POST", "/api/v2/estop", {"on": False}, 403, 200, 200, 403, 403),
    ("POST", "/api/v2/restart", {"robot": "all"}, 403, 200, 200, 403, 403),
    ("POST", "/api/v2/admin/dispatch", {"on": True}, 403, 200, 200, 403, 403),
    ("GET", "/api/v2/alarms", None, 403, 200, 200, 200, 200),
    ("POST", "/api/v2/admin/mode", {"mode": "manual"}, 403, 403, 200, 403, 403),
    ("GET", "/api/v2/admin/outbox", None, 403, 403, 200, 403, 403),
    ("GET", "/api/v2/robots", None, 200, 200, 200, 200, 200),
    ("POST", "/api/v2/maintenance/work-orders", {}, 403, 403, 404, 404, 403),
    ("POST", "/api/v2/orders", {}, 422, 422, 422, 403, 403),
    ("POST", "/api/v2/pallets/P1/relocate", {}, 422, 422, 422, 403, 403),
])
def test_role_matrix(api, method, path, body, erp, operator, admin, technician, viewer):
    want_by = {"erp": erp, "operator": operator, "admin": admin, "technician": technician, "viewer": viewer}
    for role, want in want_by.items():
        s, b, _ = api.req(method, path, body, role=role)
        assert s == want, (role, b)
        if s == 403:
            assert b["error"]["code"] == "FORBIDDEN"


def test_server_requires_keys(api):
    with pytest.raises(RuntimeError):
        make_server(api.svc, ApiKeys(), "127.0.0.1", 0)


# ---------------------------------------------------------------------- siparisler
def test_create_get_list_order(api):
    s, b, h = api.req("POST", "/api/v2/orders", order(priority=7, deadline="2027-01-15T09:00:00Z",
                                                       pallet={"sku": "SKU-1", "lot": "L1", "weight_kg": 250},
                                                       metadata={"line": 10}))
    assert s == 201 and h["Location"] == f"/api/v2/orders/{b['id']}"
    assert b["state"] == "queued" and b["source"] == "erp" and b["priority"] == 7
    assert b["pick"] == {"kind": "station", "station": "IN_1", "robot": None, "erp_location": "FAC-IN-01"}
    assert b["drop"]["erp_location"] == "FAC-ST-03"
    assert b["pallet"]["id"] == "pallet_1" and b["pallet"]["sku"] == "SKU-1"
    assert b["pallet"]["location"]["erp_location"] == "FAC-IN-01"
    assert b["deadline"] == "2027-01-15T09:00:00.000Z" and b["metadata"] == {"line": 10}
    assert b["created"].endswith("Z")
    s, g, _ = api.req("GET", f"/api/v2/orders/{b['id']}")
    assert s == 200 and g == b
    s, lst, _ = api.req("GET", "/api/v2/orders?external_ref=SO-1")
    assert s == 200 and [o["id"] for o in lst["items"]] == [b["id"]]
    assert api.req("GET", "/api/v2/orders/T999")[0] == 404


def test_order_with_erp_location_codes(api):
    s, b, _ = api.req("POST", "/api/v2/orders", {"external_ref": "SO-L", "pick_location": "FAC-IN-02",
                                                  "drop_location": "FAC-ST-04"})
    assert s == 201 and b["pick"]["station"] == "IN_2" and b["drop"]["station"] == "ST_4"
    r = api.req("POST", "/api/v2/orders", {"external_ref": "SO-X", "pick_location": "YOK-01", "drop": "ST_3"})
    assert r[0] == 422 and code(r) == "UNKNOWN_LOCATION" and r[1]["error"]["field"] == "pick_location"
    r = api.req("POST", "/api/v2/orders", {"external_ref": "SO-Y", "pick": "IN_3",
                                           "pick_location": "FAC-IN-01", "drop": "ST_3"})
    assert r[0] == 422 and code(r) == "INVALID_FIELD"


def test_idempotency_key_replay_and_reuse(api):
    h = {"Idempotency-Key": "idem-0001-abcdef"}
    s1, b1, _ = api.req("POST", "/api/v2/orders", order(), headers=h)
    s2, b2, h2 = api.req("POST", "/api/v2/orders", order(), headers=h)
    assert (s1, s2) == (201, 201) and b1 == b2 and h2["Idempotent-Replayed"] == "true"
    assert len([t for t in api.core.tasks.values() if t.external_ref == "SO-1"]) == 1
    r = api.req("POST", "/api/v2/orders", order(priority=9), headers=h)
    assert r[0] == 409 and code(r) == "IDEMPOTENCY_KEY_REUSED"
    assert api.req("POST", "/api/v2/orders", order(), headers={"Idempotency-Key": "kisa"})[0] == 422


def test_idempotency_key_is_per_client(api):
    h = {"Idempotency-Key": "shared-key-0001"}
    assert api.req("POST", "/api/v2/orders", order("SO-A"), headers=h)[0] == 201
    s, b, _ = api.req("POST", "/api/v2/orders", order("SO-B", pick="IN_2", drop="ST_4"),
                      role="operator", headers=h)
    assert s == 201 and b["external_ref"] == "SO-B"


def test_duplicate_external_ref_without_key(api):
    s1, b1, _ = api.req("POST", "/api/v2/orders", order())
    s2, b2, h2 = api.req("POST", "/api/v2/orders", order())
    assert (s1, s2) == (201, 200) and b2["id"] == b1["id"] and h2["Idempotent-Replayed"] == "true"
    r = api.req("POST", "/api/v2/orders", order(pick="IN_2", drop="ST_4"))
    assert r[0] == 409 and code(r) == "DUPLICATE_EXTERNAL_REF"
    assert r[1]["error"]["details"]["existing_order_id"] == b1["id"]


def test_concurrent_same_key_creates_one_task(api):
    h = {"Idempotency-Key": "race-key-000001"}
    results = []
    threads = [threading.Thread(target=lambda: results.append(api.req("POST", "/api/v2/orders", order(),
                                                                        headers=h)))
               for _ in range(10)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert {r[0] for r in results} == {201} and len({r[1]["id"] for r in results}) == 1
    assert len([t for t in api.core.tasks.values() if t.kind == "transport"]) == 1


@pytest.mark.parametrize("body,status,err", [
    ({"pick": "IN_1", "drop": "ST_3"}, 422, "INVALID_FIELD"),
    (order(pick="IN_9"), 422, "UNKNOWN_STATION"),
    (order(drop="IN_1"), 422, "SAME_STATION"),
    (order(priority=10), 422, "INVALID_FIELD"),
    (order(priority="7"), 422, "INVALID_FIELD"),
    (order(deadline="yarin"), 422, "INVALID_FIELD"),
    (order(metadata={"x": "y" * 3000}), 422, "INVALID_FIELD"),
    (order(pick="ST_3", drop="ST_4"), 409, "PICK_EMPTY"),
    (order(drop="ST_1"), 409, "DROP_OCCUPIED"),
    (order(pallet={"id": "pallet_9"}), 409, "PALLET_MISMATCH"),
    (order(robot="robot9"), 422, "UNKNOWN_ROBOT"),
])
def test_order_rejections_are_synchronous_and_coded(api, body, status, err):
    r = api.req("POST", "/api/v2/orders", body)
    assert r[0] == status and code(r) == err and r[1]["error"]["message"]
    assert not [t for t in api.core.tasks.values() if t.kind == "transport"]


def test_invalid_json_and_body_limit(api):
    r = api.req("POST", "/api/v2/orders", raw=b"{bozuk")
    assert r[0] == 422 and code(r) == "INVALID_JSON"
    r = api.req("POST", "/api/v2/orders", raw=b'{"x":"' + b"a" * 70000 + b'"}')
    assert r[0] == 413 and code(r) == "PAYLOAD_TOO_LARGE"


def test_mode_conflict(api):
    assert api.req("POST", "/api/v2/admin/mode", {"mode": "auto"}, role="admin")[0] == 200
    r = api.req("POST", "/api/v2/orders", order())
    assert r[0] == 409 and code(r) == "MODE_CONFLICT"
    assert api.req("POST", "/api/v2/admin/mode", {"mode": "bogus"}, role="admin")[0] == 422
    r = api.req("POST", "/api/v2/admin/mode", {"mode": "erp"}, role="admin")
    assert r[1]["mode"] == "erp" and r[1]["auto"] is False
    r = api.req("POST", "/api/v2/admin/auto", {"on": True}, role="admin")
    assert r[0] == 409 and code(r) == "MODE_CONFLICT"


def test_cancel_queued_running_finished(api):
    _, q, _ = api.req("POST", "/api/v2/orders", order("SO-Q"))
    s, b, _ = api.req("DELETE", f"/api/v2/orders/{q['id']}")
    assert s == 200 and b["state"] == "cancelled" and b["failure_code"] == "CANCELLED_BY_ERP"
    _, r, _ = api.req("POST", "/api/v2/orders", order("SO-R", pick="IN_2", drop="ST_4"))
    with api.svc.lock:
        api.core.dispatch()
        api.core.on_robot_status({"robot": api.core.tasks[r["id"]].robot, "state": "busy"})
    s, b, _ = api.req("DELETE", f"/api/v2/orders/{r['id']}", role="operator")
    assert s == 202 and b["state"] == "cancelling"
    assert api.core.tasks[r["id"]].failure_code == "CANCELLED_BY_OPERATOR"
    assert api.req("DELETE", f"/api/v2/orders/{q['id']}")[0] == 409
    assert api.req("DELETE", "/api/v2/orders/T999")[0] == 404


# ---------------------------------------------------------------------- envanter / operator
def test_stations_pallets_robots(api):
    s, b, _ = api.req("GET", "/api/v2/stations")
    st = {x["name"]: x for x in b["items"]}
    assert st["IN_1"]["erp_location"] == "FAC-IN-01" and st["CH_1"]["erp_location"] is None
    assert st["IN_1"]["pallet"] == "pallet_1"
    s, b, _ = api.req("GET", "/api/v2/pallets?location=FAC-ST-01")
    assert [p["id"] for p in b["items"]] == ["pallet_4"]
    s, b, _ = api.req("GET", "/api/v2/pallets?location=station:IN_2")
    assert [p["id"] for p in b["items"]] == ["pallet_2"]
    assert api.req("GET", "/api/v2/pallets/pallet_3")[1]["location"]["station"] == "IN_3"
    assert api.req("GET", "/api/v2/pallets/yok")[0] == 404
    s, b, _ = api.req("GET", "/api/v2/robots")
    assert {r["name"] for r in b["items"]} == {"robot1", "robot2"}


def test_restart_permission(api):
    def post(path, body):
        s, b, _ = api.req("POST", f"/api/v2/{path}", body, role="operator")
        return s, b

    post("estop", {"robot": "robot1", "on": True})
    s, b = post("restart", {"robot": "robot1"})
    assert s == 409 and b["error"]["code"] == "ESTOP_ACTIVE"
    post("estop", {"robot": "robot1", "on": False})
    robots = {r["name"]: r for r in api.req("GET", "/api/v2/robots")[1]["items"]}
    assert robots["robot1"]["restart_required"] is True and robots["robot2"]["restart_required"] is False
    s, b = post("restart", {"robot": "robot1"})
    assert s == 200 and b["authorized"] == ["robot1"]
    assert b["restart_required"]["robot1"] is True  # robot onaylayana kadar kilit durur
    assert post("restart", {"robot": "robot1"})[1]["authorized"] == []
    assert post("restart", {})[0] == 422 and post("restart", {"robot": "r9"})[0] == 422


def test_estop_relocate_alarms(api):
    s, b, _ = api.req("POST", "/api/v2/estop", {"robot": "robot1", "on": True}, role="operator")
    assert s == 200 and b["estop"] == {"robot1": True, "robot2": False}
    assert api.req("POST", "/api/v2/estop", {"robot": "robot1"}, role="operator")[0] == 422
    assert api.req("POST", "/api/v2/estop", {"robot": "r9", "on": True}, role="operator")[0] == 422
    with api.svc.lock:
        api.core._move_pallet("pallet_1", "robot:robot2")
        api.core.raise_alarm("pallet_recovery", "test", robot="robot2", pallet_id="pallet_1")
    s, b, _ = api.req("GET", "/api/v2/alarms", role="operator")
    assert [a["kind"] for a in b["items"]] == ["pallet_recovery"] and b["items"][0]["created"].endswith("Z")
    s, b, _ = api.req("POST", "/api/v2/pallets/pallet_1/relocate", {"location": "FAC-ST-03"},
                      role="operator")
    assert s == 200 and b["location"]["station"] == "ST_3"
    assert api.req("GET", "/api/v2/alarms", role="operator")[1]["items"] == []
    s, b, _ = api.req("GET", "/api/v2/alarms?state=resolved", role="operator")
    assert b["items"][0]["by"] == "operator-client"
    assert api.req("POST", "/api/v2/pallets/pallet_1/relocate", {"station": "ST_1"},
                   role="operator")[0] == 409
    assert api.req("POST", "/api/v2/alarms/1/resolve", {}, role="operator")[0] == 409


def test_events_feed_with_erp_codes(api):
    api.req("POST", "/api/v2/orders", order())
    s, b, _ = api.req("GET", "/api/v2/events?after_seq=0")
    assert s == 200 and b["last_seq"] >= 1
    e = b["items"][0]
    assert e["type"] == "order.accepted" and e["site"] == "FAC01"
    assert e["data"]["from"]["erp_location"] == "FAC-IN-01"
    assert api.req("GET", f"/api/v2/events?after_seq={b['last_seq']}")[1]["items"] == []


def test_dispatch_endpoint(api):
    s, b, _ = api.req("POST", "/api/v2/admin/dispatch", {"on": False}, role="operator")
    assert s == 200 and b["dispatch_enabled"] is False
    assert api.req("POST", "/api/v2/admin/dispatch", {}, role="operator")[0] == 422


# ---------------------------------------------------------------------- http ayrintilari
def test_cors_allowlist_and_preflight(api):
    _, _, h = api.req("GET", "/api/v2/robots", headers={"Origin": ORIGIN})
    assert h["Access-Control-Allow-Origin"] == ORIGIN
    _, _, h = api.req("GET", "/api/v2/robots", headers={"Origin": "http://kotu.example"})
    assert "Access-Control-Allow-Origin" not in h
    s, _, h = api.req("OPTIONS", "/api/v2/orders", role=None, headers={"Origin": ORIGIN})
    assert s == 204 and "Idempotency-Key" in h["Access-Control-Allow-Headers"]


def test_404_405(api):
    assert api.req("GET", "/api/v2/yok")[0] == 404
    assert api.req("GET", "/baska")[0] == 404
    s, b, h = api.req("DELETE", "/api/v2/robots")
    assert s == 405 and "GET" in h["Allow"]


def test_idempotency_survives_restart(tmp_path):
    db = tmp_path / "fleet.db"
    a = Api(db)
    h = {"Idempotency-Key": "restart-key-0001"}
    s1, b1, _ = a.req("POST", "/api/v2/orders", order(), headers=h)
    a.stop()
    b = Api(db, a.clock)
    try:
        s2, b2, h2 = b.req("POST", "/api/v2/orders", order(), headers=h)
        assert (s1, s2) == (201, 201) and b2["id"] == b1["id"] and h2["Idempotent-Replayed"] == "true"
        assert b.req("GET", f"/api/v2/orders/{b1['id']}")[1]["external_ref"] == "SO-1"
    finally:
        b.stop()


def test_openapi_has_no_dangling_references():
    """Web ve mobil istemciler sozlesmeden uretilir: karsiligi olmayan $ref uretimi durdurur."""
    spec = build_schema()
    refs = set(re.findall(r'"\$ref": "#/components/schemas/([^"]+)"', json.dumps(spec)))
    assert refs - set(spec["components"]["schemas"]) == set()
