"""Faz 5 icin ROS'tan bagimsiz, birim testlenebilir modeller."""

from dataclasses import dataclass, field
import math
import random

import numpy as np


WEATHER = {
    "clear": (0.0, 1.0, 30.0),
    "rain": (0.025, 0.93, 18.0),
    "fog": (0.06, 0.72, 9.0),
}


def scan_points(ranges, angle_min, angle_increment, range_min=0.05, range_max=30.0, step=1):
    """Kutupsal taramayi (N, 2) Kartezyen noktalara cevirir; gecersiz isinlari atar."""
    r = np.asarray(ranges, dtype=float)[::step]
    a = angle_min + np.arange(0, len(ranges), step)[:len(r)] * angle_increment
    ok = np.isfinite(r) & (r > range_min) & (r < range_max)
    return np.column_stack((r[ok] * np.cos(a[ok]), r[ok] * np.sin(a[ok])))


def _normals(points, k=5):
    """Her nokta icin k komsudan yerel cizgi normali ve duzlemsellik (0..1)."""
    from scipy.spatial import cKDTree
    _, idx = cKDTree(points).query(points, k=min(k, len(points)))
    nb = points[idx] - points[idx].mean(axis=1, keepdims=True)
    cov = np.einsum("nki,nkj->nij", nb, nb)
    w, v = np.linalg.eigh(cov)                      # artan ozdegerler
    normal = v[:, :, 0]
    flat = 1.0 - w[:, 0] / np.maximum(w[:, 1], 1e-12)
    return normal, flat


def icp_2d(source, target, init=(0.0, 0.0, 0.0), iterations=20, max_dist=0.6, tol=1e-5):
    """Nokta-dogru 2B ICP: T*source ~ target olacak (dx, dy, dyaw) donusumu.

    source = yeni tarama, target = onceki tarama verilince sonuc robotun iki
    tarama arasindaki hareketidir (onceki govde cercevesinde). init teker
    odometrisi tahmini olmali: donus sirasinda isin kaymasini o telafi eder.
    Donus: (dx, dy, dyaw, inlier_orani, rmse, cov3x3). rmse cizgiye dik artik
    (m); cov = rmse^2 * H^-1, yani gozlenemeyen yonde (uzun koridor) buyuk.
    Eslesme yetersizse inlier 0 ve cov None.
    """
    from scipy.spatial import cKDTree
    fail = (0.0, 0.0, 0.0, 0.0, float("inf"), None)
    if len(source) < 20 or len(target) < 20:
        return fail
    tree = cKDTree(target)
    normals, flat = _normals(target)
    x, y, th = init
    gate = max_dist
    inl, rmse, h = 0.0, float("inf"), None
    for _ in range(iterations):
        c, s_ = math.cos(th), math.sin(th)
        rot = source @ np.array([[c, s_], [-s_, c]])
        moved = rot + (x, y)
        dist, idx = tree.query(moved, distance_upper_bound=gate)
        ok = np.isfinite(dist)
        ok[ok] &= flat[idx[ok]] > 0.7              # sadece cizgisel yuzeyler
        inl = float(ok.mean())
        if ok.sum() < 15:
            return fail
        n = normals[idx[ok]]
        r = np.einsum("ij,ij->i", n, moved[ok] - target[idx[ok]])
        jac = np.column_stack((n, n[:, 0] * -rot[ok, 1] + n[:, 1] * rot[ok, 0]))
        h = jac.T @ jac
        try:
            delta = -np.linalg.solve(h + 1e-9 * np.eye(3), jac.T @ r)
        except np.linalg.LinAlgError:
            return fail
        x, y, th = x + delta[0], y + delta[1], th + delta[2]
        rmse = float(np.sqrt(np.mean(r ** 2)))
        gate = max(0.15, min(gate, 4.0 * rmse + 0.1))
        if np.abs(delta).max() < tol:
            break
    th = math.atan2(math.sin(th), math.cos(th))
    try:
        cov = max(rmse, 0.005) ** 2 * np.linalg.inv(h)
    except np.linalg.LinAlgError:
        return fail
    return x, y, th, inl, rmse, cov


def condition_ranges(ranges, mode="clear", seed=0):
    """Lidar menzillerine hava kaynakli gurultu, kayip ve menzil siniri uygula."""
    sigma, keep, max_range = WEATHER.get(mode, WEATHER["clear"])
    rng = random.Random(seed)
    out = []
    for value in ranges:
        if not math.isfinite(value):
            out.append(value)
        elif rng.random() > keep or value > max_range:
            out.append(float("inf"))
        else:
            out.append(max(0.0, value + rng.gauss(0.0, sigma)))
    return out


