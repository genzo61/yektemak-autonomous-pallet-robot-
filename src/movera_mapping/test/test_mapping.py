import math

import numpy as np
import pytest

from movera_mapping import grid as G
from movera_mapping.metrics import align_start, ate, map_quality, se2, apply
from movera_mapping.route import FollowerConfig, RateLimiter, RouteFollower, simulate


# --------------------------------------------------------------------------- rota
def dist_to_polyline(p, pts):
    best = 1e9
    for (x0, y0), (x1, y1) in zip(pts[:-1], pts[1:]):
        dx, dy = x1 - x0, y1 - y0
        L2 = dx * dx + dy * dy
        t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((p[0] - x0) * dx + (p[1] - y0) * dy) / L2))
        best = min(best, math.hypot(p[0] - x0 - t * dx, p[1] - y0 - t * dy))
    return best


def test_follower_completes_square_and_stays_on_path():
    wp = [[0, 0, "path"], [5, 0, "path"], [5, 4, "path"], [0, 4, "path"], [0, 0, "path"]]
    f = RouteFollower(wp)
    tr = simulate(f, (0.0, 0.0, 0.0), limiter=RateLimiter())
    assert f.done
    _, x, y, _ = tr[-1]
    assert math.hypot(x, y) < 0.08
    pts = [(a, b) for a, b, _ in wp]
    assert max(dist_to_polyline((x, y), pts) for _, x, y, _ in tr) < 0.12


def test_follower_fixed_heading_strafes_without_turning():
    wp = [[0, 0, "path"], [0, 3, 0.0], [0, 0, 0.0]]       # yuz +x, sola sonra saga kay
    f = RouteFollower(wp)
    tr = simulate(f, (0.0, 0.0, 0.0), limiter=RateLimiter())
    assert f.done
    assert max(abs(yaw) for *_, yaw in tr) < 0.02
    assert max(y for _, _, y, _ in tr) == pytest.approx(3.0, abs=0.08)


def test_follower_turns_in_place_before_driving():
    f = RouteFollower([[0, 0, "path"], [0, 2, "path"]], FollowerConfig())
    vx, vy, wz = f.update(0.0, 0.0, 0.0)          # hedef +y, robot +x'e bakiyor
    assert abs(vx) < 0.11 and abs(vy) < 0.11 and wz > 0.3


def test_rate_limiter_limits_acceleration():
    lim = RateLimiter((0.5, 0.4, 0.6))
    vx, vy, wz = lim((1.0, -1.0, 1.0), 0.1)
    assert (vx, vy, wz) == pytest.approx((0.05, -0.04, 0.06))


def test_follower_rejects_bad_mode():
    with pytest.raises(ValueError):
        RouteFollower([[0, 0, "path"], [1, 0, "sideways"]])


# --------------------------------------------------------------------------- izgara
def room(res=0.05, size=(8.0, 6.0), origin=(-1.0, -1.0, 0.0), wall=0.1):
    W, H = int(size[0] / res), int(size[1] / res)
    d = np.full((H, W), G.FREE, np.int8)
    w = int(round(wall / res))
    d[:w], d[-w:], d[:, :w], d[:, -w:] = G.OCC, G.OCC, G.OCC, G.OCC
    return G.Grid(d, res, origin)


def test_grid_roundtrip(tmp_path):
    g = room()
    g.data[10:12, 10:30] = G.UNKNOWN
    G.save(g, str(tmp_path / "m.yaml"), note="deneme")
    h = G.load(str(tmp_path / "m.yaml"))
    assert np.array_equal(g.data, h.data)
    assert h.origin == g.origin and h.resolution == g.resolution


def test_clean_removes_speckles_and_fills_holes_but_keeps_walls():
    g = room()
    g.data[50, 50] = G.OCC                         # tek benek
    g.data[60:63, 70:73] = G.UNKNOWN               # kucuk delik
    g.data[0:5, 40:45] = G.UNKNOWN                 # kenara acilan bilinmeyen: dokunma
    c, st = G.clean(g)
    assert c.data[50, 50] == G.FREE
    assert np.all(c.data[60:63, 70:73] == G.FREE)
    assert np.all(c.data[0:5, 40:45] == G.UNKNOWN)
    assert np.all(c.data[:, :2] == G.OCC)
    assert st == {"speckles_removed": 1, "holes_filled": 9}


