import math

import pytest

from mesa.calibration import Calibration
from mesa.posture_classifier import (L_ANKLE, L_HIP, L_KNEE, L_SHOULDER, R_ANKLE, R_HIP, R_KNEE,
                                     R_SHOULDER, Landmark, Observation, Posture,
                                     PostureClassifier, PostureStateMachine,
                                     extract_observation)

# Calibração típica: em pé y=0.30, sentado y=0.60 -> limiar 0.45, histerese 15% => faixa 0.405..0.495
CAL = Calibration(sitting_y=0.60, standing_y=0.30)


def make(cal=CAL, h=0.15):
    return PostureClassifier(Calibration(cal.sitting_y, cal.standing_y), hysteresis=h)


def obs(y=None, knee=None):
    return Observation(person=True, shoulder_y=y, knee_angle=knee)


ABSENT = Observation(person=False)


# ---------------------------------------------------------------------------
# Calibração
# ---------------------------------------------------------------------------

class TestCalibration:
    def test_threshold_is_midpoint(self):
        assert CAL.threshold() == pytest.approx(0.45)

    def test_incomplete(self):
        assert not Calibration(sitting_y=0.6).is_complete()
        assert Calibration().threshold() is None

    def test_min_gap(self):
        assert not Calibration(0.50, 0.49).is_complete(min_gap=0.03)
        assert Calibration(0.60, 0.30).is_complete(min_gap=0.03)

    def test_save_load_roundtrip(self, tmp_path):
        p = tmp_path / "cal.json"
        CAL.save(p)
        loaded = Calibration.load(p)
        assert loaded == CAL

    def test_load_missing_file(self, tmp_path):
        assert Calibration.load(tmp_path / "nao_existe.json") == Calibration()

    def test_load_corrupted_file(self, tmp_path):
        p = tmp_path / "cal.json"
        p.write_text("{isso nao e json", encoding="utf-8")
        assert Calibration.load(p) == Calibration()


# ---------------------------------------------------------------------------
# Classificação por frame
# ---------------------------------------------------------------------------

class TestClassifier:
    def test_clear_standing_and_sitting(self):
        c = make()
        assert c.classify(obs(0.30)) == Posture.STANDING
        assert c.classify(obs(0.60)) == Posture.SITTING

    def test_absent(self):
        assert make().classify(ABSENT) == Posture.ABSENT

    def test_dead_zone_without_history_is_unknown(self):
        assert make().classify(obs(0.45)) == Posture.UNKNOWN

    def test_hysteresis_keeps_previous_state(self):
        c = make()
        assert c.classify(obs(0.60)) == Posture.SITTING
        # passou do limiar (0.45) mas não da margem (0.405): continua sentado
        assert c.classify(obs(0.42)) == Posture.SITTING
        assert c.classify(obs(0.40)) == Posture.STANDING
        # voltou para perto do limiar: continua em pé
        assert c.classify(obs(0.48)) == Posture.STANDING
        assert c.classify(obs(0.50)) == Posture.SITTING

    def test_zero_hysteresis_uses_pure_threshold(self):
        c = make(h=0.0)
        assert c.classify(obs(0.449)) == Posture.STANDING
        assert c.classify(obs(0.451)) == Posture.SITTING

    def test_inverted_calibration_still_works(self):
        # câmera de cabeça para baixo / calibração trocada: a lógica é relativa às duas medidas
        c = make(Calibration(sitting_y=0.30, standing_y=0.60))
        assert c.classify(obs(0.60)) == Posture.STANDING
        assert c.classify(obs(0.30)) == Posture.SITTING

    def test_band_for_overlay(self):
        lo, thr, hi = make().band()
        assert (lo, thr, hi) == pytest.approx((0.405, 0.45, 0.495))
        assert make(Calibration()).band() is None

    def test_invalid_hysteresis(self):
        with pytest.raises(ValueError):
            PostureClassifier(CAL, hysteresis=0.5)

    # --- joelho (auxiliar) ---

    def test_knee_used_without_calibration(self):
        c = make(Calibration())
        assert c.classify(obs(0.5, knee=90)) == Posture.SITTING
        assert c.classify(obs(0.5, knee=175)) == Posture.STANDING
        assert c.classify(obs(0.5, knee=145)) == Posture.UNKNOWN

    def test_knee_used_when_shoulder_not_visible(self):
        assert make().classify(obs(None, knee=95)) == Posture.SITTING

    def test_knee_decides_inside_dead_zone(self):
        c = make()
        assert c.classify(obs(0.60)) == Posture.SITTING
        assert c.classify(obs(0.44, knee=175)) == Posture.STANDING

    def test_shoulder_wins_outside_dead_zone(self):
        c = make()
        # ombro claramente em pé, joelho dizendo sentado (ex.: detecção ruim): ombro manda
        assert c.classify(obs(0.30, knee=90)) == Posture.STANDING

    def test_nothing_usable_is_unknown(self):
        assert make(Calibration()).classify(obs(0.5)) == Posture.UNKNOWN

    def test_brief_absence_keeps_hysteresis_memory(self):
        c = make()
        c.classify(obs(0.60))
        c.classify(ABSENT)
        assert c.classify(obs(0.44)) == Posture.SITTING


