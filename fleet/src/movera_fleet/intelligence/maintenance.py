"""Bakim yonetimi: periyodik bakim planlari (calisma saati / km / sarj cevrimi) ve is emirleri.

Is emirleri danismandir: robotu gorevden almaz (filo cekirdegi degismez). Tamamlanan is emri ilgili
planin sayacini sifirlar (son bakim anindaki sayac degeri saklanir).
"""

from __future__ import annotations

import threading
from dataclasses import asdict, dataclass, field
from typing import Any

KINDS = ("inspection", "battery", "drive", "repair", "other")
PRIORITIES = ("low", "normal", "high")
SOURCES = ("manual", "schedule", "predictive")

# Varsayilan periyotlar (uretici bakim kilavuzlarindaki tipik AMR araliklari)
DEFAULT_PLANS: tuple[dict[str, Any], ...] = (
    {"id": "inspection", "kind": "inspection", "title": "Genel muayene", "metric": "hours", "interval": 250.0},
    {"id": "drive", "kind": "drive", "title": "Tahrik / teker bakımı", "metric": "km", "interval": 150.0},
    {"id": "battery", "kind": "battery", "title": "Batarya kontrolü", "metric": "cycles", "interval": 300.0},
)
DUE_SOON = 0.85


@dataclass
class WorkOrder:
    id: str
    robot: str
    kind: str
    title: str
    priority: str = "normal"
    status: str = "open"  # open | done
    source: str = "manual"
    note: str = ""
    plan: str | None = None
    created_at: float = 0.0
    created_by: str | None = None
    completed_at: float | None = None
    completed_by: str | None = None
    resolution: str | None = None
    meta: dict[str, Any] = field(default_factory=dict)


class Maintenance:
    def __init__(self, plans: tuple[dict[str, Any], ...] = DEFAULT_PLANS):
        self.lock = threading.Lock()
        self.plans = [dict(p) for p in plans]
        self.orders: dict[str, WorkOrder] = {}
        self.seq = 0
        # robot -> plan id -> sayac degeri (son bakim)
        self.last_service: dict[str, dict[str, float]] = {}

    # ------------------------------------------------------------------ is emirleri
    def create(self, robot: str, kind: str, title: str, *, now: float, by: str | None, **kw: Any) -> WorkOrder:
        with self.lock:
            self.seq += 1
            wo = WorkOrder(
                id=f"WO-{self.seq}", robot=robot, kind=kind, title=title, created_at=now, created_by=by, **kw
            )
            self.orders[wo.id] = wo
            return wo

    def complete(
        self, wo_id: str, *, now: float, by: str | None, resolution: str | None, counters: dict[str, float]
    ) -> WorkOrder | None:
        with self.lock:
            wo = self.orders.get(wo_id)
            if wo is None:
                return None
            if wo.status != "done":
                wo.status, wo.completed_at, wo.completed_by, wo.resolution = "done", now, by, resolution
                plan_ids = [wo.plan] if wo.plan else [p["id"] for p in self.plans if p["kind"] == wo.kind]
                for pid in plan_ids:
                    plan = next((p for p in self.plans if p["id"] == pid), None)
                    if plan:
                        self.last_service.setdefault(wo.robot, {})[pid] = counters.get(plan["metric"], 0.0)
            return wo

    def orders_list(self, status: str | None = None, robot: str | None = None) -> list[dict[str, Any]]:
        with self.lock:
            items = [asdict(o) for o in self.orders.values()]
        if status:
            items = [o for o in items if o["status"] == status]
        if robot:
            items = [o for o in items if o["robot"] == robot]
        return sorted(items, key=lambda o: (o["status"] != "open", -o["created_at"]))

    def open_for(self, robot: str, kind: str) -> WorkOrder | None:
        with self.lock:
            return next(
                (o for o in self.orders.values() if o.robot == robot and o.kind == kind and o.status == "open"), None
            )

    # ------------------------------------------------------------------ planlar
    def plan_status(self, robot: str, counters: dict[str, float]) -> list[dict[str, Any]]:
        out = []
        last = self.last_service.get(robot, {})
        for p in self.plans:
            used = max(0.0, counters.get(p["metric"], 0.0) - last.get(p["id"], 0.0))
            ratio = used / p["interval"] if p["interval"] > 0 else 0.0
            out.append(
                {
                    "plan": p["id"],
                    "kind": p["kind"],
                    "title": p["title"],
                    "metric": p["metric"],
                    "interval": p["interval"],
                    "used": round(used, 2),
                    "remaining": round(p["interval"] - used, 2),
                    "ratio": round(ratio, 3),
                    "status": "overdue" if ratio >= 1.0 else "due_soon" if ratio >= DUE_SOON else "ok",
                }
            )
        return out

    # ------------------------------------------------------------------ kalicilik
    def to_json(self) -> dict[str, Any]:
        with self.lock:
            return {
                "seq": self.seq,
                "orders": [asdict(o) for o in self.orders.values()],
                "last_service": self.last_service,
            }

    def load(self, d: dict[str, Any]) -> None:
        with self.lock:
            self.seq = int(d.get("seq", 0))
            self.orders = {o["id"]: WorkOrder(**o) for o in d.get("orders", [])}
            self.last_service = {
                r: {k: float(v) for k, v in m.items()} for r, m in (d.get("last_service") or {}).items()
            }