# --------------------------------------------------------------------------- olcum
def slam_from_truth(truth, start):
    """Gercek haritayi baslangic pozuna gore 'map' cercevesine tasinmis gibi uret."""
    pts = truth.cell_centers(truth.data == G.OCC)
    T = np.linalg.inv(se2(*start))
    local = apply(T, pts)
    res = truth.resolution
    ox, oy = local.min(0) - 1.0
    W = int((local[:, 0].max() - ox + 1.0) / res) + 1
    H = int((local[:, 1].max() - oy + 1.0) / res) + 1
    d = np.full((H, W), G.FREE, np.int8)
    i = np.round((local[:, 0] - ox) / res - 0.5).astype(int)
    j = np.round((local[:, 1] - oy) / res - 0.5).astype(int)
    d[j, i] = G.OCC
    return G.Grid(d, res, (float(ox), float(oy), 0.0))


def test_map_quality_perfect_map():
    truth = room()
    start = (2.0, 1.5, 0.0)
    q = map_quality(slam_from_truth(truth, start), truth, start)
    assert q.mean_err < 0.03 and q.within_10cm > 0.99
    assert q.recall_10cm > 0.95
    assert abs(q.align_dyaw_deg) < 0.5


def test_map_quality_detects_rotation_error():
    truth = room()
    start = (2.0, 1.5, 0.3)
    slam = slam_from_truth(truth, start)
    bad = (2.0, 1.5, 0.3 + math.radians(3.0))       # 3 derece yanlis baslangic yonu
    q = map_quality(slam, truth, bad)
    assert q.mean_err > 0.05
    assert abs(abs(q.align_dyaw_deg) - 3.0) < 0.6
    assert q.mean_err_aligned < 0.04


def test_ate_with_start_alignment():
    t = np.linspace(0, 10, 101)
    truth = np.column_stack([t, np.zeros_like(t) + 2.0, np.zeros_like(t)])
    est_local = np.column_stack([t * 1.01, np.zeros_like(t), np.zeros_like(t)])   # %1 olcek hatasi
    est = align_start(est_local, truth)
    r = ate(est, truth)
    assert r["final"] == pytest.approx(0.10, abs=1e-6)
    assert r["max"] == pytest.approx(0.10, abs=1e-6)


def test_world_to_frame_roundtrip():
    from movera_mapping.route import world_to_frame
    from movera_mapping.metrics import se2
    origin = (3.5, 3.0, 0.4)
    p = world_to_frame((10.0, 5.0, 1.0), origin)
    back = apply(se2(*origin), np.array([[p[0], p[1]]]))[0]
    assert back == pytest.approx([10.0, 5.0])
    assert p[2] == pytest.approx(0.6)


def test_stations_to_frame_moves_poses_keeps_fields():
    from movera_mapping.route import stations_to_frame
    st = {"CH": {"x": 3.5, "y": 3.0, "yaw": 0.0, "type": "charge", "load": "stand"},
          "A": {"x": 4.5, "y": 6.2, "yaw": math.pi / 2, "type": "buffer"},
          "B": {"x": 33.5, "y": 6.0}}                                   # yaw yok = 0
    out = stations_to_frame(st, (3.5, 3.0, 0.0))
    assert (out["CH"]["x"], out["CH"]["y"], out["CH"]["yaw"]) == (0.0, 0.0, 0.0)   # home = map orijini
    assert (out["A"]["x"], out["A"]["y"]) == pytest.approx((1.0, 3.2))
    assert out["A"]["yaw"] == pytest.approx(math.pi / 2, abs=1e-4)
    assert out["A"]["type"] == "buffer" and out["CH"]["load"] == "stand"
    assert (out["B"]["x"], out["B"]["y"], out["B"]["yaw"]) == pytest.approx((30.0, 3.0, 0.0))
    assert st["A"]["x"] == 4.5                                          # girdi degismez


def test_stations_to_frame_rotated_origin():
    from movera_mapping.route import stations_to_frame
    out = stations_to_frame({"S": {"x": 1.0, "y": 2.0, "yaw": math.pi}}, (1.0, 0.0, math.pi / 2))
    assert (out["S"]["x"], out["S"]["y"]) == pytest.approx((2.0, 0.0), abs=1e-4)
    assert out["S"]["yaw"] == pytest.approx(math.pi / 2, abs=1e-4)


def test_keepout_marks_polygon_cells_only():
    g = G.Grid(np.zeros((40, 60), np.int8), 0.1, (-1.0, -1.0, 0.0))
    g.data[0, 0] = G.UNKNOWN
    out, n = G.keepout(g, [[(1.0, 1.0), (2.0, 1.0), (2.0, 1.5), (1.0, 1.5)]])
    assert n == 10 * 5
    assert out.data[22, 25] == G.OCC            # (1.55, 1.25) icerde
    assert out.data[30, 25] == G.FREE
    assert out.data[0, 0] == G.UNKNOWN
    assert g.data[22, 25] == G.FREE             # giris degismez


