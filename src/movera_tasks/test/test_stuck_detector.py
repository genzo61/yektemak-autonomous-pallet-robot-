import math

from movera_tasks.stuck_detector import (RadiusEscalator, StuckConfig, StuckDetector, blocked_point,
                                        escape_clear, motion_direction, path_direction, rect_distance)


def feed(d, t0, t1, pose, active, step=0.25):
    out = False
    t = t0
    while t <= t1 + 1e-9:
        out = d.update(t, pose, active) or out
        t += step
    return out


def test_stuck_when_no_progress_then_cooldown():
    d = StuckDetector(StuckConfig(stuck_time=8.0, min_progress=0.15, cooldown=12.0))
    p = (5.0, 2.0, 0.0)
    assert not feed(d, 0.0, 7.5, (5.05, 2.0, 0.0), True)   # 5 cm: ilerleme sayilmaz
    assert feed(d, 7.75, 8.25, (5.05, 2.0, 0.0), True)
    assert not feed(d, 8.5, 16.0, p, True)                 # cooldown
    assert feed(d, 16.25, 22.0, p, True)


def test_progress_or_rotation_resets():
    d = StuckDetector(StuckConfig(stuck_time=8.0))
    feed(d, 0.0, 5.0, (0.0, 0.0, 0.0), True)
    feed(d, 5.25, 5.25, (0.3, 0.0, 0.0), True)             # ilerledi
    assert not feed(d, 5.5, 12.0, (0.3, 0.0, 0.0), True)
    feed(d, 12.25, 12.25, (0.3, 0.0, 0.5), True)           # dondu
    assert not feed(d, 12.5, 19.0, (0.3, 0.0, 0.5), True)


def test_only_active_time_counts_and_long_idle_resets():
    d = StuckDetector(StuckConfig(stuck_time=8.0, reset_idle=10.0))
    p = (0.0, 0.0, 0.0)
    feed(d, 0.0, 5.0, p, True)
    assert not feed(d, 5.25, 9.0, p, False)                # kurtarma beklemesi: sayac durur
    assert not feed(d, 9.25, 11.0, p, True)                # toplam etkin ~6.75 s
    assert feed(d, 11.25, 13.0, p, True)                   # toplam 8 s
    d = StuckDetector(StuckConfig(stuck_time=8.0, reset_idle=10.0))
    feed(d, 0.0, 6.0, p, True)
    feed(d, 6.25, 17.0, p, False)                          # uzun bekleme (yaya): sifirla
    assert not feed(d, 17.25, 24.0, p, True)


def test_path_direction():
    path = [(float(i) * 0.1, 0.0) for i in range(60)]
    assert math.isclose(path_direction((0.0, 0.0, 0.0), path), 0.0, abs_tol=1e-9)
    # robot kuzeye bakiyor, yol doguya: yon -90 derece (sag)
    assert math.isclose(path_direction((0.0, 0.0, math.pi / 2), path), -math.pi / 2, abs_tol=1e-9)
    assert path_direction((5.9, 0.0, 0.0), path) is None   # hedefte
    assert path_direction((0.0, 0.0, 0.0), []) is None


def test_blocked_point_front_and_side():
    x, y = blocked_point((10.0, 5.0, 0.0), 0.0, 1.2, 0.7, radius=0.5, gap=0.05)
    assert math.isclose(x, 10.0 + 1.2 + 0.55, abs_tol=1e-9) and math.isclose(y, 5.0)
    x, y = blocked_point((0.0, 0.0, math.pi / 2), math.pi / 2, 1.2, 0.7, radius=0.5, gap=0.0)
    assert math.isclose(x, -1.2, abs_tol=1e-9) and math.isclose(y, 0.0, abs_tol=1e-6)


def test_blocked_disc_clears_corners():
    # capraz yonde (kose yakininda) da daire govdeye degmemeli
    for deg in (0, 15, 30, 45, 60, 90, 135, -30):
        d = math.radians(deg)
        x, y = blocked_point((0.0, 0.0, 0.0), d, 1.3, 0.8, radius=0.6, gap=0.1)
        assert rect_distance(x, y, 1.3, 0.8) >= 0.7 - 1e-6
        assert rect_distance(x, y, 1.3, 0.8) <= 0.7 + 1e-3     # gereksiz uzak degil


def test_motion_direction():
    assert math.isclose(motion_direction(0.02, 0.0), 0.0)
    assert math.isclose(motion_direction(0.0, -0.05), -math.pi / 2)
    assert motion_direction(0.001, 0.001) is None


def test_radius_grows_at_same_place():
    e = RadiusEscalator(base=0.6, step=0.3, max_radius=1.5, near=0.5)   # varsayilan tavan 1.2
    assert e.next((10.0, 0.0, 0.0)) == 0.6
    assert math.isclose(e.next((10.1, 0.0, 0.0)), 0.9)
    assert math.isclose(e.next((10.2, 0.1, 0.0)), 1.2)
    assert math.isclose(e.next((10.2, 0.1, 0.0)), 1.5)
    assert math.isclose(e.next((10.2, 0.1, 0.0)), 1.5)     # tavan
    assert e.next((14.0, 0.0, 0.0)) == 0.6                   # baska yer: bastan


def test_escape_clear():
    # arkada 2 m bos, 1.6 m'de duvar
    wall = [(-1.6, y / 10.0) for y in range(-10, 11)]
    assert not escape_clear(wall, math.pi, 0.4, 1.3, 0.8, margin=0.3)     # 1.3+0.7+0.05 > 1.6
    assert escape_clear(wall, math.pi, 0.2, 1.3, 0.8, margin=0.0)
    assert escape_clear(wall, 0.0, 0.4, 1.3, 0.8)                          # ileri: duvar arkada
    assert escape_clear([], math.pi, 0.4, 1.3, 0.8)
    assert escape_clear([(0.5, 0.0)], math.pi, 0.4, 1.3, 0.8)             # govde icindeki nokta sayilmaz
    # yana kacis: sol tarafta 1.2 m'de direk
    assert not escape_clear([(0.0, 1.2)], math.pi / 2, 0.4, 1.3, 0.8)
