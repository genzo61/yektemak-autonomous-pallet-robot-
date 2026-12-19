import math

from movera_tasks.command_mux import ZERO, CommandMux, MuxConfig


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


def test_estop_latches_and_clears_old_commands():
    m = mux()
    m.command("dock", 0.0, (0.1, 0.0, 0.0))
    m.set_estop(True)
    m.command("dock", 0.1, (0.1, 0.0, 0.0))
    assert m.select(0.2) == (ZERO, "estop", "acil durdurma")
    m.set_estop(False)
    assert m.select(0.2)[1] == "dock"   # estop sonrasi gelen taze komut
    m.set_estop(True)
    m.set_estop(False)
    assert m.select(0.25)[0] == ZERO    # estop oncesi komutlar silindi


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
