import math

import pytest

from movera_tasks.command_mux import SOURCES, ZERO, CommandMux, MuxConfig, _Input


def mux(**kw):
    m = CommandMux(MuxConfig(**kw))
    m.set_health(0.0, True)
    return m


def test_auto_passes_when_healthy():
    m = mux()
    m.command("auto", 0.0, (0.5, 0.1, 0.2))
    assert m.select(0.1) == ((0.5, 0.1, 0.2), "auto", "")


def test_stale_input_is_dropped_watchdog():
    m = mux(timeout=0.5)
    m.command("auto", 0.0, (0.5, 0.0, 0.0))
    m.set_health(0.6, True)
    assert m.select(0.6)[0] == ZERO


def test_dock_has_priority_and_ignores_localization_lock():
    m = mux()
    m.command("auto", 0.0, (0.5, 0.0, 0.0))
    m.command("dock", 0.0, (0.05, 0.0, 0.0))
    assert m.select(0.1)[1] == "dock"
    m.set_health(0.1, False, "konum kayip")
    assert m.select(0.2)[1] == "dock"


def test_localization_lock_blocks_auto():
    m = mux()
    m.set_health(0.0, False, "konum kayip")
    m.command("auto", 0.0, (0.5, 0.0, 0.0))
    cmd, src, why = m.select(0.1)
    assert cmd == ZERO and "konum kayip" in why
    assert m.autonomy_blocked(0.1) == "konum kayip"


def test_missing_health_blocks_auto_unless_not_required():
    m = CommandMux(MuxConfig(health_timeout=2.0))
    m.command("auto", 0.0, (0.5, 0.0, 0.0))
    assert m.select(0.1)[0] == ZERO
    m = CommandMux(MuxConfig(require_localization=False))
    m.command("auto", 0.0, (0.5, 0.0, 0.0))
    assert m.select(0.1)[1] == "auto"
    # saglik mesaji kesilirse kilit
    m = mux(health_timeout=2.0)
    m.command("auto", 2.5, (0.5, 0.0, 0.0))
    assert m.select(2.6)[0] == ZERO


def feed(m, source, t, cmd=(0.1, 0.0, 0.0)):
    m.set_manual(source == "teleop")
    return m.command(source, t, cmd)


# Eski test (test_estop_latches_and_clears_old_commands) estop SIRASINDA gelen komutun, estop kalkinca
# 'taze' sayilip robotu yurutmesini bekliyordu. Guvenlik gereksinimi tersidir: kilitteyken gelen komut
# hic saklanmaz ve kaldirma tek basina hareket baslatmaz (ISO 13850: reset != yeniden baslatma).
@pytest.mark.parametrize("source", SOURCES)
def test_command_during_estop_is_rejected_and_never_replayed(source):
    m = mux()
    feed(m, source, 0.0)
    m.set_estop(True)
    assert feed(m, source, 0.1) == "locked"
    assert m.select(0.12) == (ZERO, "estop", "acil durdurma")
    m.set_estop(False)
    assert m.select(0.13)[:2] == (ZERO, "restart")
    assert m.authorize_restart()[0]
    assert m.select(0.14)[0] == ZERO        # izinden once gelen hicbir komut kalmadi
    assert feed(m, source, 0.15) is None    # izinden SONRA gelen yeni komut
    assert m.select(0.16)[1] == source


@pytest.mark.parametrize("source", SOURCES)
def test_continuous_publisher_cannot_bypass_restart(source):
    m = mux()
    m.set_estop(True)
    m.set_estop(False)
    for k in range(200):                    # 10 s boyunca 20 Hz yayin
        t = k * 0.05
        m.set_health(t, True)
        assert feed(m, source, t) == "locked"
        assert m.select(t)[0] == ZERO
    assert m.rejected["locked"] == 200
    assert m.autonomy_blocked(10.0) == "yeniden baslatma izni bekleniyor"


def test_restart_during_estop_is_refused_and_not_remembered():
    m = mux()
    m.set_estop(True)
    assert not m.authorize_restart()[0]
    m.set_estop(False)
    m.command("auto", 0.1, (0.5, 0.0, 0.0))
    assert m.select(0.1)[0] == ZERO and m.restart_required


def test_new_estop_requires_new_restart():
    m = mux()
    for _ in range(2):
        m.set_estop(True)
        m.set_estop(False)
        assert m.restart_required
        m.authorize_restart()
        assert not m.restart_required


def test_manual_mode_switch_does_not_clear_lock():
    m = mux()
    m.set_estop(True)
    m.set_estop(False)
    m.set_manual(True)
    m.command("teleop", 0.1, (0.2, 0.0, 0.0))
    assert m.select(0.1)[0] == ZERO


def test_repeated_estop_false_without_estop_does_not_lock():
    m = mux()
    m.set_estop(False)                      # acilista latched False
    m.command("auto", 0.0, (0.5, 0.0, 0.0))
    assert m.select(0.1)[1] == "auto"


