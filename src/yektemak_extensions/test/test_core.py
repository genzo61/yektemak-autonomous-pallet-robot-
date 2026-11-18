import math

from yektemak_extensions.core import (ChargePolicy, MetricsAccumulator, ReservationTable,
                                      condition_ranges, icp_2d, scan_points, visible_tags)


def test_weather_is_deterministic_and_limits_fog_range():
    a = condition_ranges([1.0, 4.0, 12.0], "fog", 7)
    b = condition_ranges([1.0, 4.0, 12.0], "fog", 7)
    assert a == b
    assert math.isinf(a[2])


def test_visible_tags_respects_camera_cone():
    robot = {"x": 0, "y": 0, "yaw": 0}
    stations = [{"name": "A", "x": 4, "y": 0, "pallet": "palet_7"},
                {"name": "B", "x": -2, "y": 0, "pallet": "palet_8"}]
    assert [x["id"] for x in visible_tags(robot, stations)] == ["palet_7"]


def test_metrics_distance_rtk_and_duration():
    m = MetricsAccumulator()
    m.update({"t": 10, "robots": [{"name": "r1", "x": 0, "y": 0,
                                      "gnss": {"mode": "FIX"}}],
              "tasks": [{"id": "T1", "started": 10, "state": "running"}]})
    m.update({"t": 12, "robots": [{"name": "r1", "x": 3, "y": 4,
                                      "gnss": {"mode": "FLOAT"}}],
              "tasks": [{"id": "T1", "started": 10, "finished": 12, "state": "done"}]})
    s = m.snapshot()
    assert s["distance_m"]["r1"] == 0.0  # teleport filtresi (>5 degil, tam 5 kabul edilmiyor)
    assert s["completed"] == 1 and s["mean_mission_s"] == 2.0


def test_fifo_reservation():
    r = ReservationTable()
    assert r.acquire("junction_1", "r1")
    assert not r.acquire("junction_1", "r2")
    assert r.release("junction_1", "r1")
    assert r.owner["junction_1"] == "r2"


def test_charge_policy_three_chargers_fifo():
    robots = [{"name": f"r{i}", "active": i < 5, "battery": i * 10} for i in range(10)]
    policy = ChargePolicy()
    s = policy.classify(robots)
    assert len(s["active"]) == 5
    assert s["charging"] == ["r5", "r6", "r7"] and s["charge_queue"] == ["r8", "r9"]
    # FIFO: ilk robot dolunca siradaki (r8) sarja baslar, dolan "ready" olur
    robots[5]["battery"] = 100.0
    s = policy.classify(robots)
    assert s["charging"] == ["r6", "r7", "r8"] and s["ready"] == ["r5"]
    # aktiften dusen robot kuyrugun sonuna eklenir
    robots[0]["active"] = False
    assert policy.classify(robots)["charge_queue"] == ["r9", "r0"]


def _room_scan(px, py, pyaw, n=720):
    """10x6 m dikdortgen oda + bir kolon icinde ideal 360 derece tarama."""
    angles = [-math.pi + i * 2 * math.pi / n for i in range(n)]
    walls = [((-4, -3), (6, -3)), ((6, -3), (6, 3)), ((6, 3), (-4, 3)), ((-4, 3), (-4, -3)),
             ((1, 1), (1.6, 1)), ((1.6, 1), (1.6, 1.4)), ((1.6, 1.4), (1, 1.4)), ((1, 1.4), (1, 1))]
    out = []
    for a in angles:
        dx, dy = math.cos(a + pyaw), math.sin(a + pyaw)
        best = float("inf")
        for (x1, y1), (x2, y2) in walls:
            ex, ey = x2 - x1, y2 - y1
            den = dx * ey - dy * ex
            if abs(den) < 1e-9:
                continue
            t = ((x1 - px) * ey - (y1 - py) * ex) / den
            u = ((x1 - px) * dy - (y1 - py) * dx) / den
            if t > 0 and 0 <= u <= 1:
                best = min(best, t)
        out.append(best)
    return out, -math.pi, 2 * math.pi / n


def test_icp_recovers_translation_and_rotation():
    prev, amin, inc = _room_scan(0.0, 0.0, 0.0)
    # robot onceki cercevede 0.12 m ileri, 0.02 m sola gitti ve 0.07 rad dondu
    cur, _, _ = _room_scan(0.12, 0.02, 0.07)
    dx, dy, dth, inl, rmse, cov = icp_2d(scan_points(cur, amin, inc, step=2),
                                    scan_points(prev, amin, inc, step=2), init=(0.1, 0.0, 0.06))
    assert abs(dx - 0.12) < 0.01 and abs(dy - 0.02) < 0.01 and abs(dth - 0.07) < 0.005
    assert inl > 0.8 and rmse < 0.01 and cov[0, 0] < 1e-4


def test_icp_corridor_is_unobservable_along_walls():
    # iki uzun paralel duvar: x yonunde hareket gozlenemez -> x varyansi buyuk
    def corridor(px):
        n = 720
        out = []
        for i in range(n):
            a = -math.pi + i * 2 * math.pi / n
            sa = math.sin(a)
            out.append(abs(1.5 / sa) if abs(sa) > 0.05 and abs(1.5 / sa) < 25 else float("inf"))
        return out, -math.pi, 2 * math.pi / n
    prev, amin, inc = corridor(0.0)
    cur, _, _ = corridor(0.1)
    r = icp_2d(scan_points(cur, amin, inc), scan_points(prev, amin, inc), init=(0.1, 0.0, 0.0))
    assert r[5] is None or r[5][0, 0] > 100 * r[5][1, 1]


def test_icp_rejects_too_few_points():
    assert icp_2d(scan_points([float("inf")] * 50, 0.0, 0.1), scan_points([1.0] * 50, 0.0, 0.1))[3] == 0.0
