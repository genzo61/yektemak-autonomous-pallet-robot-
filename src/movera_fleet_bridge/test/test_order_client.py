"""order_client: sahte API ile siparis akisi (ret dogrulamasi, atama, bitis, ozet)."""

import yaml

from movera_fleet_bridge.order_client import robots_ready, run, summarize


class FakeApi:
    """Iki robot; her GET /orders/{id} cagrisinda siparis bir adim ilerler."""

    def __init__(self):
        self.orders = {}
        self.calls = []

    def call(self, method, path, body=None, headers=None):
        self.calls.append((method, path, headers))
        if path == "/robots":
            return 200, {"items": [{"name": "robot1", "state": "idle"}, {"name": "cart1", "state": "charging"}]}
        if method == "POST":
            if body.get("robot") == "robot1" and body["pick"].startswith("DEPO"):
                return 422, {"error": {"code": "LOAD_TYPE_UNSUPPORTED", "message": "robot1 stand tasiyamaz"}}
            oid = f"T{len(self.orders) + 1}"
            robot = "cart1" if body["pick"].startswith("DEPO") else "robot1"
            self.orders[oid] = {"id": oid, "state": "queued", "robot": None, "_robot": robot,
                                "_steps": ["assigned", "running", "done"]}
            return 201, dict(self.orders[oid])
        o = self.orders[path.rsplit("/", 1)[1]]
        if o["_steps"]:
            o["state"] = o["_steps"].pop(0)
            o["robot"] = o["_robot"]
        return 200, {k: v for k, v in o.items() if not k.startswith("_")}


PLAN = {
    "expect_rejected": [{"external_ref": "R1", "pick": "DEPO_A", "drop": "AVLU_1", "robot": "robot1",
                         "code": "LOAD_TYPE_UNSUPPORTED"}],
    "orders": [{"external_ref": "O1", "pick": "P_IN", "drop": "P_OUT"},
               {"external_ref": "O2", "pick": "DEPO_A", "drop": "AVLU_1"}],
}


def test_robots_ready():
    assert robots_ready([{"name": "a", "state": "idle"}, {"name": "b", "state": "charging"}], ["a", "b"])
    assert not robots_ready([{"name": "a", "state": "offline"}], ["a"])
    assert not robots_ready([{"name": "a", "state": "idle"}], ["a", "b"])


def test_run_full_flow(tmp_path):
    api = FakeApi()
    out = tmp_path / "r.yaml"
    res = run(api, PLAN, ["robot1", "cart1"], str(out), timeout=30, poll=0.0, log=lambda m: None)
    assert res["ok"] and res["done"] == 2 and res["rejections_ok"] == 1
    assert res["robots"] == ["cart1", "robot1"]
    assert {o["ref"]: o["robot"] for o in res["order_list"]} == {"O1": "robot1", "O2": "cart1"}
    saved = yaml.safe_load(out.read_text())
    assert saved["done"] == 2
    # gercek siparisler Idempotency-Key ile gider (ag kopup tekrar denenirse cift siparis olmaz)
    posts = [h for m, p, h in api.calls if m == "POST" and h]
    assert [h["Idempotency-Key"] for h in posts] == ["O1", "O2"]


def test_summarize_failures():
    s = summarize([{"state": "done", "robot": "a"}, {"state": "failed", "robot": "b"}],
                  [{"expected": "X", "got": "ACCEPTED"}])
    assert not s["ok"] and s["done"] == 1 and s["rejections_ok"] == 0