def test_points_in_rotated_polygon():
    c, s = math.cos(0.5), math.sin(0.5)
    sq = [(c * x - s * y, s * x + c * y) for x, y in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
    pts = np.array([[0.0, 0.0], [0.9 * c, 0.9 * s], [1.1 * c, 1.1 * s], [3.0, 0.0]])
    assert G.points_in_polygon(pts, sq).tolist() == [True, True, False, False]


def test_map_origin_defaults_to_home():
    from movera_mapping.route import map_origin
    assert map_origin({"home": [3.5, 3.0, 0.0]}) == (3.5, 3.0, 0.0)
    assert map_origin({"home": [3.5, 3.0, 0.0], "map_origin": [0, 0, 0]}) == (0, 0, 0)


# --------------------------------------------------------------------------- georeferans
from movera_mapping import georef as GR  # noqa: E402


def test_fit_rigid_recovers_transform_with_noise():
    rng = np.random.default_rng(1)
    src = rng.uniform(-20, 20, size=(200, 2))
    T = (math.radians(37.0), 12.5, -4.0)
    dst = GR.apply_rigid(T, src) + rng.normal(0, 0.02, size=src.shape)
    th, tx, ty = GR.fit_rigid_2d(src, dst)
    assert abs(th - T[0]) < math.radians(0.05)
    assert abs(tx - T[1]) < 0.01 and abs(ty - T[2]) < 0.01


def test_invert_rigid_roundtrip():
    T = (0.7, 3.0, -2.0)
    p = np.array([[1.0, 2.0], [-5.0, 4.0]])
    assert np.allclose(GR.apply_rigid(GR.invert_rigid(T), GR.apply_rigid(T, p)), p)


def test_robust_fit_rejects_rtk_jumps():
    rng = np.random.default_rng(2)
    src = np.column_stack([np.linspace(0, 30, 300), 5 * np.sin(np.linspace(0, 6, 300))])
    T = (math.radians(-12.0), 3.5, 0.2)
    dst = GR.apply_rigid(T, src) + rng.normal(0, 0.015, size=src.shape)
    dst[::25] += 0.8                                  # 12 sicrama
    (th, tx, ty), keep, r = GR.robust_fit(src, dst)
    assert keep.sum() == 300 - 12
    assert abs(th - T[0]) < math.radians(0.05) and math.hypot(tx - T[1], ty - T[2]) < 0.01


def test_spread_flags_collinear_points():
    line = np.column_stack([np.linspace(0, 20, 50), np.zeros(50)])
    big, small = GR.spread(line)
    assert big > 5 and small < 1e-6


def test_transform_grid_moves_obstacle_to_world_position():
    # 'map' = robotun baslangic pozu (10, 5, 90 derece); engel haritada (2, 0) -> dunyada (10, 7)
    data = np.zeros((80, 80), np.int8)
    g = G.Grid(data, 0.05, (-2.0, -2.0, 0.0))
    i, j = g.world_to_cell(np.array([[2.0, 0.0]]))
    g.data[j[0] - 1:j[0] + 2, i[0] - 1:i[0] + 2] = G.OCC
    geo = GR.transform_grid(g, (math.pi / 2, 10.0, 5.0))
    assert geo.origin[2] == 0.0
    occ = geo.cell_centers(geo.data == G.OCC)
    assert np.allclose(occ.mean(axis=0), [10.0, 7.0], atol=0.05)
    tilted = GR.transform_grid(g, (math.radians(30.0), 0.0, 0.0))
    assert (tilted.data == G.UNKNOWN).any()          # egik kopyanin kose bosluklari bilinmiyor


def test_transform_grid_keeps_thin_wall_continuous():
    g = G.Grid(np.zeros((100, 100), np.int8), 0.05, (0.0, 0.0, 0.0))
    g.data[50, 10:90] = G.OCC                        # 1 hucre kalinliginda 4 m duvar
    T = (math.radians(30.0), 1.0, 2.0)
    geo = GR.transform_grid(g, T)
    line = np.column_stack([np.linspace(0.6, 4.4, 200), np.full(200, 2.525)])
    i, j = geo.world_to_cell(GR.apply_rigid(T, line))
    assert np.all(geo.data[j, i] == G.OCC)           # egik duvarda delik yok
