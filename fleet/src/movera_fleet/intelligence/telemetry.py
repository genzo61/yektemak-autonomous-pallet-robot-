"""Telemetri kaydedici: her filo durumu (fleet.state) ornegi buraya verilir.

Robot basina calisma saati, kilometre sayaci, sarj cevrimi, seyreltilmis batarya serisi ve konum isi
haritasi (doluluk + yakin gecis / sikisiklik) biriktirilir. Filo cekirdegini degistirmez; sadece okur.
"""

from __future__ import annotations

import math
import threading
from collections import deque
from dataclasses import dataclass, field
from typing import Any

SAMPLE_PERIOD = 60.0  # batarya serisi cozunurlugu (s)
SERIES_KEEP = 14 * 24 * 60  # robot basina en fazla 14 gunluk dakikalik ornek
MAX_JUMP = 5.0  # iki ornek arasi bundan buyuk sicrama (yeniden konumlanma) odometreye yazilmaz (m)
MAX_GAP = 120.0  # bundan uzun ara calisma suresine eklenmez (s)
CONGESTION_DIST = 2.5  # iki robot bu mesafeden yakinsa sikisiklik sayilir (m)


@dataclass
class RobotCounters:
    hours: float = 0.0  # cevrimici calisma suresi (saat)
    busy_hours: float = 0.0
    charging_hours: float = 0.0
    km: float = 0.0
    cycles: int = 0
    last_t: float | None = None
    last_x: float | None = None
    last_y: float | None = None
    last_state: str | None = None
    last_sample_t: float = 0.0
    # (t, batarya, durum) dakikalik seri
    series: deque[tuple[float, float, str]] = field(default_factory=lambda: deque(maxlen=SERIES_KEEP))

    def to_json(self) -> dict[str, Any]:
        return {
            "hours": self.hours,
            "busy_hours": self.busy_hours,
            "charging_hours": self.charging_hours,
            "km": self.km,
            "cycles": self.cycles,
            "series": [list(s) for s in self.series],
        }

    @classmethod
    def from_json(cls, d: dict[str, Any]) -> RobotCounters:
        c = cls(
            hours=float(d.get("hours", 0)),
            busy_hours=float(d.get("busy_hours", 0)),
            charging_hours=float(d.get("charging_hours", 0)),
            km=float(d.get("km", 0)),
            cycles=int(d.get("cycles", 0)),
        )
        for s in d.get("series", []):
            c.series.append((float(s[0]), float(s[1]), str(s[2])))
        if c.series:
            c.last_sample_t = c.series[-1][0]
        return c


