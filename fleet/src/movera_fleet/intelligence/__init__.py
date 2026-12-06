"""Filo zekasi: telemetri, makine ogrenmesi modelleri, ongoruler ve bakim yonetimi.

`Intelligence` filo servisini yalnizca OKUR (gorev kayitlari, robot durumu, istasyon geometrisi); cekirdek
davranisini degistirmez. Modeller ~60 sn onbellekte tutulur. Durum (telemetri sayaclari, bakim is emirleri,
demo gecmisi) veritabaninin yanindaki `<db>.insights.json` dosyasina yazilir; bellek modunda kalicilik yoktur.

API yanitlari FleetService ile ayni bicimdedir: (durum, govde, basliklar).
"""

from __future__ import annotations

import json
import logging
import math
import os
import threading
import time
from collections.abc import Callable
from dataclasses import asdict
from typing import Any

from movera_fleet.intelligence import synthetic
from movera_fleet.intelligence.maintenance import KINDS, PRIORITIES, Maintenance
from movera_fleet.intelligence.models import (
    DAY,
    ZONES,
    AnomalyDetector,
    BatteryHealth,
    DemandForecaster,
    EtaModel,
    StationGeo,
    fleet_sizing,
    iso,
)
from movera_fleet.intelligence.telemetry import TelemetryRecorder

log = logging.getLogger("movera_fleet.intelligence")

CACHE_TTL = 60.0
HISTORY_DAYS = 14
OPEN_STATES = ("queued", "assigned", "running", "cancelling")
MAX_TITLE = 120
MAX_NOTE = 1000
Result = tuple[int, Any, dict[str, str]]


def _error(status: int, code: str, message: str, field: str | None = None) -> Result:
    return status, {"error": {"code": code, "message": message, "field": field, "details": {}}}, {}


