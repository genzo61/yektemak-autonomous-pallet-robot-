import math

import numpy as np
import pytest

from movera_cart_tasks.stand_detection import (
    DetectorParams, StandGeometry, cluster, detect_stand, scan_to_points, wrap)

GEOM = StandGeometry()   # 2.70 x 1.90 ayak merkezleri, 0.10 ayak


# --- sentetik LiDAR: kutulara isin atma -------------------------------------------------------

def stand_boxes(x, y, yaw, g=GEOM):
    """Sehpanin dort ayagi: (cx, cy, yaw, yari_x, yari_y)."""
    c, s = math.cos(yaw), math.sin(yaw)
    return [(x + c * lx - s * ly, y + s * lx + c * ly, yaw, g.leg_size / 2, g.leg_size / 2)
            for lx, ly in g.legs()]


def ray_box(o, d, box):
    cx, cy, yaw, hx, hy = box
    c, s = math.cos(yaw), math.sin(yaw)
    ox, oy = o[0] - cx, o[1] - cy
    lo = np.array([c * ox + s * oy, -s * ox + c * oy])
    ld = np.array([c * d[0] + s * d[1], -s * d[0] + c * d[1]])
    t0, t1 = -np.inf, np.inf
    for k, h in ((0, hx), (1, hy)):
        if abs(ld[k]) < 1e-12:
            if abs(lo[k]) > h:
                return np.inf
            continue
        a, b = (-h - lo[k]) / ld[k], (h - lo[k]) / ld[k]
        t0, t1 = max(t0, min(a, b)), min(t1, max(a, b))
    if t1 < max(t0, 0.0):
        return np.inf
    return t0 if t0 > 0 else np.inf


def simulate(boxes, origin=(0.0, 0.0), inc=math.radians(0.1), noise=0.01, rmax=25.0, seed=0):
    """360 derece tarama (base cercevesinde, aci sirasi) -> (N, 2) noktalar."""
    rng = np.random.default_rng(seed)
    angles = -math.pi + np.arange(int(round(2 * math.pi / inc))) * inc
    pts = []
    for a in angles:
        d = (math.cos(a), math.sin(a))
        t = min((ray_box(origin, d, b) for b in boxes), default=np.inf)
        if t < rmax:
            t += rng.normal(0, noise)
            pts.append((origin[0] + t * d[0], origin[1] + t * d[1]))
    return np.array(pts).reshape(-1, 2)


def wall(x0, y0, x1, y1, t=0.2):
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    return (cx, cy, math.atan2(y1 - y0, x1 - x0), math.hypot(x1 - x0, y1 - y0) / 2, t / 2)


def check(det, x, y, yaw, tol_xy=0.015, tol_yaw=math.radians(0.5)):
    assert det is not None
    assert math.hypot(det.x - x, det.y - y) < tol_xy, (det, x, y)
    assert abs(wrap(det.yaw - yaw)) < tol_yaw, (math.degrees(det.yaw), math.degrees(yaw))


# --- testler ------------------------------------------------------------------------------------

def test_geometry_from_cart_config_matches_stand_model():
    cfg = {"body": {"length": 2.4, "width": 1.4},
           "stand": {"leg_size": 0.10, "gap_x": 0.10, "gap_y": 0.20}}
    g = StandGeometry.from_cart_config(cfg)
    assert g.leg_dx == pytest.approx(2.70) and g.leg_dy == pytest.approx(1.90)
    assert g.inner_half == pytest.approx((1.30, 0.90))     # ic aciklik 2.60 x 1.80


def test_cluster_splits_on_gaps_and_joins_wraparound():
    p = np.array([[1, 0], [1, 0.02], [1, 0.04], [2, 1], [2, 1.02], [1, -0.02]])
    groups = cluster(p, 0.05)
    assert sorted(len(g) for g in groups) == [2, 4]


def test_scan_to_points_drops_invalid():
    p = scan_to_points([1.0, float("inf"), 0.05, 2.0], 0.0, math.pi / 2, range_min=0.1)
    assert p.shape == (2, 2)
    assert p[1] == pytest.approx([0.0, -2.0], abs=1e-9)


@pytest.mark.parametrize("x,y,yaw_deg", [(3.0, 0.0, 0.0), (3.2, 0.3, 4.0), (2.8, -0.4, -7.0), (3.6, 0.6, 12.0)])
def test_detects_stand_from_staging_pose_with_cm_accuracy(x, y, yaw_deg):
    yaw = math.radians(yaw_deg)
    pts = simulate(stand_boxes(x, y, yaw), seed=int(x * 10))
    det = detect_stand(pts, GEOM, prior=(3.0, 0.0, 0.0))
    check(det, x, y, yaw)
    assert det.legs == 4 and det.obstruction == 0 and det.rms < 0.02


def test_without_prior_yaw_faces_away_from_robot():
    pts = simulate(stand_boxes(3.0, 0.5, math.radians(185.0)))
    det = detect_stand(pts, GEOM)
    check(det, 3.0, 0.5, math.radians(5.0))      # 180 derece simetrik: robottan uzaga bakan yon


