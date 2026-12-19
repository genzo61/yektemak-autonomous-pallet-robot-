"""scan_match: eslesme skoru, yeniden konumlama ve saglik karari (sentetik harita + isin izleme)."""

import math

import numpy as np

from movera_localization.scan_match import (
    DEGRADED, LOST, OK, UNKNOWN, HealthConfig, HealthTracker, LikelihoodField, relocalize, scan_points,
    score)

RES = 0.05


def make_map():
    """30 x 20 m, dis duvar + asimetrik raflar ve bir bolme (belirsizlik olmasin)."""
    w, h = int(30 / RES), int(20 / RES)
    g = np.zeros((h, w), dtype=np.int8)

    def box(x0, y0, x1, y1):
        g[int(y0 / RES):int(y1 / RES), int(x0 / RES):int(x1 / RES)] = 100

    box(0, 0, 30, 0.2)
    box(0, 19.8, 30, 20)
    box(0, 0, 0.2, 20)
    box(29.8, 0, 30, 20)
    for i, x in enumerate((5, 9, 13)):
        box(x, 4, x + 1.0, 9 + i * 2)          # farkli boylarda raflar
    box(20, 12, 20.3, 20)                        # bolme duvari
    box(23, 4, 26, 6)                            # blok
    box(6, 15, 7, 16)                            # kolon
    return g


def raycast(g, pose, n=360, rmax=20.0):
    x, y, yaw = pose
    angles = np.linspace(-math.pi, math.pi, n, endpoint=False)
    ranges = np.full(n, rmax)
    for k, a in enumerate(angles):
        for r in np.arange(0.1, rmax, RES / 2):
            px, py = x + r * math.cos(yaw + a), y + r * math.sin(yaw + a)
            i, j = int(px / RES), int(py / RES)
            if not (0 <= i < g.shape[1] and 0 <= j < g.shape[0]) or g[j, i] >= 65:
                ranges[k] = r
                break
    return ranges, angles[0], angles[1] - angles[0]


G = make_map()
FIELD = LikelihoodField(G, RES, (0.0, 0.0))


def pts_at(pose, sensor=(0.0, 0.0, 0.0)):
    r, amin, inc = raycast(G, pose)
    return scan_points(r, amin, inc, 0.05, 20.0, sensor)


def test_score_true_pose_high_wrong_pose_low():
    true = (17.0, 8.0, 0.3)
    pts = pts_at(true)
    assert score(FIELD, pts, true) > 0.9
    assert score(FIELD, pts, (17.0 + 1.5, 8.0, 0.3)) < 0.6
    assert score(FIELD, pts, (17.0, 8.0, 0.3 + 0.5)) < 0.6


def test_scan_points_drops_max_range_and_applies_sensor_pose():
    ranges = [1.0, 20.0, float("inf"), 2.0]
    p = scan_points(ranges, 0.0, math.pi / 2, 0.05, 20.0, sensor_pose=(0.5, 0.0, 0.0))
    assert p.shape == (2, 2)
    assert np.allclose(p[0], [1.5, 0.0])
    assert np.allclose(p[1], [0.5, -2.0], atol=1e-9)


def test_relocalize_local_from_wrong_prior():
    true = (17.0, 8.0, 0.3)
    res = relocalize(FIELD, pts_at(true), prior=(15.5, 9.0, 0.0), global_search=False)
    assert res.ok, res.reason
    assert math.hypot(res.pose[0] - true[0], res.pose[1] - true[1]) < 0.1
    assert abs(res.pose[2] - true[2]) < 0.05


def test_relocalize_global_kidnap():
    true = (24.5, 15.0, -2.0)
    res = relocalize(FIELD, pts_at(true), prior=(3.0, 2.0, 0.0), local_radius=2.0)
    assert res.ok, res.reason
    assert res.reason == "global"
    assert math.hypot(res.pose[0] - true[0], res.pose[1] - true[1]) < 0.1
    assert abs(math.remainder(res.pose[2] - true[2], 2 * math.pi)) < 0.05


def test_relocalize_refuses_symmetric_corridor():
    """Simetrik bos oda: iki (ya da daha cok) esit aday var, karar verilmez."""
    w, h = int(20 / RES), int(10 / RES)
    g = np.zeros((h, w), dtype=np.int8)
    g[:4, :] = g[-4:, :] = 100
    g[:, :4] = g[:, -4:] = 100
    f = LikelihoodField(g, RES, (0.0, 0.0))
    r, amin, inc = raycast(g, (6.0, 5.0, 0.0))
    res = relocalize(f, scan_points(r, amin, inc, 0.05, 20.0))
    assert not res.ok
    assert "belirsiz" in res.reason


def test_relocalize_too_few_points():
    res = relocalize(FIELD, np.zeros((5, 2)))
    assert not res.ok and "yetersiz" in res.reason


def test_health_tracker_states():
    h = HealthTracker(HealthConfig(lost_time=3.0, recover_time=1.0, smoothing=1.0))
    assert h.update(0.0, 0.9, 100) == OK
    assert h.update(1.0, 0.2, 100) == DEGRADED
    assert h.update(3.0, 0.2, 100) == DEGRADED
    assert h.update(4.1, 0.2, 100) == LOST
    # acik alan: az nokta LOST'u bozmaz
    assert h.update(5.0, 0.0, 5) == LOST
    # iyilesme recover_time kadar surmeli
    assert h.update(6.0, 0.9, 100) == LOST
    assert h.update(7.1, 0.9, 100) == OK


def test_health_tracker_unknown_in_open_area_and_short_dips():
    h = HealthTracker(HealthConfig(lost_time=3.0, smoothing=1.0))
    assert h.update(0.0, 0.0, 10) == UNKNOWN
    assert h.update(1.0, 0.9, 100) == OK
    # gecen bir yaya: kisa dusus LOST yapmaz
    assert h.update(2.0, 0.1, 100) == DEGRADED
    assert h.update(3.0, 0.8, 100) == OK
    assert h.update(5.5, 0.1, 100) == DEGRADED


def test_health_tracker_long_partial_match_is_lost():
    """Kaymis poz duvarlarin bir kismini tutturur (0.4-0.5): uzun surerse LOST."""
    h = HealthTracker(HealthConfig(degraded_lost_time=10.0, smoothing=1.0))
    assert h.update(0.0, 0.9, 100) == OK
    for t in range(1, 10):
        assert h.update(float(t), 0.45, 100) == DEGRADED
    assert h.update(11.5, 0.45, 100) == LOST
    # kisa iyilesme sayaci sifirlar
    h.reset()
    h.update(0.0, 0.45, 100)
    h.update(5.0, 0.9, 100)
    assert h.update(12.0, 0.45, 100) == DEGRADED
