"""Filo zekasi: ML yapitaslari, sentetik gecmis uzerinde modeller, bakim, kalicilik ve API uclari."""

import http.client
import json
import math
import os

import numpy as np
import pytest
import yaml

from movera_fleet.api.server import make_server
from movera_fleet.auth import ApiKeys, Principal
from movera_fleet.fleet_core import FleetConfig, FleetCore
from movera_fleet.fleet_service import FleetService
from movera_fleet.intelligence import Intelligence
from movera_fleet.intelligence.maintenance import Maintenance
from movera_fleet.intelligence.ml import (
    HoltWinters,
    Ridge,
    erlang_c,
    kfold_eval,
    linear_trend,
    mmc_metrics,
    r2_score,
    robust_z,
    seasonal_naive,
)
from movera_fleet.intelligence.models import DemandForecaster, EtaModel, StationGeo, drain_rate, fleet_sizing
from movera_fleet.intelligence.telemetry import TelemetryRecorder
from movera_fleet.locations import LocationMap
from movera_fleet.runtime import FleetRuntime
from movera_fleet.settings import FleetSettings

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")
ST = yaml.safe_load(open(os.path.join(DATA, "stations.yaml")))
NOW = 1_800_000_000.0  # 2027-01-15 Cuma 08:00 UTC
ROBOTS = {"robot1": "CH_1", "robot2": "CH_2", "robot3": "CH_3"}
KEYS = {"erp": "k-erp-1234567890", "operator": "k-op-1234567890", "technician": "k-tech-1234567890"}
OPS = Principal("ops", "operator")


class Clock:
    def __init__(self, t=NOW):
        self.t = t

    def __call__(self):
        return self.t


def make_service(clock, robots=ROBOTS, store=None):
    core = FleetCore(
        ST["stations"], robots, ST["initial_pallets"], {}, FleetConfig(), clock, wall_clock=clock, store=store
    )
    return FleetService(core, LocationMap.load(os.path.join(DATA, "erp_locations.yaml"), core.stations))


@pytest.fixture(scope="module")
def demo():
    clock = Clock()
    intel = Intelligence(make_service(clock), demo_days=14, clock=clock)
    return intel


# ---------------------------------------------------------------------- ml yapitaslari
def test_ridge_recovers_linear_relation_and_cv_beats_baseline():
    rng = np.random.default_rng(0)
    x = rng.uniform(0, 10, size=(300, 3))
    y = 4.0 + 2.0 * x[:, 0] - 1.5 * x[:, 1] + rng.normal(0, 0.1, 300)
    m = Ridge(alpha=1e-6).fit(x, y)
    pred = m.predict(x)
    assert r2_score(y, pred) > 0.99
    assert m.predict(np.array([[1.0, 1.0, 5.0]]))[0] == pytest.approx(4.5, abs=0.1)
    cv = kfold_eval(x, y, alpha=1e-3)
    assert cv["mae"] < 0.2 < cv["baseline_mae"] and cv["r2"] > 0.99
    assert r2_score(np.ones(3), np.ones(3)) == 0.0


def test_linear_trend_and_robust_z():
    slope, intercept, r2 = linear_trend(np.arange(10.0), 3.0 - 0.5 * np.arange(10.0))
    assert (slope, intercept, r2) == pytest.approx((-0.5, 3.0, 1.0))
    assert linear_trend(np.ones(3), np.array([1.0, 2.0, 3.0]))[0] == 0.0
    assert robust_z(10.0, np.array([1.0, 1.0, 1.0]), floor=0.5) == pytest.approx(18.0)
    assert robust_z(1.0, np.array([]), floor=1.0) == 0.0


def test_holt_winters_learns_daily_season():
    t = np.arange(24 * 7)
    y = 5 + 4 * np.sin(2 * np.pi * t / 24)
    m = HoltWinters(season=24).fit(y)
    f = m.forecast(24)
    expected = 5 + 4 * np.sin(2 * np.pi * np.arange(len(t), len(t) + 24) / 24)
    assert np.max(np.abs(f - expected)) < 0.5
    assert np.allclose(seasonal_naive(y, 24, 24), expected, atol=1e-9)
    with pytest.raises(ValueError):
        HoltWinters(season=24).fit(y[:30])


def test_erlang_c_known_values():
    # lam=2, mu=1, c=3 -> Pw = 4/9 (ders kitabi degeri)
    assert erlang_c(2.0, 1.0, 3) == pytest.approx(4 / 9, rel=1e-9)
    assert erlang_c(5.0, 1.0, 3) == 1.0 and erlang_c(1.0, 0.0, 2) == 1.0
    m = mmc_metrics(2.0, 1.0, 3, target_wait=0.5)
    assert m["utilization"] == pytest.approx(2 / 3)
    assert m["mean_wait"] == pytest.approx((4 / 9) / 1.0)
    assert mmc_metrics(3.0, 1.0, 2, 1.0)["mean_wait"] is None