# ---------------------------------------------------------------------------
# Extração a partir dos landmarks
# ---------------------------------------------------------------------------

def landmarks(shoulder_y=0.3, shoulder_vis=0.9, legs=None, leg_vis=0.9):
    lms = [Landmark(0.5, 0.5, 0.0) for _ in range(33)]
    lms[L_SHOULDER] = Landmark(0.45, shoulder_y, shoulder_vis)
    lms[R_SHOULDER] = Landmark(0.55, shoulder_y, shoulder_vis)
    if legs:
        hip, knee, ankle = legs
        for (h, k, a) in ((L_HIP, L_KNEE, L_ANKLE), (R_HIP, R_KNEE, R_ANKLE)):
            lms[h] = Landmark(*hip, leg_vis)
            lms[k] = Landmark(*knee, leg_vis)
            lms[a] = Landmark(*ankle, leg_vis)
    return lms


class TestExtraction:
    def test_no_person(self):
        assert extract_observation(None) == Observation(person=False)

    def test_shoulder_mean(self):
        lms = landmarks(0.3)
        lms[R_SHOULDER] = Landmark(0.55, 0.4, 0.9)
        o = extract_observation(lms)
        assert o.person and o.shoulder_y == pytest.approx(0.35)

    def test_low_visibility_shoulder_ignored(self):
        o = extract_observation(landmarks(0.3, shoulder_vis=0.2))
        assert o.person and o.shoulder_y is None

    def test_knee_straight(self):
        o = extract_observation(landmarks(legs=((0.5, 0.5), (0.5, 0.7), (0.5, 0.9))), aspect=1.0)
        assert o.knee_angle == pytest.approx(180.0)

    def test_knee_right_angle_with_aspect(self):
        o = extract_observation(landmarks(legs=((0.3, 0.7), (0.5, 0.7), (0.5, 0.9))), aspect=1.0)
        assert o.knee_angle == pytest.approx(90.0)

    def test_knee_needs_confidence(self):
        o = extract_observation(landmarks(legs=((0.5, 0.5), (0.5, 0.7), (0.5, 0.9)), leg_vis=0.5),
                                knee_min_visibility=0.7)
        assert o.knee_angle is None


# ---------------------------------------------------------------------------
# Máquina de estados (estabilidade e ausência)
# ---------------------------------------------------------------------------

def run(machine, posture, t0, t1, dt=0.1):
    """Alimenta a mesma postura de t0 até t1 (inclusive) e devolve as mudanças."""
    changes = []
    n = int(round((t1 - t0) / dt))
    for i in range(n + 1):
        t = round(t0 + i * dt, 6)
        r = machine.update(posture, t)
        if r:
            changes.append((t, r))
    return changes