class Intelligence:
    def __init__(
        self,
        svc: Any,
        state_path: str | None = None,
        demo_days: int = 0,
        clock: Callable[[], float] = time.time,
    ):
        self.svc = svc
        self.clock = clock
        self.state_path = os.path.expanduser(state_path) if state_path else None
        core = svc.core
        with svc.lock:
            self.stations = {
                n: StationGeo(float(s.x), float(s.y), s.type if s.type in ZONES else None)
                for n, s in core.stations.items()
            }
            self.homes = {n: r.home for n, r in core.robots.items()}
        xs = [s.x for s in self.stations.values()] or [0.0]
        ys = [s.y for s in self.stations.values()] or [0.0]
        m = 3.0
        self.bounds = (math.floor(min(xs) - m), math.floor(min(ys) - m), math.ceil(max(xs) + m), math.ceil(max(ys) + m))
        self.recorder = TelemetryRecorder(self.bounds, cell=1.0)
        self.maintenance = Maintenance()
        self.demo_tasks: list[dict[str, Any]] = []
        self._lock = threading.Lock()  # model onbellegi
        self._cache: dict[str, Any] | None = None
        self._cache_t = -math.inf
        self.load()
        if demo_days > 0 and not self.demo_tasks:
            self.generate_demo(demo_days)

    # ------------------------------------------------------------------ veri
    @property
    def robots(self) -> list[str]:
        return list(self.homes)

    @property
    def demo(self) -> bool:
        return bool(self.demo_tasks)

    def generate_demo(self, days: int, seed: int = 42) -> None:
        now = self.clock()
        self.recorder = TelemetryRecorder(self.bounds, cell=1.0)
        self.demo_tasks = synthetic.generate(self.robots, self.stations, self.homes, self.recorder, now, days, seed)
        # Demo bakim gecmisi: robotlar farkli zamanlarda bakima girmis olsun (plan durumlari cesitlensin)
        self.maintenance = Maintenance()
        for i, r in enumerate(self.robots):
            cv = self.counters_view(r)
            back = (40.0 + 95.0 * i) % 260.0  # son muayeneden beri gecen saat
            if cv["hours"] > back:
                wo = self.maintenance.create(
                    r,
                    "inspection",
                    "Genel muayene",
                    now=now - back * 3600,
                    by="demo",
                    source="schedule",
                    plan="inspection",
                )
                self.maintenance.complete(
                    wo.id,
                    now=now - back * 3600 + 5400,
                    by="demo",
                    resolution="Sensör temizliği, fren testi, teker kontrolü yapıldı",
                    counters={"hours": cv["hours"] - back},
                )
        self.invalidate()
        log.info("Demo gecmisi uretildi: %d gun, %d gorev", days, len(self.demo_tasks))

    def observe(self, robots: list[dict[str, Any]], t: float | None = None) -> None:
        self.recorder.observe(robots, self.clock() if t is None else t)

    def history(self, now: float) -> list[dict[str, Any]]:
        since = now - HISTORY_DAYS * DAY
        svc = self.svc
        with svc.lock:
            if svc.store is not None:
                real = svc.store.tasks_updated_since(since)
            else:
                real = [asdict(t) for t in svc.core.tasks.values()]
        demo = [t for t in self.demo_tasks if (t.get("finished_at") or t.get("created_at") or 0) >= since]
        return demo + real

    def open_tasks(self) -> list[dict[str, Any]]:
        with self.svc.lock:
            return [asdict(t) for t in self.svc.core.tasks.values() if t.state in OPEN_STATES and t.kind == "transport"]

    def counters_view(self, robot: str) -> dict[str, float]:
        c = self.recorder.robots.get(robot)
        if c is None:
            return {"hours": 0.0, "km": 0.0, "cycles": 0.0}
        return {"hours": c.hours, "km": c.km, "cycles": float(c.cycles)}

    # ------------------------------------------------------------------ modeller
    def invalidate(self) -> None:
        with self._lock:
            self._cache = None

    def models(self) -> dict[str, Any]:
        now = self.clock()
        with self._lock:
            if self._cache is not None and now - self._cache_t < CACHE_TTL:
                return self._cache
            t0 = time.perf_counter()
            tasks = self.history(now)
            eta = EtaModel(self.stations).fit(tasks)
            ratios = eta.residual_ratios(tasks)
            with self.recorder.lock:
                counters = dict(self.recorder.robots)
            forecast = DemandForecaster().run(tasks, now)
            anomalies = AnomalyDetector().run(self.robots, tasks, ratios, counters, now)
            battery = BatteryHealth().run(self.robots, counters, now)
            self._cache = {
                "now": now,
                "tasks": tasks,
                "eta": eta,
                "forecast": forecast,
                "anomalies": anomalies,
                "battery": battery,
                "train_ms": round((time.perf_counter() - t0) * 1000, 1),
                "trained_at": iso(now),
            }
            self._cache_t = now
            cache = self._cache
        self.predictive_maintenance(cache)
        return cache

    def predictive_maintenance(self, cache: dict[str, Any]) -> None:
        """Model bulgularindan ve geciken periyodik planlardan otomatik is emri (robot+tur basina tek acik)."""
        now = cache["now"]
        for a in cache["anomalies"]:
            if a["level"] == "anomaly" and not self.maintenance.open_for(a["robot"], "repair"):
                top = a["findings"][0] if a["findings"] else None
                self.maintenance.create(
                    a["robot"],
                    "repair",
                    "Anomali incelemesi" + (f": {top['text']}" if top else ""),
                    now=now,
                    by="movera-ml",
                    priority="high",
                    source="predictive",
                    meta={"score": a["score"], "day": a["day"]},
                )
        for b in cache["battery"]:
            if b["status"] in ("replace", "watch") and not self.maintenance.open_for(b["robot"], "battery"):
                self.maintenance.create(
                    b["robot"],
                    "battery",
                    f"Batarya sağlığı %{b['soh']}"
                    + (f", %80 eşiğine ~{b['days_to_eol']:.0f} gün" if b["days_to_eol"] else ""),
                    now=now,
                    by="movera-ml",
                    priority="high" if b["status"] == "replace" else "normal",
                    source="predictive",
                    plan="battery",
                    meta={"soh": b["soh"], "trend_per_day": b["trend_per_day"]},
                )
        for r in self.robots:
            for p in self.maintenance.plan_status(r, self.counters_view(r)):
                if p["status"] == "overdue" and not self.maintenance.open_for(r, p["kind"]):
                    self.maintenance.create(
                        r,
                        p["kind"],
                        f"Periyodik bakım: {p['title']}",
                        now=now,
                        by="movera-ml",
                        source="schedule",
                        plan=p["plan"],
                        meta={"used": p["used"], "interval": p["interval"], "metric": p["metric"]},
                    )

    # ------------------------------------------------------------------ API
    def eta(self) -> Result:
        c = self.models()
        model: EtaModel = c["eta"]
        now = c["now"]
        preds = []
        queued = sorted(
            (t for t in self.open_tasks() if t["state"] in ("queued", "assigned")), key=lambda t: -t["priority"]
        )
        position = {t["id"]: i for i, t in enumerate(queued)}
        for t in self.open_tasks():
            exec_s = model.predict(t, now)
            if exec_s is None:
                continue
            if t["state"] in ("running", "cancelling") and t.get("started_at"):
                remaining = max(0.0, exec_s - (now - t["started_at"]))
                wait = 0.0
            else:
                remaining = exec_s
                # kuyruk sirasi * ortalama yurutme / robot sayisi (basit kapasite payi)
                wait = position.get(t["id"], 0) * model.mean_exec / max(1, len(self.robots))
            total = wait + remaining
            band = 1.2816 * model.residual_sd
            preds.append(
                {
                    "order": t["id"],
                    "state": t["state"],
                    "robot": t.get("robot"),
                    "pick": t.get("pick"),
                    "drop": t.get("drop"),
                    "priority": t.get("priority"),
                    "wait_s": round(wait, 1),
                    "remaining_s": round(remaining, 1),
                    "eta": iso(now + total),
                    "eta_low": iso(now + max(0.0, total - band)),
                    "eta_high": iso(now + total + band),
                }
            )
        return 200, {"model": model.metrics, "trained_at": c["trained_at"], "demo": self.demo, "predictions": preds}, {}

    def forecast(self, hours: int = 24) -> Result:
        c = self.models()
        f = dict(c["forecast"])
        f["forecast"] = f["forecast"][: max(1, min(int(hours), 24))]
        f["demo"] = self.demo
        f["trained_at"] = c["trained_at"]
        return 200, f, {}

    def anomalies(self) -> Result:
        c = self.models()
        return (
            200,
            {
                "day": c["anomalies"][0]["day"] if c["anomalies"] else None,
                "threshold": 3.0,
                "robots": c["anomalies"],
                "demo": self.demo,
            },
            {},
        )

    def battery(self) -> Result:
        c = self.models()
        return 200, {"eol_soh": 80.0, "robots": c["battery"], "demo": self.demo}, {}

    def heatmap(self) -> Result:
        g = self.recorder.grid
        with self.recorder.lock:
            occ, con = list(g.occupancy), list(g.congestion)
        hot = sorted(range(len(occ)), key=lambda i: -(con[i] * 5 + occ[i]))[:5]
        hotspots = []
        for i in hot:
            if occ[i] == 0 and con[i] == 0:
                continue
            x, y = g.center(i)
            near = min(self.stations.items(), key=lambda kv: math.hypot(kv[1].x - x, kv[1].y - y), default=None)
            hotspots.append(
                {
                    "x": round(x, 2),
                    "y": round(y, 2),
                    "occupancy": occ[i],
                    "congestion": con[i],
                    "near": near[0] if near else None,
                }
            )
        return (
            200,
            {
                "cell": g.cell,
                "x0": g.x0,
                "y0": g.y0,
                "width": g.w,
                "height": g.h,
                "occupancy": occ,
                "congestion": con,
                "max_occupancy": max(occ, default=0),
                "max_congestion": max(con, default=0),
                "samples": self.recorder.samples,
                "stations": [{"name": n, "x": s.x, "y": s.y, "zone": s.zone} for n, s in self.stations.items()],
                "hotspots": hotspots,
                "demo": self.demo,
            },
            {},
        )

    def availability(self) -> float:
        with self.recorder.lock:
            hours = sum(c.hours for c in self.recorder.robots.values())
            charging = sum(c.charging_hours for c in self.recorder.robots.values())
        if hours < 1.0:
            return 0.85
        return max(0.5, min(0.98, 1.0 - charging / hours))

    def sizing(self, rate: float | None = None, target_wait_s: float = 120.0, max_robots: int = 12) -> Result:
        if rate is not None and not (0 <= rate <= 10000):
            return _error(422, "INVALID_FIELD", "rate 0..10000 olmali", "rate")
        if not (0 < target_wait_s <= 86400):
            return _error(422, "INVALID_FIELD", "target_wait_s 0..86400 olmali", "target_wait_s")
        c = self.models()
        eta: EtaModel = c["eta"]
        f = c["forecast"]
        if rate is None:
            rate = (
                float(f["peak"]["orders"]) if f.get("peak") else max((p["orders"] for p in f["forecast"]), default=0.0)
            )
        service = eta.mean_exec or 180.0
        out = fleet_sizing(
            rate, service, self.availability(), target_wait_s, max(1, min(int(max_robots), 50)), len(self.robots)
        )
        out["rate_source"] = "forecast_peak" if f.get("peak") else "input"
        out["demo"] = self.demo
        return 200, out, {}

    def maintenance_view(self) -> Result:
        self.models()  # tahmine dayali is emirlerini guncelle
        robots = []
        for r in self.robots:
            cv = self.counters_view(r)
            robots.append(
                {
                    "robot": r,
                    "counters": {"hours": round(cv["hours"], 1), "km": round(cv["km"], 2), "cycles": int(cv["cycles"])},
                    "plans": self.maintenance.plan_status(r, cv),
                    "open_orders": len(self.maintenance.orders_list("open", r)),
                }
            )
        return (
            200,
            {
                "plans": self.maintenance.plans,
                "robots": robots,
                "work_orders": self.maintenance.orders_list(),
                "demo": self.demo,
            },
            {},
        )

    def create_work_order(self, principal: Any, body: Any) -> Result:
        if not isinstance(body, dict):
            return _error(422, "INVALID_FIELD", "govde nesne olmali")
        robot = body.get("robot")
        if robot not in self.homes:
            return _error(404, "UNKNOWN_ROBOT", f"robot yok: {robot}", "robot")
        kind = body.get("kind", "other")
        if kind not in KINDS:
            return _error(422, "INVALID_FIELD", f"kind: {' | '.join(KINDS)}", "kind")
        title = body.get("title")
        if not isinstance(title, str) or not title.strip() or len(title) > MAX_TITLE:
            return _error(422, "INVALID_FIELD", f"title 1..{MAX_TITLE} karakter olmali", "title")
        priority = body.get("priority", "normal")
        if priority not in PRIORITIES:
            return _error(422, "INVALID_FIELD", f"priority: {' | '.join(PRIORITIES)}", "priority")
        note = body.get("note", "") or ""
        if not isinstance(note, str) or len(note) > MAX_NOTE:
            return _error(422, "INVALID_FIELD", f"note en fazla {MAX_NOTE} karakter", "note")
        wo = self.maintenance.create(
            str(robot),
            kind,
            title.strip(),
            now=self.clock(),
            by=getattr(principal, "name", None),
            priority=priority,
            note=note,
        )
        self.save()
        return 201, asdict(wo), {}

    def complete_work_order(self, principal: Any, wo_id: str, body: Any) -> Result:
        body = body if isinstance(body, dict) else {}
        resolution = body.get("resolution")
        if resolution is not None and (not isinstance(resolution, str) or len(resolution) > MAX_NOTE):
            return _error(422, "INVALID_FIELD", f"resolution en fazla {MAX_NOTE} karakter", "resolution")
        existing = self.maintenance.orders.get(wo_id)
        if existing is None:
            return _error(404, "NOT_FOUND", f"is emri yok: {wo_id}")
        wo = self.maintenance.complete(
            wo_id,
            now=self.clock(),
            by=getattr(principal, "name", None),
            resolution=resolution,
            counters=self.counters_view(existing.robot),
        )
        self.save()
        return 200, asdict(wo) if wo else None, {}

    def retrain(self) -> Result:
        self.invalidate()
        c = self.models()
        return (
            200,
            {
                "trained_at": c["trained_at"],
                "train_ms": c["train_ms"],
                "samples": len(c["tasks"]),
                "eta": c["eta"].metrics,
                "forecast": {"method": c["forecast"].get("method"), "backtest": c["forecast"].get("backtest")},
            },
            {},
        )

    def summary(self) -> Result:
        c = self.models()
        eta: EtaModel = c["eta"]
        f = c["forecast"]
        _, size, _ = self.sizing()
        recs: list[dict[str, Any]] = []
        for a in c["anomalies"]:
            if a["level"] == "normal":
                continue
            top = a["findings"][0] if a["findings"] else None
            recs.append(
                {
                    "severity": "critical" if a["level"] == "anomaly" else "warning",
                    "kind": "anomaly",
                    "robot": a["robot"],
                    "title": f"{a['robot']}: davranış anomalisi (skor {a['score']})",
                    "text": (top["text"] + f" ({top['label']}: {top['value']} / normal {top['baseline']})")
                    if top
                    else "",
                }
            )
        for b in c["battery"]:
            if b["status"] in ("watch", "replace"):
                eol = f"; %80 eşiğine ~{b['days_to_eol']:.0f} gün" if b["days_to_eol"] else ""
                recs.append(
                    {
                        "severity": "critical" if b["status"] == "replace" else "warning",
                        "kind": "battery",
                        "robot": b["robot"],
                        "title": f"{b['robot']}: batarya sağlığı %{b['soh']}",
                        "text": f"Günlük eğilim {b['trend_per_day']} puan{eol}. Batarya kontrolü planlayın.",
                    }
                )
        rec_n, cur = size["recommended_robots"], size["current_robots"]
        if rec_n is not None and rec_n != cur:
            more = rec_n > cur
            recs.append(
                {
                    "severity": "warning" if more else "info",
                    "kind": "capacity",
                    "robot": None,
                    "title": f"Tepe talep için {rec_n} robot önerilir (şu an {cur})",
                    "text": (
                        f"Tahmini tepe {size['rate_per_h']} sipariş/saat, ortalama görev {size['service_s']:.0f} sn. "
                        + (
                            "Bekleme hedefi mevcut filoyla tutmuyor."
                            if more
                            else "Fazla kapasite: robotlar bakım/şarj için dönüşümlü ayrılabilir."
                        )
                    ),
                }
            )
        if f.get("peak"):
            recs.append(
                {
                    "severity": "info",
                    "kind": "demand",
                    "robot": None,
                    "title": f"Tepe saat {f['peak']['hour'][11:16]} UTC (~{f['peak']['orders']:.1f} sipariş)",
                    "text": (
                        "Şarjları tepe saatten önce tamamlayacak şekilde planlayın; "
                        "bakımları düşük talep saatlerine kaydırın."
                    ),
                }
            )
        due = 0
        for r in self.robots:
            due += sum(1 for p in self.maintenance.plan_status(r, self.counters_view(r)) if p["status"] != "ok")
        order = {"critical": 0, "warning": 1, "info": 2}
        recs.sort(key=lambda x: order[x["severity"]])
        kpis = {
            "orders_next_24h": f.get("total_next_24h"),
            "peak_hour": f["peak"]["hour"] if f.get("peak") else None,
            "forecast_method": f.get("method"),
            "eta_mae_s": eta.metrics.get("mae_s"),
            "eta_improvement": eta.metrics.get("improvement"),
            "eta_samples": eta.metrics.get("samples"),
            "anomalies": sum(1 for a in c["anomalies"] if a["level"] == "anomaly"),
            "warnings": sum(1 for a in c["anomalies"] if a["level"] == "warning"),
            "battery_attention": sum(1 for b in c["battery"] if b["status"] in ("watch", "replace")),
            "maintenance_due": due,
            "open_work_orders": len(self.maintenance.orders_list("open")),
            "recommended_robots": rec_n,
            "current_robots": cur,
            "availability": size["availability"],
        }
        return (
            200,
            {
                "generated_at": iso(c["now"]),
                "trained_at": c["trained_at"],
                "train_ms": c["train_ms"],
                "demo": self.demo,
                "kpis": kpis,
                "recommendations": recs,
            },
            {},
        )

    # ------------------------------------------------------------------ kalicilik
    def save(self) -> None:
        if not self.state_path:
            return
        data = {
            "version": 1,
            "saved_at": self.clock(),
            "telemetry": self.recorder.to_json(),
            "maintenance": self.maintenance.to_json(),
            "demo_tasks": self.demo_tasks,
        }
        tmp = self.state_path + ".tmp"
        try:
            os.makedirs(os.path.dirname(self.state_path) or ".", exist_ok=True)
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(data, fh, separators=(",", ":"))
            os.replace(tmp, self.state_path)
        except OSError as e:
            log.warning("Ongoru durumu yazilamadi (%s): %s", self.state_path, e)

    def load(self) -> None:
        if not self.state_path or not os.path.exists(self.state_path):
            return
        try:
            with open(self.state_path, encoding="utf-8") as fh:
                data = json.load(fh)
            self.recorder.load(data.get("telemetry") or {})
            self.maintenance.load(data.get("maintenance") or {})
            self.demo_tasks = list(data.get("demo_tasks") or [])
        except (OSError, ValueError, TypeError, KeyError) as e:
            log.warning("Ongoru durumu okunamadi, sifirdan baslaniyor (%s): %s", self.state_path, e)


__all__ = ["Intelligence"]