def test_fleet_sizing_picks_smallest_fleet_meeting_target():
    out = fleet_sizing(rate_per_h=60, service_s=120, availability=1.0, target_wait_s=60, max_robots=8, current=2)
    rows = {r["robots"]: r for r in out["table"]}
    assert rows[2]["utilization"] == pytest.approx(1.0) and not rows[2]["meets_target"]
    assert out["recommended_robots"] == min(r for r, v in rows.items() if v["meets_target"])
    assert rows[out["recommended_robots"]]["utilization"] <= 0.85


# ---------------------------------------------------------------------- telemetri
def test_telemetry_counts_hours_km_cycles_and_congestion():
    rec = TelemetryRecorder((0, 0, 10, 10), cell=1.0)
    rec.observe([{"name": "a", "state": "busy", "battery": 90, "x": 1, "y": 1}], 0.0)
    rec.observe(
        [
            {"name": "a", "state": "busy", "battery": 89, "x": 4, "y": 1},
            {"name": "b", "state": "busy", "battery": 80, "x": 5, "y": 1},
        ],
        60.0,
    )
    rec.observe(
        [
            {"name": "a", "state": "charging", "battery": 89, "x": 4.5, "y": 1},
            {"name": "b", "state": "busy", "battery": 80, "x": 5.5, "y": 1},
        ],
        120.0,
    )
    rec.observe([{"name": "a", "state": "busy", "battery": 89, "x": 9, "y": 9}], 130.0)  # sicrama: sayilmaz
    a = rec.robots["a"]
    assert a.hours == pytest.approx(130 / 3600) and a.busy_hours == pytest.approx(120 / 3600)
    assert a.km == pytest.approx(3.5 / 1000) and a.cycles == 1
    assert sum(rec.grid.occupancy) >= 3 and sum(rec.grid.congestion) == 1
    copy = TelemetryRecorder((0, 0, 10, 10))
    copy.load(json.loads(json.dumps(rec.to_json())))
    assert copy.robots["a"].cycles == 1 and copy.grid.occupancy == rec.grid.occupancy
    assert drain_rate([(0, 90, "busy"), (600, 88, "busy")], 0, 3600) is None  # 10 dk < 15 dk


# ---------------------------------------------------------------------- sentetik gecmis + modeller
def test_demo_eta_model_beats_baseline(demo):
    status, body, _ = demo.eta()
    m = body["model"]
    assert status == 200 and body["demo"] is True
    assert m["status"] == "ok" and m["samples"] > 1000
    assert m["mae_s"] < m["baseline_mae_s"] and m["improvement"] > 0.2
    assert m["importance"][0]["feature"] in EtaModel.FEATURES


def test_demo_forecast_selects_model_by_backtest(demo):
    status, f, _ = demo.forecast(12)
    assert status == 200 and f["status"] == "ok" and len(f["forecast"]) == 12
    assert f["method"] == min(f["backtest"], key=f["backtest"].get)
    assert set(f["backtest"]) == {"holt_winters", "profile_regression", "seasonal_naive"}
    assert all(p["low"] <= p["orders"] <= p["high"] for p in f["forecast"])
    assert f["total_next_24h"] > 0 and len(f["history"]) == 48


def test_demo_detects_degrading_robot(demo):
    _, a, _ = demo.anomalies()
    worst = a["robots"][0]
    assert worst["robot"] == "robot3" and worst["level"] == "anomaly"
    assert {f["feature"] for f in worst["findings"]} & {"exec_ratio", "drain_rate"}
    assert all(r["level"] == "normal" for r in a["robots"][1:])
    _, b, _ = demo.battery()
    by = {r["robot"]: r for r in b["robots"]}
    assert by["robot3"]["status"] == "replace" and by["robot3"]["trend_per_day"] < 0
    assert by["robot1"]["status"] == "good" and by["robot1"]["soh"] > by["robot3"]["soh"]


def test_demo_summary_heatmap_sizing_and_predictive_orders(demo):
    status, s, _ = demo.summary()
    assert status == 200 and s["kpis"]["anomalies"] == 1 and s["kpis"]["battery_attention"] >= 1
    assert s["recommendations"][0]["severity"] == "critical"
    assert [r["severity"] for r in s["recommendations"]] == sorted(
        (r["severity"] for r in s["recommendations"]), key=["critical", "warning", "info"].index
    )
    _, h, _ = demo.heatmap()
    assert h["max_occupancy"] > 0 and len(h["occupancy"]) == h["width"] * h["height"] and h["hotspots"]
    _, z, _ = demo.sizing(rate=200, target_wait_s=60, max_robots=20)
    assert z["rate_source"] == "forecast_peak" or z["rate_per_h"] == 200
    assert z["recommended_robots"] is not None and z["recommended_robots"] > 3
    assert demo.sizing(rate=-1)[0] == 422 and demo.sizing(target_wait_s=0)[0] == 422
    _, m, _ = demo.maintenance_view()
    predictive = [w for w in m["work_orders"] if w["source"] == "predictive"]
    assert {w["kind"] for w in predictive} == {"repair", "battery"} and all(w["robot"] == "robot3" for w in predictive)
    # tekrar degerlendirmede ikinci kez acilmaz
    demo.invalidate()
    _, m2, _ = demo.maintenance_view()
    assert len(m2["work_orders"]) == len(m["work_orders"])
    assert demo.retrain()[1]["samples"] > 1000


