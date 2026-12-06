"""Sentetik filo gecmisi (demo ve testler icin).

Dakikalik ayrik bir simulasyon: vardiya profilli Poisson siparis gelisleri, FIFO atama, mesafeye bagli
yurutme suresi, batarya tuketimi / sarj cevrimleri, L bicimli koridor rotalari (isi haritasi).
Bilerek yerlestirilmis ornekler (modellerin bulmasi beklenir):
  * son robot: batarya kapasitesi gunden gune azalir (tuketim artar) ve son gun belirgin yavaslar
  * ogle arasi ve gece talep dususu, hafta sonu daha dusuk talep
Uretilen veri gercek gorev kayitlarina karismaz; ayri tutulur ve API'de `demo: true` olarak isaretlenir.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import numpy as np

from movera_fleet.intelligence.models import StationGeo
from movera_fleet.intelligence.telemetry import TelemetryRecorder

STEP = 60.0
SPEED = 0.8  # m/s
HANDLING = 40.0  # alma + birakma (s)
BUSY_DRAIN = 12.0  # %/saat
IDLE_DRAIN = 1.5
CHARGE_RATE = 45.0
LOW, OK = 30.0, 80.0
LOAD = 2.4  # robot basina talep carpani (tepe saatte ~%40 kullanim)

# Saatlik siparis hizi profili (siparis/saat, hafta ici)
PROFILE = [
    0.4,
    0.3,
    0.3,
    0.3,
    0.4,
    0.8,
    2.0,
    4.5,
    6.5,
    7.0,
    6.0,
    4.0,
    2.5,
    5.0,
    6.5,
    6.8,
    5.5,
    3.5,
    2.0,
    1.5,
    1.2,
    1.0,
    0.8,
    0.5,
]


@dataclass
class _Bot:
    name: str
    x: float
    y: float
    battery: float = 95.0
    state: str = "idle"
    end: float = 0.0
    task: dict[str, Any] | None = None
    route: list[tuple[float, float]] | None = None
    route_len: float = 0.0
    start: float = 0.0
    worked: float = 0.0
    done_dist: float = 0.0  # rotada kat edilen mesafe (isi haritasi izi)


def _route(a: tuple[float, float], b: tuple[float, float], corridor_y: float) -> list[tuple[float, float]]:
    """Ana koridor uzerinden L/U bicimli rota: once koridora, koridor boyunca, sonra hedefe."""
    return [a, (a[0], corridor_y), (b[0], corridor_y), b]


def _length(pts: list[tuple[float, float]]) -> float:
    return sum(math.hypot(x2 - x1, y2 - y1) for (x1, y1), (x2, y2) in zip(pts, pts[1:], strict=False))


def _at(pts: list[tuple[float, float]], dist: float) -> tuple[float, float]:
    for (x1, y1), (x2, y2) in zip(pts, pts[1:], strict=False):
        seg = math.hypot(x2 - x1, y2 - y1)
        if dist <= seg and seg > 0:
            f = dist / seg
            return x1 + f * (x2 - x1), y1 + f * (y2 - y1)
        dist -= seg
    return pts[-1]


def _sub(pts: list[tuple[float, float]], d0: float, d1: float) -> list[tuple[float, float]]:
    """Rotanin [d0, d1] araligi kirik cizgi olarak (aradaki koseler dahil)."""
    out = [_at(pts, d0)]
    acc = 0.0
    for (x1, y1), (x2, y2) in zip(pts, pts[1:], strict=False):
        acc += math.hypot(x2 - x1, y2 - y1)
        if d0 < acc < d1:
            out.append((x2, y2))
    out.append(_at(pts, d1))
    return out


def generate(
    robots: list[str],
    stations: dict[str, StationGeo],
    homes: dict[str, str],
    recorder: TelemetryRecorder,
    now: float,
    days: int = 14,
    seed: int = 42,
) -> list[dict[str, Any]]:
    rng = np.random.default_rng(seed)
    sources = [n for n, s in stations.items() if s.zone in ("inbound", "storage", "production")]
    targets = [n for n, s in stations.items() if s.zone in ("storage", "production", "outbound")]
    if not sources or not targets or not robots:
        return []
    corridor_y = float(np.median([s.y for s in stations.values()]))
    start = 3600.0 * math.floor((now - days * 86400) / 3600)
    bots = []
    for r in robots:
        h = stations.get(homes.get(r, ""), next(iter(stations.values())))
        bots.append(_Bot(r, h.x, h.y))
    degrade = bots[-1].name if len(bots) > 1 else None
    queue: list[dict[str, Any]] = []
    tasks: list[dict[str, Any]] = []
    n = 0
    t = start
    while t < now:
        day_i = (t - start) / 86400
        hour = int((t % 86400) // 3600)
        weekday = int((t // 86400 + 3) % 7)  # 1970-01-01 Persembe -> 0 = Pazartesi
        rate = PROFILE[hour] * (0.55 if weekday >= 5 else 1.0) * len(robots) * LOAD
        for _ in range(rng.poisson(rate * STEP / 3600)):
            n += 1
            pick = str(rng.choice(sources))
            drop = str(rng.choice([d for d in targets if d != pick] or targets))
            queue.append(
                {
                    "id": f"D{n}",
                    "kind": "transport",
                    "state": "queued",
                    "pick": pick,
                    "drop": drop,
                    "priority": int(rng.choice([3, 5, 5, 5, 7, 9])),
                    "source": "demo",
                    "created_at": t + float(rng.uniform(0, STEP)),
                    "robot": None,
                }
            )
        # Yuk dengeleme: en az calismis bosta robot once (gercek dispatcher'a benzer)
        for b in sorted(bots, key=lambda b: b.worked):
            slow = b.name == degrade and day_i > days - 1.0
            drain_mul = 1.0 + (0.45 * day_i / days if b.name == degrade else 0.02 * day_i / days)
            if b.state == "busy" and b.task is not None and b.route is not None:
                if t >= b.end:
                    task = b.task
                    failed = rng.random() < (0.06 if slow else 0.02)
                    task.update(state="failed" if failed else "done", finished_at=b.end)
                    if failed:
                        task["failure_code"] = str(rng.choice(["NAV_FAILED", "PICK_FAILED"]))
                    recorder.trace(_sub(b.route, b.done_dist, b.route_len))
                    b.x, b.y = b.route[-1]
                    b.state, b.task, b.route = "idle", None, None
                else:
                    frac = (t - b.start) / max(b.end - b.start, 1.0)
                    recorder.trace(_sub(b.route, b.done_dist, frac * b.route_len))
                    b.done_dist = frac * b.route_len
                    b.x, b.y = _at(b.route, b.done_dist)
                    b.battery -= BUSY_DRAIN * drain_mul * STEP / 3600
            if b.state == "returning" and b.route is not None:
                # Sarj istasyonuna surus (isinlanma yok: isi haritasinda sahte izler olusmasin)
                if t >= b.end:
                    recorder.trace(_sub(b.route, b.done_dist, b.route_len))
                    b.x, b.y = b.route[-1]
                    b.state, b.route = "charging", None
                else:
                    frac = (t - b.start) / max(b.end - b.start, 1.0)
                    recorder.trace(_sub(b.route, b.done_dist, frac * b.route_len))
                    b.done_dist = frac * b.route_len
                    b.x, b.y = _at(b.route, b.done_dist)
                    b.battery -= IDLE_DRAIN * 2 * STEP / 3600
            if b.state == "charging":
                b.battery = min(100.0, b.battery + CHARGE_RATE * STEP / 3600)
                if b.battery >= OK:
                    b.state = "idle"
            if b.state == "idle":
                b.battery -= IDLE_DRAIN * STEP / 3600
                if b.battery < LOW:
                    home = stations.get(homes.get(b.name, ""))
                    if home is None:
                        b.state = "charging"
                    else:
                        route = _route((b.x, b.y), (home.x, home.y), corridor_y)
                        length = _length(route)
                        b.state, b.route, b.route_len, b.done_dist = "returning", route, length, 0.0
                        b.start, b.end = t, t + length / SPEED
                elif queue:
                    task = queue.pop(0)
                    a, p, d = (b.x, b.y), stations[task["pick"]], stations[task["drop"]]
                    route = _route(a, (p.x, p.y), corridor_y) + _route((p.x, p.y), (d.x, d.y), corridor_y)[1:]
                    length = _length(route)
                    speed = SPEED * (0.62 if slow else 1.0) * float(rng.uniform(0.9, 1.1))
                    dur = length / speed + HANDLING * float(rng.uniform(0.8, 1.3))
                    task.update(state="running", robot=b.name, started_at=max(t, task["created_at"]))
                    b.state, b.task, b.route, b.route_len, b.done_dist = "busy", task, route, length, 0.0
                    b.start, b.end = task["started_at"], task["started_at"] + dur
                    b.worked += dur
                    tasks.append(task)
            b.battery = max(5.0, b.battery)
        recorder.observe(
            [
                {
                    "name": b.name,
                    "state": "idle" if b.state == "returning" else b.state,
                    "battery": b.battery,
                    "x": b.x,
                    "y": b.y,
                }
                for b in bots
            ],
            t,
            max_jump=SPEED * STEP * 2,
            trail=False,
        )
        t += STEP
    # Hala kuyrukta / yurutulen olanlar acik kalir
    tasks.extend(queue)
    return tasks
