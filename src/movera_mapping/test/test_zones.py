import numpy as np
import pytest

from movera_mapping.zones import Grid, Shape, ZoneMap, combine_percent, points_in_polygon, swept_poses

CFG = {
    "keepout": [{"name": "yaya", "rect": [2.0, 2.0, 4.0, 3.0]},
                {"name": "ucgen", "polygon": [[6, 0], [8, 0], [7, 2]]}],
    "speed": [{"name": "depo", "rect": [0, 0, 5, 5], "percent": 60},
              {"name": "kapi", "rect": [4, 0, 6, 5], "percent": 40}],
}
GRID = Grid(width=200, height=100, resolution=0.05, origin=(0.0, 0.0))   # 10 x 5 m


def test_points_in_polygon():
    poly = [(0, 0), (2, 0), (2, 2), (0, 2)]
    assert points_in_polygon([1, 3, 1.99], [1, 1, 0.01], poly).tolist() == [True, False, True]


def test_keepout_mask_rect_and_polygon():
    z = ZoneMap.from_dict(CFG)
    m = z.keepout_mask(GRID)
    assert m.shape == (100, 200) and m.dtype == np.int8
    # dikdortgen 2 x 1 m = 40 x 20 hucre
    assert (m[40:60, 40:80] == 100).all()
    assert m[30, 30] == 0
    assert m[int(0.5 / 0.05), int(7.0 / 0.05)] == 100      # ucgenin icinde
    assert z.in_keepout(3.0, 2.5) == "yaya" and z.in_keepout(1.0, 1.0) is None


def test_speed_at_lowest_wins():
    z = ZoneMap.from_dict(CFG)
    assert z.speed_at(1.0, 1.0) == (60.0, "depo")
    assert z.speed_at(4.5, 1.0) == (40.0, "kapi")
    assert z.speed_at(9.0, 1.0) == (100.0, None)


def test_blocked_add_merge_expire():
    z = ZoneMap.from_dict({})
    assert z.add_blocked(0.0, 5.0, 2.5, 0.5, ttl=10.0)
    assert not z.add_blocked(1.0, 5.2, 2.5, 0.6, ttl=10.0)      # ayni engel: birlesir
    assert len(z.blocked) == 1 and z.blocked[0].radius == 0.6 and z.blocked[0].expires == 11.0
    m = z.keepout_mask(GRID)
    assert m[int(2.5 / 0.05), int(5.0 / 0.05)] == 100
    assert not z.expire(5.0)
    assert z.expire(11.5) and not z.blocked
    assert (z.keepout_mask(GRID) == 0).all()


def test_bad_percent_rejected():
    with pytest.raises(ValueError):
        ZoneMap.from_dict({"speed": [{"rect": [0, 0, 1, 1], "percent": 0}]})


def test_combine_percent():
    assert combine_percent(0.0, 60.0, 100.0) == 60.0
    assert combine_percent(50.0, 40.0) == 40.0
    assert combine_percent(0.0, 100.0) == 0.0


def test_keepout_margin_dilates():
    z = ZoneMap.from_dict({"keepout": [{"rect": [4.0, 2.0, 5.0, 3.0]}]})
    m0 = z.keepout_mask(GRID)
    m1 = z.keepout_mask(GRID, margin=0.5)
    row = int(2.5 / 0.05)
    assert m0[row, int(3.7 / 0.05)] == 0 and m1[row, int(3.7 / 0.05)] == 100
    assert m1[row, int(3.3 / 0.05)] == 0
    assert (m1 >= m0).all()


# ---------------------------------------------------------------- izdusum kesisimi
CART = Shape((1.2, 0.7), (1.4, 1.0))
SMALL = Shape((0.4, 0.19), (0.6, 0.4))
WALL = ZoneMap.from_dict({"keepout": [{"name": "yasak", "rect": [0.0, 0.0, 5.0, 5.0]}]})


@pytest.mark.parametrize("shape,y", [(CART, -0.9), (SMALL, -0.3)])
def test_load_overhang_detected_only_when_loaded(shape, y):
    # govde bolgenin disinda, yuk iceride
    assert WALL.intrusion((2.0, y, 0.0), shape, loaded=False) is None
    assert WALL.intrusion((2.0, y, 0.0), shape, loaded=True) == "yasak"


@pytest.mark.parametrize("shape,y", [(CART, -1.1), (SMALL, -0.5)])
def test_yaw_decides_intrusion(shape, y):
    assert WALL.intrusion((2.0, y, 0.0), shape, loaded=True) is None
    assert WALL.intrusion((2.0, y, np.pi / 2), shape, loaded=True) == "yasak"


def test_load_offset_shifts_overhang():
    shifted = Shape(CART.body, CART.load, (0.0, 0.3))
    assert WALL.intrusion((2.0, -1.1, 0.0), CART, loaded=True) is None
    assert WALL.intrusion((2.0, -1.1, 0.0), shifted, loaded=True) == "yasak"


def test_thin_zone_between_corners_is_detected():
    thin = ZoneMap.from_dict({"keepout": [{"name": "ince", "rect": [0.5, -9.0, 0.6, 9.0]}]})
    assert thin.intrusion((0.0, 0.0, 0.0), CART, loaded=False) == "ince"


def test_small_zone_fully_inside_body_is_detected():
    dot = ZoneMap.from_dict({"keepout": [{"name": "nokta", "rect": [0.3, 0.3, 0.4, 0.4]}]})
    assert dot.intrusion((0.0, 0.0, 0.0), CART, loaded=False) == "nokta"


def test_rotation_between_samples_is_swept():
    # bas ve son yonde temas yok, donerken kose bolgeye giriyor
    p0, p1 = (2.0, -1.5, 0.0), (2.0, -1.5, np.pi)
    assert not WALL.intrusion(p0, CART, True) and not WALL.intrusion(p1, CART, True)
    assert any(WALL.intrusion(p, CART, True) for p in swept_poses(p0, p1))


def test_sweep_takes_short_way_and_skips_teleport():
    assert all(abs(p[2]) > 3.0 for p in swept_poses((0, 0, 3.1), (0, 0, -3.1)))
    assert len(swept_poses((0, 0, 0), (10, 0, 0))) == 1


def test_zone_check_tool(tmp_path):
    import importlib.util
    import os
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "tools", "zone_check.py")
    spec = importlib.util.spec_from_file_location("zone_check", path)
    zc = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(zc)
    cart, small = zc.robot_shape("cart"), zc.robot_shape("small")
    assert cart.load == (1.4, 1.0) and small.load == (0.6, 0.4)
    # merkez 0.9 m uzakta: yalniz yuklu araba ihlal eder
    at = [(0.0, 2.0, -0.9, 0.0)]
    assert zc.keepout_violations(WALL, cart, [(*s, True) for s in at])
    assert not zc.keepout_violations(WALL, cart, [(*s, False) for s in at])
    assert not zc.keepout_violations(WALL, small, [(*s, True) for s in at])
    assert zc.is_loaded({}, "auto") and zc.is_loaded({"loaded": "nan"}, "auto")
    assert not zc.is_loaded({"loaded": "0.0000"}, "auto")
