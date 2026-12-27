"""Yeniden baslatma izni kapisi: acil durdurma kalkinca hareket kendiliginden baslamaz."""

from movera_tasks.motion_gate import HARD_LOCKS, RestartGate


def test_release_keeps_lock_until_authorized():
    g = RestartGate()
    assert not g.locked
    g.set_estop(True)
    g.set_estop(False)
    assert g.locked and g.restart_required and g.reason in HARD_LOCKS
    assert g.authorize()[0] and not g.locked


def test_authorize_refused_and_not_remembered_during_estop():
    g = RestartGate()
    g.set_estop(True)
    assert not g.authorize()[0]
    g.set_estop(False)
    assert g.locked


def test_initial_false_message_does_not_lock():
    g = RestartGate()
    g.set_estop(False)            # filonun acilistaki latched mesaji
    assert not g.locked
