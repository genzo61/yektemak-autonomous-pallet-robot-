"""Servis araci cekirdegi: her gecide iki yonden, farkli faz ve hizlarda robot yaklasimi."""

import math
import os

import pytest

from movera_site_akis.traffic import Shuttle, load_lanes

LANES = load_lanes(os.path.join(os.path.dirname(__file__), "..", "config", "akis_traffic.json"))
# Her hattin ortasinda robotun gectigi koridor noktasi
CROSS = [(15.9, 4.5), (38.1, 13.5), (18.5, 27.0)]
R_LOADED = math.hypot(1.47, 1.07)   # yuklu sehpa dis siniri yaricapi (+5 cm)
R_CAR = math.hypot(0.75, 0.54)      # servis araci govde yaricapi


def test_lanes_config():
    assert len(LANES) == 3
    for t in LANES:
        assert t["speed"] > 0 and t["wait"] >= 0 and t["topic"].startswith("/akis/")


@pytest.mark.parametrize("cfg,cross", list(zip(LANES, CROSS)))
def test_yields_to_robot_from_both_sides(cfg, cross):
    x, y = cross
    closest = math.inf
    dt = 0.05
    for speed in (0.35, 0.55, 0.80, 1.0, 1.15):
        for side in (-1, 1):
            for phase in range(24):
                car = Shuttle(cfg)
                for _ in range(phase * 24):
                    car.step(dt)
                for k in range(math.ceil(18 / speed / dt) + 1):
                    s = side * (k * speed * dt - 9)
                    robot = (x - s * car.uy, y + s * car.ux)
                    before = car.s
                    car.step(dt, robot)
                    assert -1e-8 <= car.s <= car.length + 1e-8
                    assert abs(car.s - before) <= cfg["speed"] * dt + 2e-5
                    closest = min(closest, math.dist(robot, car.xy()))
                assert car.free, "robot uzaklasinca arac serbest kalmali"
    assert closest > R_LOADED + R_CAR


@pytest.mark.parametrize("cfg,cross", list(zip(LANES, CROSS)))
def test_parked_car_waits_then_resumes(cfg, cross):
    x, y = cross
    car = Shuttle(cfg)
    for _ in range(1200):
        car.step(0.05, (x, y))
        assert car.s == 0
    free = [car.step(0.05, (x + 20, y)) for _ in range(700)]
    assert max(free) == car.length and min(free[free.index(car.length):]) == 0.0


def test_bad_dt_is_ignored():
    car = Shuttle(LANES[0])
    assert car.step(float("nan")) == 0.0 and car.step(-1.0) == 0.0