def visible_tags(robot, stations, max_range=8.0, fov=1.35):
    """Kamera gorus konisindeki palet etiketlerini robot koordinatinda dondurur."""
    result = []
    for station in stations:
        if not station.get("pallet"):
            continue
        dx, dy = station["x"] - robot["x"], station["y"] - robot["y"]
        distance = math.hypot(dx, dy)
        bearing = math.atan2(dy, dx) - robot.get("yaw", 0.0)
        bearing = math.atan2(math.sin(bearing), math.cos(bearing))
        if distance <= max_range and abs(bearing) <= fov / 2:
            result.append({"id": station["pallet"], "station": station["name"],
                           "range": round(distance, 3), "bearing": round(bearing, 4),
                           "x": round(distance * math.cos(bearing), 3),
                           "y": round(distance * math.sin(bearing), 3)})
    return sorted(result, key=lambda item: item["range"])


@dataclass
class MissionMetric:
    started: float
    state: str = "running"
    finished: float = 0.0


@dataclass
class MetricsAccumulator:
    last_t: float = 0.0
    robot_pos: dict = field(default_factory=dict)
    distance: dict = field(default_factory=dict)
    rtk_seconds: dict = field(default_factory=dict)
    missions: dict = field(default_factory=dict)

    def update(self, snapshot):
        now = float(snapshot.get("t", self.last_t))
        dt = max(0.0, min(5.0, now - self.last_t)) if self.last_t else 0.0
        for robot in snapshot.get("robots", []):
            name = robot["name"]
            self.distance.setdefault(name, 0.0)
            pos = (float(robot.get("x", 0.0)), float(robot.get("y", 0.0)))
            if name in self.robot_pos:
                step = math.dist(pos, self.robot_pos[name])
                if step < 5.0:
                    self.distance[name] = self.distance.get(name, 0.0) + step
            self.robot_pos[name] = pos
            mode = (robot.get("gnss") or {}).get("mode", "UNKNOWN")
            modes = self.rtk_seconds.setdefault(name, {})
            modes[mode] = modes.get(mode, 0.0) + dt
        for task in snapshot.get("tasks", []):
            mid = task["id"]
            if mid not in self.missions and task.get("started", 0.0):
                self.missions[mid] = MissionMetric(float(task["started"]))
            metric = self.missions.get(mid)
            if metric and task.get("state") in ("done", "failed", "cancelled"):
                metric.state = task["state"]
                metric.finished = float(task.get("finished") or now)
        self.last_t = now

    def snapshot(self):
        durations = [m.finished - m.started for m in self.missions.values()
                     if m.finished and m.state == "done"]
        return {
            "distance_m": {k: round(v, 2) for k, v in self.distance.items()},
            "rtk_seconds": {r: {k: round(v, 1) for k, v in modes.items()}
                            for r, modes in self.rtk_seconds.items()},
            "mission_count": len(self.missions),
            "completed": len(durations),
            "mean_mission_s": round(sum(durations) / len(durations), 1) if durations else 0.0,
        }


class ReservationTable:
    """Serit/kavsak kaynaklari icin FIFO rezervasyon tablosu."""

    def __init__(self):
        self.owner, self.queue = {}, {}

    def acquire(self, resource, robot):
        if self.owner.get(resource) in (None, robot):
            self.owner[resource] = robot
            return True
        queue = self.queue.setdefault(resource, [])
        if robot not in queue:
            queue.append(robot)
        return False

    def release(self, resource, robot):
        if self.owner.get(resource) != robot:
            return False
        queue = self.queue.setdefault(resource, [])
        self.owner[resource] = queue.pop(0) if queue else None
        return True

    def cancel(self, robot):
        for queue in self.queue.values():
            if robot in queue:
                queue.remove(robot)


class ChargePolicy:
    """N robot arasinda sinirli aktif ve sinirli sarj yuvasi politikasi.

    Sarj gereken yedekler varis sirasina gore FIFO kuyruga girer; kuyrugun ilk
    charger_count robotu sarj olur, digerleri bekler. Dolu yedekler "ready".
    """

    def __init__(self, active_limit=5, charger_count=3, full=99.5):
        self.active_limit, self.charger_count, self.full = active_limit, charger_count, full
        self.queue = []

    def classify(self, robots):
        active = [r["name"] for r in robots if r.get("active")]
        needing = [r["name"] for r in robots if not r.get("active") and r.get("battery", 0.0) < self.full]
        self.queue = [n for n in self.queue if n in needing]
        self.queue += [n for n in needing if n not in self.queue]
        reserves = [r["name"] for r in robots if not r.get("active")]
        return {"active": active[:self.active_limit],
                "charging": self.queue[:self.charger_count],
                "charge_queue": self.queue[self.charger_count:],
                "ready": [n for n in reserves if n not in self.queue]}