def test_prior_yaw_selects_symmetric_equivalent():
    pts = simulate(stand_boxes(3.0, 0.0, 0.0))
    det = detect_stand(pts, GEOM, prior=(3.0, 0.0, math.pi))
    check(det, 3.0, 0.0, math.pi)


def test_two_lidars_merged_and_robot_under_stand():
    """Araba sehpanin altinda (merkezler ust uste): capraz koselerdeki iki LiDAR."""
    boxes = stand_boxes(0.05, -0.02, math.radians(1.5))
    a = simulate(boxes, origin=(1.15, 0.65), seed=1)
    b = simulate(boxes, origin=(-1.15, -0.65), seed=2)
    pts = np.vstack([a, b])
    pts = pts[np.argsort(np.arctan2(pts[:, 1], pts[:, 0]))]     # birlestirici aci sirasina dizer
    det = detect_stand(pts, GEOM, prior=(0.0, 0.0, 0.0))
    check(det, 0.05, -0.02, math.radians(1.5))
    assert det.obstruction == 0


def test_occluded_leg_still_detected_with_three():
    x, y = 3.0, 0.0
    boxes = stand_boxes(x, y, 0.0)
    occluder = (1.6, -1.05, 0.0, 0.15, 0.15)        # on-sag ayagi ortuyor (bir koli)
    pts = simulate(boxes + [occluder])
    det = detect_stand(pts, GEOM, prior=(x, y, 0.0))
    check(det, x, y, 0.0, tol_xy=0.02)
    assert det.legs == 3


def test_rejects_when_only_two_legs_visible():
    boxes = stand_boxes(3.0, 0.0, 0.0)[:2]           # sadece on ayaklar
    assert detect_stand(simulate(boxes), GEOM, prior=(3.0, 0.0, 0.0)) is None
    det = detect_stand(simulate(boxes), GEOM, DetectorParams(min_legs=2), prior=(3.0, 0.0, 0.0))
    assert det is not None and det.legs == 2


def test_picks_expected_stand_among_neighbours_and_clutter():
    """Yan yana uc sehpa + duvar + raf dikmeleri; beklenen poz ortadakini secer."""
    boxes = []
    for yy in (-2.3, 0.0, 2.3):
        boxes += stand_boxes(3.5, yy, 0.0)
    boxes.append(wall(6.0, -6.0, 6.0, 6.0))
    boxes += [(x, -4.0, 0.0, 0.05, 0.05) for x in (1.0, 3.7, 6.4)]      # raf dikmeleri (ayak boyunda)
    pts = simulate(boxes, seed=3)
    det = detect_stand(pts, GEOM, prior=(3.4, 0.1, 0.0))
    check(det, 3.5, 0.0, 0.0)
    det2 = detect_stand(pts, GEOM, prior=(3.5, 2.2, 0.0))
    check(det2, 3.5, 2.3, 0.0)


def test_stand_with_object_in_opening_is_flagged():
    boxes = stand_boxes(3.0, 0.0, 0.0) + [(3.4, 0.1, 0.0, 0.25, 0.2)]   # altinda bir kutu var
    det = detect_stand(simulate(boxes), GEOM, prior=(3.0, 0.0, 0.0))
    assert det is not None and det.obstruction > 10


def test_no_stand_returns_none():
    boxes = [wall(4.0, -3.0, 4.0, 3.0)] + [(2.0, y, 0.0, 0.05, 0.05) for y in (-1.0, 1.0)]
    assert detect_stand(simulate(boxes), GEOM, prior=(3.0, 0.0, 0.0)) is None


def test_wrong_size_rectangle_is_not_a_stand():
    small = StandGeometry(leg_dx=2.0, leg_dy=1.2)
    boxes = stand_boxes(3.0, 0.0, 0.0, g=small)
    assert detect_stand(simulate(boxes), GEOM, prior=(3.0, 0.0, 0.0)) is None


def test_far_from_prior_is_rejected():
    pts = simulate(stand_boxes(3.0, 2.0, 0.0))
    assert detect_stand(pts, GEOM, prior=(3.0, 0.0, 0.0)) is None


def test_accuracy_over_many_noisy_scans():
    rng = np.random.default_rng(7)
    errs, yerrs = [], []
    for k in range(30):
        x, y, yaw = 3.0 + rng.uniform(-0.3, 0.3), rng.uniform(-0.3, 0.3), rng.uniform(-0.15, 0.15)
        det = detect_stand(simulate(stand_boxes(x, y, yaw), seed=100 + k, inc=math.radians(0.25)), GEOM,
                           prior=(3.0, 0.0, 0.0))
        assert det is not None
        errs.append(math.hypot(det.x - x, det.y - y))
        yerrs.append(abs(wrap(det.yaw - yaw)))
    assert np.percentile(errs, 95) < 0.012
    assert math.degrees(np.percentile(yerrs, 95)) < 0.4
