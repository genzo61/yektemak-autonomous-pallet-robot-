import math

import yaml

from movera_localization.arbiter import (DEAD_RECKONING, FUSED, GNSS, INDOOR, LIDAR, LOST, OUTDOOR,
                                         TRANSITION, Arbiter, ArbiterConfig, combine_speed, parse_zones)
from movera_localization.metrics import ErrorStats
from movera_localization.odom_drift import DriftConfig, OdomDrift

ZONES = parse_zones([
    {"name": "depo", "rect": [0, -6, 10.5, 6], "type": "indoor"},
    {"name": "kapi", "rect": [10.5, -6, 16, 6], "type": "transition"},
])


def make(x=2.0, y=0.0):
    a = Arbiter(ZONES, ArbiterConfig(), t0=0.0)
    a.update_fused(x, y, 0.0)
    return a


def test_zone_lookup_and_default_outdoor():
    a = make()
    assert a.zone_at(5, 0)[0] == INDOOR
    assert a.zone_at(12, 0)[0] == TRANSITION
    assert a.zone_at(25, 0) == (OUTDOOR, None)


def test_parse_zones_normalizes_rect():
    z = parse_zones([{"rect": [5, 5, 0, 0], "type": "indoor"}])[0]
    assert z.rect == (0.0, 0.0, 5.0, 5.0) and z.name == "indoor"


def test_gnss_rejected_indoor_even_with_fix():
    a = make()
    a.set_gnss_mode("FIX")
    assert not a.gnss(1.0, 2.0, 0.0, 0.015).accept


def test_gnss_fix_outdoor_accepted_with_min_std():
    a = make(25.0, 0.0)
    a.set_gnss_mode("FIX")
    d = a.gnss(1.0, 25.01, 0.0, 0.001)
    assert d.accept and d.std == ArbiterConfig().gnss_fix_min_std


def test_gnss_float_inflated_and_single_rejected():
    a = make(25.0, 0.0)
    a.set_gnss_mode("FLOAT")
    d = a.gnss(1.0, 25.1, 0.0, 0.25)
    assert d.accept and d.std == ArbiterConfig().gnss_float_std
    a.set_gnss_mode("SINGLE")
    assert not a.gnss(2.0, 25.0, 0.0, 1.8).accept


def test_gnss_transition_scaled():
    a = make(12.0, 0.0)
    a.set_gnss_mode("FIX")
    d = a.gnss(1.0, 12.0, 0.0, 0.015)
    assert d.accept and math.isclose(d.std, 0.03 * ArbiterConfig().gnss_transition_scale)


def test_persistent_fix_outlier_eventually_forced():
    """EKF olu hesapla kaydiysa tutarli RTK FIX birkac saniye sonra kabul edilir."""
    a = make(25.0, 0.0)
    a.set_gnss_mode("FIX")
    assert not a.gnss(1.0, 27.0, 0.0, 0.015).accept
    assert not a.gnss(2.0, 27.0, 0.0, 0.015).accept
    assert a.gnss(4.1, 27.0, 0.0, 0.015).accept


def test_float_outlier_never_forced():
    a = make(25.0, 0.0)
    a.set_gnss_mode("FLOAT")
    for t in range(10):
        assert not a.gnss(float(t), 29.0, 0.0, 0.25).accept


def test_lidar_uncertain_rejected_and_outdoor_inflated():
    a = make()
    assert not a.lidar(1.0, 2.0, 0.0, 0.6, 0.05).accept
    d = a.lidar(1.0, 2.05, 0.0, 0.05, 0.02)
    assert d.accept and d.std == 0.05
    a.update_fused(25.0, 0.0, 0.0)
    d = a.lidar(2.0, 25.0, 0.0, 0.05, 0.02)
    assert d.accept and math.isclose(d.std, 0.05 * ArbiterConfig().lidar_outdoor_scale)


def test_lidar_outlier_forced_only_without_rtk():
    a = make()
    assert not a.lidar(1.0, 4.0, 0.0, 0.05, 0.02).accept
    assert not a.lidar(2.0, 4.0, 0.0, 0.05, 0.02).accept
    assert a.lidar(4.5, 4.0, 0.0, 0.05, 0.02).accept     # RTK yok: kaymis EKF'yi duzelt
    b = make(25.0, 0.0)
    b.set_gnss_mode("FIX")
    for t in range(8):
        b.gnss(float(t), 25.0, 0.0, 0.015)
        assert not b.lidar(float(t), 28.0, 0.0, 0.05, 0.02).accept   # RTK FIX haklı


def test_reseed_after_sustained_deviation_with_fix():
    a = make(25.0, 0.0)
    a.set_gnss_mode("FIX")
    fired = []
    for i in range(20):
        t = i * 0.5
        a.gnss(t, 25.0, 0.0, 0.015)
        fired.append(a.should_reseed_lidar(t, (26.0, 0.0)))
    assert fired.count(True) == 2           # 2 s sapma + 5 s bekleme: 10 s icinde iki kez
    assert not fired[0]


def test_no_reseed_without_fix():
    a = make(5.0, 0.0)
    for i in range(20):
        assert not a.should_reseed_lidar(i * 0.5, (7.0, 0.0))


