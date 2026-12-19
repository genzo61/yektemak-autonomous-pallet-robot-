import math

from movera_tasks.approach import (
    ApproachConfig, BatteryConfig, approach_step, battery_decision, target_in_robot)


def simulate(start, target, cfg=ApproachConfig(), dt=0.05, steps=2000):
    """Mukemmel mecanum: govde hizlari dogrudan uygulanir."""
    x, y, yaw = start
    for _ in range(steps):
        vx, vy, wz, done = approach_step(*target_in_robot((x, y, yaw), target), cfg)
        if done:
            return (x, y, yaw), True
        c, s = math.cos(yaw), math.sin(yaw)
        x += (c * vx - s * vy) * dt
        y += (s * vx + c * vy) * dt
        yaw += wz * dt
    return (x, y, yaw), False


def test_target_in_robot():
    ex, ey, eyaw = target_in_robot((1.0, 1.0, math.pi / 2), (1.0, 2.0, math.pi))
    assert math.isclose(ex, 1.0, abs_tol=1e-9) and math.isclose(ey, 0.0, abs_tol=1e-9)
    assert math.isclose(eyaw, math.pi / 2)


def test_converges_within_tolerance():
    cfg = ApproachConfig()
    target = (5.0, -2.0, 0.3)
    for start in [(5.08, -1.95, 0.25), (4.9, -2.1, 0.4), (5.0, -2.0, 0.2)]:
        (x, y, yaw), done = simulate(start, target, cfg)
        assert done
        assert math.hypot(x - target[0], y - target[1]) <= cfg.pos_tol + 1e-6
        assert abs(yaw - target[2]) <= cfg.yaw_tol + 1e-6


def test_speed_limits_and_min_speed():
    cfg = ApproachConfig(max_v=0.1, max_w=0.2, min_v=0.012)
    vx, vy, wz, done = approach_step(1.0, 1.0, 1.0, cfg)
    assert not done
    assert math.isclose(math.hypot(vx, vy), 0.1) and wz == 0.2
    vx, vy, _, _ = approach_step(0.02, 0.0, 0.0, cfg)
    assert vx >= 0.012


def test_done_at_target():
    assert approach_step(0.005, 0.005, 0.001)[3]


def test_battery_decision():
    cfg = BatteryConfig(critical=15, resume=40)
    assert battery_decision(50, False, False, False, cfg) == "ok"
    assert battery_decision(14, False, False, False, cfg) == "refuse"
    assert battery_decision(14, True, False, False, cfg) == "abort"
    assert battery_decision(10, True, True, False, cfg) == "finish"
    # kritikten sonra resume'a kadar gorev yok
    assert battery_decision(30, False, False, True, cfg) == "refuse"
    assert battery_decision(41, False, False, True, cfg) == "ok"