def test_work_order_lifecycle_resets_plan_counter():
    clock = Clock()
    intel = Intelligence(make_service(clock), clock=clock)
    c = intel.recorder.counters("robot1")
    c.hours = 260.0
    plans = {p["plan"]: p for p in intel.maintenance.plan_status("robot1", intel.counters_view("robot1"))}
    assert plans["inspection"]["status"] == "overdue"
    status, wo, _ = intel.create_work_order(OPS, {"robot": "robot1", "kind": "inspection", "title": " Muayene "})
    assert status == 201 and wo["title"] == "Muayene" and wo["created_by"] == "ops" and wo["status"] == "open"
    status, done, _ = intel.complete_work_order(OPS, wo["id"], {"resolution": "tamam"})
    assert status == 200 and done["status"] == "done" and done["completed_by"] == "ops"
    plans = {p["plan"]: p for p in intel.maintenance.plan_status("robot1", intel.counters_view("robot1"))}
    assert plans["inspection"]["used"] == 0 and plans["inspection"]["status"] == "ok"
    assert intel.complete_work_order(OPS, "WO-99", None)[0] == 404
    assert intel.complete_work_order(OPS, wo["id"], {"resolution": 5})[0] == 422
    bad = [
        ([], 422),
        ({"robot": "yok", "title": "x"}, 404),
        ({"robot": "robot1", "kind": "x", "title": "x"}, 422),
        ({"robot": "robot1", "title": ""}, 422),
        ({"robot": "robot1", "title": "x", "priority": "acil"}, 422),
        ({"robot": "robot1", "title": "x", "note": "n" * 1001}, 422),
    ]
    for body, code in bad:
        assert intel.create_work_order(OPS, body)[0] == code, body


def test_insufficient_data_paths():
    clock = Clock()
    intel = Intelligence(make_service(clock), clock=clock)
    _, e, _ = intel.eta()
    assert e["model"]["status"] == "insufficient_data" and e["predictions"] == []
    _, f, _ = intel.forecast()
    assert f["method"] == "mean" and f["status"] == "insufficient_data"
    _, b, _ = intel.battery()
    assert all(r["status"] == "insufficient_data" for r in b["robots"])
    _, s, _ = intel.summary()
    assert s["demo"] is False and s["kpis"]["eta_mae_s"] is None
    assert intel.sizing()[1]["rate_per_h"] == 0.0


def test_eta_predicts_open_orders(demo):
    status, body, _ = demo.svc.create_operator_order(OPS, {"pick": "IN_1", "drop": "ST_4"})
    assert status == 201, body
    demo.invalidate()
    _, e, _ = demo.eta()
    assert e["predictions"], e
    p = e["predictions"][0]
    assert p["eta_low"] <= p["eta"] <= p["eta_high"] and p["remaining_s"] > 0


def test_state_persists_across_restart(tmp_path):
    clock = Clock()
    path = str(tmp_path / "fleet.db.insights.json")
    intel = Intelligence(make_service(clock), state_path=path, demo_days=3, clock=clock)
    intel.create_work_order(OPS, {"robot": "robot2", "kind": "drive", "title": "Teker"})
    intel.save()
    again = Intelligence(make_service(clock), state_path=path, demo_days=3, clock=clock)
    assert len(again.demo_tasks) == len(intel.demo_tasks) > 0
    assert again.recorder.robots["robot1"].hours == pytest.approx(intel.recorder.robots["robot1"].hours)
    assert any(w["title"] == "Teker" for w in again.maintenance.orders_list())
    (tmp_path / "bad.json").write_text("{not json")
    assert Intelligence(make_service(clock), state_path=str(tmp_path / "bad.json"), clock=clock).demo is False
    Intelligence(make_service(clock), state_path=str(tmp_path / "x" / "y.json"), clock=clock).save()
    assert os.path.exists(tmp_path / "x" / "y.json")