class Grid:
    """Sabit hucreli 2B sayac (isi haritasi)."""

    def __init__(self, x0: float, y0: float, x1: float, y1: float, cell: float = 1.0):
        self.cell = cell
        self.x0, self.y0 = x0, y0
        self.w = max(1, math.ceil((x1 - x0) / cell))
        self.h = max(1, math.ceil((y1 - y0) / cell))
        self.occupancy = [0] * (self.w * self.h)
        self.congestion = [0] * (self.w * self.h)

    def index(self, x: float, y: float) -> int | None:
        i = int((x - self.x0) // self.cell)
        j = int((y - self.y0) // self.cell)
        if 0 <= i < self.w and 0 <= j < self.h:
            return j * self.w + i
        return None

    def center(self, idx: int) -> tuple[float, float]:
        j, i = divmod(idx, self.w)
        return self.x0 + (i + 0.5) * self.cell, self.y0 + (j + 0.5) * self.cell

    def to_json(self) -> dict[str, Any]:
        return {"occupancy": self.occupancy, "congestion": self.congestion}

    def load(self, d: dict[str, Any]) -> None:
        occ, con = d.get("occupancy") or [], d.get("congestion") or []
        if len(occ) == len(self.occupancy) and len(con) == len(self.congestion):
            self.occupancy, self.congestion = [int(v) for v in occ], [int(v) for v in con]


class TelemetryRecorder:
    def __init__(self, bounds: tuple[float, float, float, float], cell: float = 1.0):
        self.lock = threading.Lock()
        self.robots: dict[str, RobotCounters] = {}
        self.grid = Grid(*bounds, cell=cell)
        self.samples = 0

    def counters(self, name: str) -> RobotCounters:
        c = self.robots.get(name)
        if c is None:
            c = self.robots[name] = RobotCounters()
        return c

    def trace(self, pts: list[tuple[float, float]]) -> None:
        """Bir kirik cizgi boyunca gecilen hucreler (her hucre bir kez). Seyrek ornekli kaynaklar (simulasyon)
        rotayi bununla verir; dogrudan iki ornek arasi dogru cizgi koseleri keserdi."""
        cells: set[int | None] = set()
        for (x0, y0), (x1, y1) in zip(pts, pts[1:], strict=False):
            steps = max(1, int(math.hypot(x1 - x0, y1 - y0) / (self.grid.cell / 2)))
            cells |= {self.grid.index(x0 + (x1 - x0) * k / steps, y0 + (y1 - y0) * k / steps) for k in range(steps + 1)}
        with self.lock:
            for idx in cells:
                if idx is not None:
                    self.grid.occupancy[idx] += 1

    def observe(self, robots: list[dict[str, Any]], t: float, max_jump: float = MAX_JUMP, trail: bool = True) -> None:
        """Bir durum ornegi: robots = fleet.state['robots'] (name, state, battery, x, y)."""
        with self.lock:
            self.samples += 1
            moving: list[tuple[float, float]] = []
            segments: list[tuple[float, float, float, float]] = []
            for r in robots:
                name = str(r.get("name"))
                state = str(r.get("state") or "offline")
                x, y = float(r.get("x") or 0.0), float(r.get("y") or 0.0)
                c = self.counters(name)
                if c.last_t is not None:
                    dt = t - c.last_t
                    if 0 < dt <= MAX_GAP and c.last_state not in (None, "offline"):
                        c.hours += dt / 3600
                        if c.last_state == "busy":
                            c.busy_hours += dt / 3600
                        elif c.last_state == "charging":
                            c.charging_hours += dt / 3600
                    if c.last_x is not None and c.last_y is not None and state != "offline":
                        d = math.hypot(x - c.last_x, y - c.last_y)
                        if d <= max_jump:
                            c.km += d / 1000
                            if d > 0.05:
                                moving.append((x, y))
                                if trail:
                                    segments.append((c.last_x, c.last_y, x, y))
                if state == "charging" and c.last_state not in (None, "charging"):
                    c.cycles += 1
                if t - c.last_sample_t >= SAMPLE_PERIOD:
                    c.series.append((t, float(r.get("battery") or 0.0), state))
                    c.last_sample_t = t
                c.last_t, c.last_x, c.last_y, c.last_state = t, x, y, state
            for x0, y0, x1, y1 in segments:
                # Segment boyunca gecilen hucreler (her hucre segment basina bir kez)
                steps = max(1, int(math.hypot(x1 - x0, y1 - y0) / (self.grid.cell / 2)))
                cells = {
                    self.grid.index(x0 + (x1 - x0) * k / steps, y0 + (y1 - y0) * k / steps) for k in range(1, steps + 1)
                }
                for idx in cells:
                    if idx is not None:
                        self.grid.occupancy[idx] += 1
            for a in range(len(moving)):
                for b in range(a + 1, len(moving)):
                    (xa, ya), (xb, yb) = moving[a], moving[b]
                    if math.hypot(xa - xb, ya - yb) < CONGESTION_DIST:
                        idx = self.grid.index((xa + xb) / 2, (ya + yb) / 2)
                        if idx is not None:
                            self.grid.congestion[idx] += 1

    # ------------------------------------------------------------------ kalicilik
    def to_json(self) -> dict[str, Any]:
        with self.lock:
            return {
                "robots": {n: c.to_json() for n, c in self.robots.items()},
                "grid": self.grid.to_json(),
                "samples": self.samples,
            }

    def load(self, d: dict[str, Any]) -> None:
        with self.lock:
            for n, cd in (d.get("robots") or {}).items():
                self.robots[n] = RobotCounters.from_json(cd)
            self.grid.load(d.get("grid") or {})
            self.samples = int(d.get("samples", 0))
