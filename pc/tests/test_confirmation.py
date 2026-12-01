from mesa.confirmation import ConfirmationGate, Event
from mesa.posture_classifier import Posture, PostureStateMachine


def kinds(events):
    return [(e.kind, e.target) for e in events]


def test_change_waits_for_open_palm():
    g = ConfirmationGate(hold_seconds=0.8, reminder_seconds=0)
    assert kinds(g.update("ON", False, 0.0)) == [("prompt", "ON")]
    for t in range(1, 100):            # sem gesto: espera indefinidamente
        assert g.update("ON", False, float(t)) == []
    assert g.confirmed == "OFF" and g.pending == "ON"


def test_open_palm_held_confirms():
    g = ConfirmationGate(hold_seconds=0.8, reminder_seconds=0)
    g.update("ON", False, 0.0)
    assert g.update("ON", True, 1.0) == []
    assert g.hold_progress() == 0.0
    assert g.update("ON", True, 1.4) == []
    assert abs(g.hold_progress() - 0.5) < 1e-9
    assert kinds(g.update("ON", True, 1.8)) == [("confirmed", "ON")]
    assert g.confirmed == "ON" and g.pending is None


def test_palm_must_be_held_continuously():
    g = ConfirmationGate(hold_seconds=0.8, reminder_seconds=0)
    g.update("ON", False, 0.0)
    g.update("ON", True, 1.0)
    g.update("ON", True, 1.5)
    g.update("ON", False, 1.6)          # fechou a mão: zera
    assert g.update("ON", True, 1.7) == []
    assert g.update("ON", True, 2.4) == []
    assert kinds(g.update("ON", True, 2.5)) == [("confirmed", "ON")]


def test_palm_already_open_at_prompt_does_not_confirm_instantly():
    g = ConfirmationGate(hold_seconds=0.8, reminder_seconds=0)
    assert kinds(g.update("ON", True, 0.0)) == [("prompt", "ON")]
    assert g.update("ON", True, 0.5) == []
    assert kinds(g.update("ON", True, 1.3)) == [("confirmed", "ON")]


def test_going_back_cancels():
    g = ConfirmationGate(reminder_seconds=0)
    g.update("ON", False, 0.0)
    assert kinds(g.update("OFF", False, 5.0)) == [("cancelled", "ON")]
    assert g.pending is None and g.confirmed == "OFF"


def test_both_directions_need_confirmation():
    g = ConfirmationGate(hold_seconds=0.5, reminder_seconds=0)
    g.update("ON", False, 0)
    g.update("ON", True, 1)
    g.update("ON", True, 1.5)
    assert g.confirmed == "ON"
    assert kinds(g.update("OFF", False, 10)) == [("prompt", "OFF")]
    assert g.confirmed == "ON"
    g.update("OFF", True, 11)
    assert kinds(g.update("OFF", True, 11.5)) == [("confirmed", "OFF")]


def test_force_skips_confirmation():
    g = ConfirmationGate(reminder_seconds=0)
    g.update("ON", False, 0)
    g.update("ON", True, 1)
    g.update("ON", True, 2)
    assert g.confirmed == "ON"
    assert kinds(g.update("OFF", False, 3, force=True)) == [("forced", "OFF")]
    assert g.confirmed == "OFF" and g.pending is None


def test_force_cancels_pending_request():
    g = ConfirmationGate(reminder_seconds=0)
    g.update("ON", False, 0)            # pediu para subir e foi embora
    assert g.update("OFF", False, 9, force=True) == []
    assert g.pending is None and g.confirmed == "OFF"


def test_reminder():
    g = ConfirmationGate(reminder_seconds=20)
    g.update("ON", False, 0)
    assert g.update("ON", False, 19.9) == []
    assert kinds(g.update("ON", False, 20.0)) == [("reminder", "ON")]
    assert g.update("ON", False, 30) == []
    assert kinds(g.update("ON", False, 40.0)) == [("reminder", "ON")]


def test_disabled_passes_through():
    g = ConfirmationGate(enabled=False)
    assert kinds(g.update("ON", False, 0)) == [("forced", "ON")]
    assert g.confirmed == "ON"


def test_reset_to():
    g = ConfirmationGate()
    g.update("ON", False, 0)
    g.reset_to("ON")
    assert g.confirmed == "ON" and g.pending is None


def test_with_state_machine_absence_forces_off():
    """Em pé confirmado, a pessoa sai do quadro: OFF automático sem gesto."""
    m = PostureStateMachine(stable_seconds=3, no_person_seconds=5, now=0)
    g = ConfirmationGate(hold_seconds=0.5, reminder_seconds=0)
    t = 0.0
    events = []
    while t < 4.5:                                     # fica em pé
        m.update(Posture.STANDING, t)
        events += g.update(m.state, t > 3.5, t, force=m.absence_expired())
        t = round(t + 0.1, 3)
    assert g.confirmed == "ON"
    while t < 12:                                      # sai do quadro
        m.update(Posture.ABSENT, t)
        events += g.update(m.state, False, t, force=m.absence_expired())
        t = round(t + 0.1, 3)
    assert g.confirmed == "OFF"
    assert kinds(events) == [("prompt", "ON"), ("confirmed", "ON"), ("forced", "OFF")]
