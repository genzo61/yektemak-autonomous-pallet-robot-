import numpy as np
import pytest

from movera_mapping.zones import Grid, ZoneMap, combine_percent, points_in_polygon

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