# ---------------------------------------------------------------------- gecersiz sayi ve saat
@pytest.mark.parametrize("source", SOURCES)
@pytest.mark.parametrize("axis", (0, 1, 2))
@pytest.mark.parametrize("bad", (math.nan, math.inf, -math.inf))
def test_non_finite_speed_stops_and_does_not_fall_back(source, axis, bad):
    m = mux()
    if source == "dock":
        m.command("auto", 0.0, (0.5, 0.0, 0.0))     # daha dusuk oncelikli gecerli komut
    feed(m, source, 0.0)
    cmd = [0.1, 0.1, 0.1]
    cmd[axis] = bad
    assert feed(m, source, 0.1, tuple(cmd)) == "invalid"
    assert m.select(0.15)[:2] == (ZERO, "fault")
    assert feed(m, source, 0.2) is None             # kaynak duzelince devam
    assert m.select(0.21)[1] == source


@pytest.mark.parametrize("bad", (math.nan, math.inf, -math.inf))
def test_non_finite_time_gives_zero(bad):
    m = mux()
    m.command("auto", 0.0, (0.5, 0.0, 0.0))
    assert m.select(bad)[:2] == (ZERO, "fault")
    assert m.command("auto", bad, (0.5, 0.0, 0.0)) == "invalid"
    assert m.select(0.1)[0] == ZERO


def test_clock_reset_drops_commands_and_health():
    m = mux()
    m.set_health(10.0, True)
    m.command("auto", 10.0, (0.5, 0.0, 0.0))
    assert m.select(10.1)[1] == "auto"
    assert m.select(0.1)[0] == ZERO and m.clock_resets == 1
    m.command("auto", 0.2, (0.5, 0.0, 0.0))
    assert m.select(0.2)[0] == ZERO                 # eski konum sagligi yeniden kullanilmaz
    m.set_health(0.3, True)
    m.command("auto", 0.3, (0.5, 0.0, 0.0))
    assert m.select(0.3)[1] == "auto"


def test_clock_reset_keeps_estop_lock():
    m = mux()
    m.set_estop(True)
    m.set_estop(False)
    m.select(10.0)
    m.select(0.1)
    assert m.restart_required


def test_future_stamp_is_not_fresh():
    m = mux()
    m.inputs["auto"] = _Input(5.0, (0.5, 0.0, 0.0))
    assert m.select(1.0)[0] == ZERO


def test_paused_sim_resume_does_not_replay_old_command():
    m = mux(wall_timeout=3.0)
    m.set_health(1.0, True, wall=100.0)
    m.command("auto", 1.0, (0.5, 0.0, 0.0), wall=100.0)
    assert m.select(1.02, wall=100.1)[1] == "auto"
    assert m.select(1.02, wall=104.0)[0] == ZERO    # ROS saati dondu, duvar saati ilerledi
    m.set_health(1.1, True, wall=104.1)
    m.command("auto", 1.1, (0.5, 0.0, 0.0), wall=104.1)
    assert m.select(1.12, wall=104.2)[1] == "auto"  # devam: yeni komutla


def test_output_stays_within_robot_limits():
    m = mux(max_linear_x=1.0, max_linear_y=0.6, max_angular=0.6)
    m.command("auto", 0.0, (4.0, 1.2, -9.0))
    vx, vy, wz = m.select(0.0)[0]
    assert math.isclose(vx, 1.0) and math.isclose(vy, 0.3) and wz == -0.6     # yon korunur
    m.command("auto", 0.0, (1e308, 1e308, 1e308))
    assert all(math.isfinite(v) for v in m.select(0.0)[0])


def test_health_must_be_boolean_true():
    m = mux()
    m.set_health(0.0, "false")
    m.command("auto", 0.0, (0.5, 0.0, 0.0))
    assert m.select(0.0)[0] == ZERO


def test_manual_mode_teleop_only_with_limits_and_deadman():
    m = mux(teleop_max_linear=0.4, teleop_max_angular=0.5, teleop_timeout=0.3)
    m.set_manual(True)
    m.command("auto", 0.0, (1.0, 0.0, 0.0))
    assert m.select(0.1)[0] == ZERO
    m.command("teleop", 0.1, (1.0, 1.0, 2.0))
    cmd, src, _ = m.select(0.2)
    assert src == "teleop"
    assert math.isclose(math.hypot(cmd[0], cmd[1]), 0.4) and cmd[2] == 0.5
    assert m.select(0.5)[0] == ZERO        # deadman: komut kesildi
    assert m.autonomy_blocked(0.5) == "manuel mod"
    # manuel modda konum kilidi elle surusu engellemez (operator kurtarir)
    m.set_health(0.5, False, "konum kayip")
    m.command("teleop", 0.5, (0.2, 0.0, 0.0))
    assert m.select(0.6)[1] == "teleop"
    m.set_manual(False)
    m.command("teleop", 0.6, (0.2, 0.0, 0.0))
    assert m.select(0.7)[1] == "none"