def test_maintenance_round_trip():
    m = Maintenance()
    wo = m.create("r", "battery", "Batarya", now=1.0, by=None)
    m.complete(wo.id, now=2.0, by=None, resolution=None, counters={"cycles": 12})
    m2 = Maintenance()
    m2.load(json.loads(json.dumps(m.to_json())))
    assert m2.orders_list(status="done", robot="r")[0]["id"] == wo.id
    assert m2.plan_status("r", {"cycles": 20})[2]["used"] == 8


def test_forecaster_ignores_leading_empty_hours():
    tasks = [{"kind": "transport", "created_at": NOW - 3600 * k} for k in range(1, 30)]
    f = DemandForecaster().run(tasks, NOW)
    assert f["method"] == "mean" and f["forecast"][0]["orders"] == pytest.approx(1.0, abs=0.05)
    assert DemandForecaster().run([], NOW)["history"] == []
    geo = {"A": StationGeo(0, 0, "inbound"), "B": StationGeo(3, 4, "outbound")}
    assert EtaModel(geo).features({"pick": "A", "drop": "B", "created_at": NOW})[0] == 5.0
    assert EtaModel(geo).predict({"pick": "A", "drop": "B"}) is None


# ---------------------------------------------------------------------- runtime + API
def test_runtime_records_and_saves(tmp_path):
    db = tmp_path / "fleet.db"
    settings = FleetSettings.load(
        None,
        stations_file=os.path.join(DATA, "stations.yaml"),
        db_path=str(db),
        robots=["robot1"],
        homes=["CH_1"],
        events_file=str(tmp_path / "yok.yaml"),
        users_file=str(tmp_path / "yok.yaml"),
        insights_demo_days=2,
    )
    rt = FleetRuntime(settings)
    assert rt.intel is not None and rt.intel.demo
    rt.tick()
    rt.stop()
    state = tmp_path / "fleet.db.insights.json"
    assert state.exists()
    rt2 = FleetRuntime(settings.model_copy(update={"fresh_db": True, "insights_demo_days": 0}))
    assert rt2.intel is not None and not rt2.intel.demo
    rt2.stop()
    rt3 = FleetRuntime(settings.model_copy(update={"insights": False}))
    assert rt3.intel is None
    rt3.stop()


@pytest.fixture(scope="module")
def api():
    clock = Clock()
    svc = make_service(clock)
    keys = ApiKeys()
    for role, k in KEYS.items():
        keys.add_key(k, f"{role}-client", role)
    server = make_server(svc, keys, "127.0.0.1", 0)
    server.start()
    port = server.server_address[1]

    def req(method, path, body=None, role="erp"):
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        h = {"Authorization": f"Bearer {KEYS[role]}"} if role else {}
        data = json.dumps(body).encode() if body is not None else None
        if data is not None:
            h["Content-Type"] = "application/json"
        c.request(method, "/api/v2" + path, body=data, headers=h)
        r = c.getresponse()
        text = r.read()
        c.close()
        return r.status, (json.loads(text) if text else None)

    yield req, None
    server.stop()


@pytest.mark.parametrize(
    "path",
    [
        "/insights/summary",
        "/insights/eta",
        "/insights/forecast?hours=6",
        "/insights/anomalies",
        "/insights/battery",
        "/insights/heatmap",
        "/insights/sizing?rate=30&target_wait_s=90&max_robots=6",
        "/maintenance",
    ],
)
def test_insights_endpoints(api, path):
    req, _ = api
    status, body = req("GET", path)
    assert status == 200, body
    assert body["demo"] is False
    assert req("GET", path, role=None)[0] == 401


def test_insights_write_endpoints_and_validation(api):
    req, _ = api
    assert req("GET", "/insights/forecast?hours=99")[0] == 422
    assert req("GET", "/insights/sizing?max_robots=0")[0] == 422
    assert req("POST", "/insights/retrain")[0] == 403
    status, r = req("POST", "/insights/retrain", role="operator")
    assert status == 200 and r["eta"]["status"] == "insufficient_data"
    body = {"robot": "robot1", "kind": "repair", "title": "Lidar kontrol", "priority": "high"}
    assert req("POST", "/maintenance/work-orders", body)[0] == 403
    assert req("POST", "/maintenance/work-orders", body, role="operator")[0] == 403  # bakim teknisyenin isi
    status, wo = req("POST", "/maintenance/work-orders", body, role="technician")
    assert status == 201 and wo["id"].startswith("WO-") and wo["created_by"] == "technician-client"
    assert req("POST", "/maintenance/work-orders", {**body, "robot": "x"}, role="technician")[0] == 404
    status, done = req("POST", f"/maintenance/work-orders/{wo['id']}/complete", role="technician")
    assert status == 200 and done["status"] == "done"
    assert req("POST", "/maintenance/work-orders/WO-404/complete", {}, role="technician")[0] == 404
    _, view = req("GET", "/maintenance")
    assert view["work_orders"][0]["id"] == wo["id"] and math.isclose(view["robots"][0]["counters"]["hours"], 0.0)
