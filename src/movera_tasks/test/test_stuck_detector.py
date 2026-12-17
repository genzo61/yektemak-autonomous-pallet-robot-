import math

from movera_tasks.stuck_detector import StuckConfig, StuckDetector, blocked_point, path_direction


def test_stuck_when_no_progress_then_cooldown():
    d = StuckDetector(StuckConfig(stuck_time=8.0, min_progress=0.15, cooldown=12.0))
    p = (5.0, 2.0, 0.0)
    assert not d.update(0.0, p, True)
    assert not d.update(7.9, (5.05, 2.0, 0.0), True)      # 5 cm: ilerleme sayilmaz
    assert d.update(8.1, (5.05, 2.0, 0.0), True)
    assert not d.update(17.0, p, True)                     # cooldown
    assert d.update(20.5, p, True)


def test_progress_or_rotation_resets():
    d = StuckDetector(StuckConfig(stuck_time=8.0))
    d.update(0.0, (0.0, 0.0, 0.0), True)
    d.update(5.0, (0.3, 0.0, 0.0), True)                   # ilerledi
    assert not d.update(10.0, (0.3, 0.0, 0.0), True)
    d.update(12.0, (0.3, 0.0, 0.5), True)                  # dondu
    assert not d.update(17.0, (0.3, 0.0, 0.5), True)


def test_inactive_resets():
    d = StuckDetector(StuckConfig(stuck_time=8.0))
    d.update(0.0, (0.0, 0.0, 0.0), True)
    d.update(4.0, (0.0, 0.0, 0.0), False)                  # guvenlik durdurdu / kilit
    d.update(5.0, (0.0, 0.0, 0.0), True)
    assert not d.update(12.0, (0.0, 0.0, 0.0), True)
    assert d.update(13.1, (0.0, 0.0, 0.0), True)


def test_path_direction():
    path = [(float(i) * 0.1, 0.0) for i in range(60)]
    assert math.isclose(path_direction((0.0, 0.0, 0.0), path), 0.0, abs_tol=1e-9)
    # robot kuzeye bakiyor, yol doguya: yon -90 derece (sag)
    assert math.isclose(path_direction((0.0, 0.0, math.pi / 2), path), -math.pi / 2, abs_tol=1e-9)
    assert path_direction((5.9, 0.0, 0.0), path) is None   # hedefte
    assert path_direction((0.0, 0.0, 0.0), []) is None


def test_blocked_point_front_and_side():
    x, y = blocked_point((10.0, 5.0, 0.0), 0.0, 1.2, 0.7, radius=0.5, gap=0.05)
    assert math.isclose(x, 10.0 + 1.2 + 0.55) and math.isclose(y, 5.0)
    x, y = blocked_point((0.0, 0.0, math.pi / 2), math.pi / 2, 1.2, 0.7, radius=0.5, gap=0.0)
    assert math.isclose(x, -1.2, abs_tol=1e-9) and math.isclose(y, 0.0, abs_tol=1e-9)