class TestStateMachine:
    def test_starts_off(self):
        assert PostureStateMachine().state == "OFF"

    def test_standing_confirms_after_stable_time(self):
        m = PostureStateMachine(stable_seconds=3, now=0)
        changes = run(m, Posture.STANDING, 0, 5)
        assert changes == [(3.0, "ON")]
        assert m.state == "ON"

    def test_sitting_back(self):
        m = PostureStateMachine(stable_seconds=3, now=0)
        run(m, Posture.STANDING, 0, 4)
        changes = run(m, Posture.SITTING, 10, 15)
        assert changes == [(13.0, "OFF")]

    def test_flicker_never_changes_state(self):
        m = PostureStateMachine(stable_seconds=3, now=0)
        t = 0.0
        for _ in range(50):           # alterna a cada 1 s por 50 s
            assert run(m, Posture.STANDING, t, t + 0.9) == []
            assert run(m, Posture.SITTING, t + 1.0, t + 1.9) == []
            t += 2.0
        assert m.state == "OFF"

    def test_interrupted_transition_restarts_timer(self):
        m = PostureStateMachine(stable_seconds=3, now=0)
        run(m, Posture.STANDING, 0, 2.5)
        m.update(Posture.SITTING, 2.6)       # volta a sentar por um instante
        changes = run(m, Posture.STANDING, 2.7, 6.0)
        assert changes == [(5.7, "ON")]

    def test_progress(self):
        m = PostureStateMachine(stable_seconds=3, now=0)
        m.update(Posture.STANDING, 0)
        m.update(Posture.STANDING, 1.5)
        assert m.progress() == pytest.approx(0.5)
        assert m.candidate == "ON"

    def test_unknown_cancels_transition(self):
        m = PostureStateMachine(stable_seconds=3, now=0)
        run(m, Posture.STANDING, 0, 2)
        m.update(Posture.UNKNOWN, 2.1)
        assert m.candidate is None
        assert run(m, Posture.STANDING, 2.2, 5.0) == []   # recomeçou a contagem em 2.2
        assert m.update(Posture.STANDING, 5.2) == "ON"

    def test_absence_turns_off_after_timeout(self):
        m = PostureStateMachine(stable_seconds=3, no_person_seconds=5, now=0)
        run(m, Posture.STANDING, 0, 4)
        assert m.state == "ON"
        changes = run(m, Posture.ABSENT, 4.1, 12)
        assert changes == [(9.0, "OFF")]     # visto pela última vez em 4.0

    def test_short_absence_keeps_state(self):
        m = PostureStateMachine(stable_seconds=3, no_person_seconds=5, now=0)
        run(m, Posture.STANDING, 0, 4)
        assert run(m, Posture.ABSENT, 4.1, 8.5) == []
        m.update(Posture.STANDING, 8.6)
        assert m.state == "ON"
        assert run(m, Posture.ABSENT, 8.7, 13.5) == []   # o relógio da ausência reiniciou

    def test_absent_for(self):
        m = PostureStateMachine(now=0)
        m.update(Posture.SITTING, 1.0)
        m.update(Posture.ABSENT, 3.5)
        assert m.absent_for() == pytest.approx(2.5)

    def test_no_one_at_startup_stays_off(self):
        m = PostureStateMachine(now=0)
        assert run(m, Posture.ABSENT, 0, 10) == []
        assert m.state == "OFF"


# ---------------------------------------------------------------------------
# Integração: classificador + máquina de estados com uma sequência de alturas
# ---------------------------------------------------------------------------

def test_end_to_end_with_noise():
    c = make()
    m = PostureStateMachine(stable_seconds=3, no_person_seconds=5, now=0)
    states = []
    t = 0.0
    # sentado com ruído ±0.04 em torno de 0.60 por 5 s
    for i in range(50):
        y = 0.60 + 0.04 * math.sin(i)
        m.update(c.classify(obs(y)), t); t += 0.1
    states.append(m.state)
    # em pé com ruído (passa às vezes perto do limiar, mas dentro da faixa de histerese)
    for i in range(50):
        y = 0.33 + 0.06 * math.sin(i * 1.7)
        m.update(c.classify(obs(y)), t); t += 0.1
    states.append(m.state)
    # sai do quadro
    for _ in range(60):
        m.update(c.classify(ABSENT), t); t += 0.1
    states.append(m.state)
    assert states == ["OFF", "ON", "OFF"]