def test_source_state_machine_and_speed():
    a = make(25.0, 0.0)
    a.set_gnss_mode("FIX")
    a.gnss(0.0, 25.0, 0.0, 0.015)
    a.lidar(0.0, 25.0, 0.0, 0.05, 0.02)
    assert a.tick(0.5) == (FUSED, 100.0)
    a.gnss(1.0, 25.0, 0.0, 0.015)
    assert a.tick(2.0)[0] == GNSS
    a.lidar(3.0, 25.0, 0.0, 0.05, 0.02)
    assert a.tick(3.5)[0] == LIDAR
    src, speed = a.tick(6.0)
    assert src == DEAD_RECKONING and speed == ArbiterConfig().speed_dead_reckoning
    src, speed = a.tick(40.0)
    assert src == LOST and speed == ArbiterConfig().speed_lost


def test_float_only_slows_down():
    a = make(25.0, 0.0)
    a.set_gnss_mode("FLOAT")
    a.gnss(0.0, 25.0, 0.0, 0.25)
    assert a.tick(0.5) == (GNSS, ArbiterConfig().speed_float_only)


def test_hold_keeps_fresh_sources_while_stopped():
    a = make()
    a.lidar(0.0, 2.0, 0.0, 0.05, 0.02)
    for t in [0.5 * i for i in range(1, 21)]:          # 2 Hz, 10 s
        a.hold(t)
        assert a.tick(t)[0] == LIDAR


def test_combine_speed():
    assert combine_speed(0.0, 0.0) == 0.0
    assert combine_speed(60.0, 0.0) == 60.0
    assert combine_speed(60.0, 40.0) == 40.0
    assert combine_speed(100.0, None) == 0.0


def test_odom_drift_accumulates_but_short_term_ok():
    m = OdomDrift(DriftConfig(), seed=3)
    m.reset(0.0, 0.0, 0.0, 0.0)
    dt = 0.02
    for i in range(1, 2001):                # 40 s, 0.5 m/s duz -> 20 m
        x, y, yaw, v, w = m.step(i * dt, 0.5, 0.0)
    err = math.hypot(x - 20.0, y)
    assert 0.2 < err < 3.0                  # kayar ama makul
    m2 = OdomDrift(DriftConfig(), seed=3)
    m2.reset(0.0, 0.0, 0.0, 0.0)
    for i in range(1, 51):                  # 1 s
        x, y, *_ = m2.step(i * dt, 0.5, 0.0)
    assert math.hypot(x - 0.5, y) < 0.05


def test_odom_drift_still_robot_does_not_move():
    m = OdomDrift(DriftConfig(), seed=1)
    m.reset(1.0, 2.0, 0.5, 0.0)
    for i in range(1, 500):
        x, y, yaw, *_ = m.step(i * 0.02, 0.0, 0.0)
    assert (x, y, yaw) == (1.0, 2.0, 0.5)


def test_odom_drift_holonomic_strafe_slips_sideways():
    cfg = DriftConfig(vy_scale=0.06, vy_noise=0.0, w_bias=0.0, w_noise=0.0, v_noise=0.0)
    m = OdomDrift(cfg, seed=2)
    m.reset(0.0, 0.0, 0.0, 0.0)
    for i in range(1, 501):                 # 10 s, 0.5 m/s sola kayma -> 5 m
        x, y, yaw, *_ = m.step(i * 0.02, 0.0, 0.0, 0.5)
    assert abs(y - 5.0 * 1.06) < 0.02       # yan kayma olcegi
    assert abs(x) < 1e-9 and abs(yaw) < 1e-9
    assert abs(m.vy - 0.53) < 1e-9


def test_odom_drift_holonomic_without_lateral_matches_differential():
    a, b = OdomDrift(DriftConfig(), seed=5), OdomDrift(DriftConfig(), seed=5)
    a.reset(0.0, 0.0, 0.0, 0.0)
    b.reset(0.0, 0.0, 0.0, 0.0)
    for i in range(1, 300):
        ra = a.step(i * 0.02, 0.4, 0.1)
        rb = b.step(i * 0.02, 0.4, 0.1, 0.0)   # vy = 0, vy_noise = 0 (varsayilan)
    assert ra == rb


def test_error_stats():
    s = ErrorStats()
    for e in (0.1, 0.2, 0.3):
        s.add(e, "zone:indoor")
    s.add(1.0, "zone:outdoor", None)
    out = s.summary()
    assert out["all"]["n"] == 4 and out["all"]["max"] == 1.0
    assert math.isclose(out["zone:indoor"]["rms"], math.sqrt((0.01 + 0.04 + 0.09) / 3), abs_tol=1e-3)


def test_mixed_stations_file_consistent():
    """Uretilen karma saha dosyasi: istasyonlar dogru bolgede, RTK depoda yok."""
    import os
    path = os.path.join(os.path.dirname(__file__), "..", "..", "movera_fleet_bridge", "config",
                        "mixed_stations.yaml")
    d = yaml.safe_load(open(path))
    a = Arbiter(parse_zones(d["localization_zones"]))
    st = d["stations"]
    assert a.zone_at(st["IN_1"]["x"], st["IN_1"]["y"])[0] == INDOOR
    assert a.zone_at(st["OUT_1"]["x"], st["OUT_1"]["y"])[0] == OUTDOOR
    from movera_gnss.rtk_model import RtkModel
    m = RtkModel(d["gnss_zones"], seed=1)
    assert m.zone_cap(st["IN_1"]["x"], st["IN_1"]["y"])[0] == "NONE"
    assert m.zone_cap(st["OUT_1"]["x"], st["OUT_1"]["y"])[0] == "FIX"
    assert m.zone_cap(st["OUT_2"]["x"], st["OUT_2"]["y"])[0] == "FLOAT"
