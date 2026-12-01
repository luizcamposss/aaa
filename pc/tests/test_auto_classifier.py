import math

import pytest

from mesa.auto_classifier import AutoPostureClassifier
from mesa.posture_classifier import Observation, Posture, PostureStateMachine

W = 0.30  # largura dos ombros (em alturas de imagem) de uma pessoa a ~70 cm da câmera


def obs(y, w=W, knee=None):
    return Observation(person=True, shoulder_y=y, shoulder_width=w, knee_angle=knee)


ABSENT = Observation(person=False)


def feed(c, y, t0, t1, dt=0.1, w=W, jitter=0.0):
    """Alimenta a mesma altura (com ruído opcional) e devolve a última postura."""
    p = None
    n = int(round((t1 - t0) / dt))
    for i in range(n + 1):
        t = round(t0 + i * dt, 6)
        p = c.classify(obs(y + jitter * math.sin(i * 1.3), w), t)
    return p


def learned(y=0.70, t_end=2.5):
    c = AutoPostureClassifier()
    feed(c, y, 0, t_end)
    assert c.calibrated
    return c


class TestLearning:
    def test_learns_seated_baseline_automatically(self):
        c = AutoPostureClassifier(learn_seconds=2.0)
        assert c.learning_progress() == 0.0
        assert feed(c, 0.70, 0, 1.0) == Posture.UNKNOWN
        assert 0.4 < c.learning_progress() < 0.6
        assert feed(c, 0.70, 1.1, 2.1) == Posture.SITTING
        assert c.baseline_y == pytest.approx(0.70)
        assert c.baseline_scale == pytest.approx(W)
        assert c.learning_progress() is None

    def test_just_learned_flag_is_one_shot(self):
        c = AutoPostureClassifier(learn_seconds=1.0)
        flags = []
        for i in range(30):
            c.classify(obs(0.7), i * 0.1)
            flags.append(c.just_learned)
        assert flags.count(True) == 1

    def test_moving_restarts_learning(self):
        c = AutoPostureClassifier(learn_seconds=2.0)
        feed(c, 0.70, 0, 1.5)
        c.classify(obs(0.55), 1.6)                 # mexeu muito (0.15 > 0.15*0.30)
        feed(c, 0.55, 1.7, 3.0)
        assert not c.calibrated
        feed(c, 0.55, 3.1, 3.8)
        assert c.calibrated and c.baseline_y == pytest.approx(0.55)

    def test_small_noise_does_not_block_learning(self):
        c = AutoPostureClassifier(learn_seconds=2.0)
        feed(c, 0.70, 0, 2.5, jitter=0.01)
        assert c.calibrated

    def test_does_not_learn_from_out_of_frame_shoulders(self):
        c = AutoPostureClassifier(learn_seconds=1.0)
        feed(c, -0.05, 0, 3.0)
        assert not c.calibrated

    def test_knee_decides_while_learning(self):
        c = AutoPostureClassifier()
        assert c.classify(obs(0.7, knee=90), 0) == Posture.SITTING


class TestClassification:
    def test_standing_and_sitting(self):
        c = learned(0.70)
        # em pé: ombros sobem ~1 largura de ombro (0.30) -> y = 0.40
        assert c.classify(obs(0.40), 3.0) == Posture.STANDING
        assert c.classify(obs(0.70), 3.1) == Posture.SITTING

    def test_independent_of_camera_distance(self):
        # câmera longe: tudo menor (largura 0.15); subida de 1 largura = 0.15
        c = AutoPostureClassifier()
        feed(c, 0.60, 0, 2.5, w=0.15)
        assert c.classify(obs(0.45, w=0.15), 3.0) == Posture.STANDING
        # a mesma subida absoluta (0.15) para alguém perto (0.40) é só 0.37 largura: sentado
        c2 = AutoPostureClassifier()
        feed(c2, 0.80, 0, 2.5, w=0.40)
        assert c2.classify(obs(0.65, w=0.40), 3.0) == Posture.SITTING

    def test_shoulders_out_of_top_of_frame_means_standing(self):
        c = learned(0.30)  # câmera baixa: sentado já com ombros altos na imagem
        assert c.classify(obs(-0.05), 3.0) == Posture.STANDING

    def test_hysteresis_dead_band(self):
        c = learned(0.70)
        assert c.classify(obs(0.70 - 0.55 * W), 3.0) == Posture.SITTING  # 0.55: faixa morta, mantém
        assert c.classify(obs(0.70 - 0.75 * W), 3.1) == Posture.STANDING
        assert c.classify(obs(0.70 - 0.55 * W), 3.2) == Posture.STANDING  # faixa morta, mantém
        assert c.classify(obs(0.70 - 0.35 * W), 3.3) == Posture.SITTING

    def test_sitting_up_straight_or_leaning_is_still_sitting(self):
        c = learned(0.70)
        assert c.classify(obs(0.70 - 0.3 * W), 3.0) == Posture.SITTING   # endireitou a coluna
        assert c.classify(obs(0.70 + 0.5 * W), 3.1) == Posture.SITTING   # debruçou na mesa

    def test_knee_breaks_tie_in_dead_band(self):
        c = learned(0.70)
        assert c.classify(obs(0.70 - 0.55 * W, knee=175), 3.0) == Posture.STANDING

    def test_no_shoulders_uses_knee(self):
        c = learned()
        o = Observation(person=True, shoulder_y=None, knee_angle=95)
        assert c.classify(o, 3.0) == Posture.SITTING


class TestSelfCorrection:
    def test_arrived_standing_then_sat_relearns(self):
        c = AutoPostureClassifier(relearn_seconds=5.0)
        feed(c, 0.40, 0, 2.5)                       # aprendeu EM PÉ como se fosse sentado
        assert c.baseline_y == pytest.approx(0.40)
        # sentou: ombros 1 largura abaixo da base
        assert feed(c, 0.70, 3.0, 7.5) == Posture.SITTING
        assert c.baseline_y == pytest.approx(0.40)  # ainda não (precisa de 5 s parado)
        feed(c, 0.70, 7.6, 8.5)
        assert c.baseline_y == pytest.approx(0.70)
        assert c.classify(obs(0.40), 9.0) == Posture.STANDING

    def test_bending_down_briefly_does_not_relearn(self):
        c = learned(0.70)
        feed(c, 0.70 + 1.0 * W, 3.0, 5.0)           # pegou algo no chão por 2 s
        feed(c, 0.70, 5.1, 6.0)
        assert c.baseline_y == pytest.approx(0.70, abs=0.01)

    def test_baseline_follows_slow_drift_while_sitting(self):
        c = learned(0.70)
        feed(c, 0.73, 3.0, 120.0)                   # afundou um pouco na cadeira
        assert c.baseline_y == pytest.approx(0.73, abs=0.005)

    def test_baseline_does_not_drift_while_standing(self):
        c = learned(0.70)
        feed(c, 0.40, 3.0, 120.0)
        assert c.baseline_y == pytest.approx(0.70)

    def test_forgets_after_long_absence(self):
        c = learned()
        for i in range(10):
            c.classify(ABSENT, 3 + i * 10.0)       # 90 s sem ninguém
        assert not c.calibrated

    def test_short_absence_keeps_baseline(self):
        c = learned()
        for i in range(20):
            c.classify(ABSENT, 3 + i)
        assert c.calibrated

    def test_reset(self):
        c = learned()
        c.reset()
        assert not c.calibrated and c.band() is None


def test_band_for_overlay():
    c = learned(0.70)
    stand, mid, sit = c.band()
    assert stand == pytest.approx(0.70 - 0.7 * W)
    assert sit == pytest.approx(0.70 - 0.4 * W)
    assert stand < mid < sit


def test_end_to_end_with_state_machine():
    c = AutoPostureClassifier()
    m = PostureStateMachine(stable_seconds=3, no_person_seconds=5, now=0)
    t, states = 0.0, []

    def run(y, secs):
        nonlocal t
        for i in range(int(secs * 10)):
            o = ABSENT if y is None else obs(y + 0.01 * math.sin(i))
            m.update(c.classify(o, t), t)
            t = round(t + 0.1, 3)
        states.append(m.state)

    run(0.70, 6)      # chega sentado: aprende e fica OFF
    run(0.38, 5)      # levanta
    run(0.70, 5)      # senta
    run(None, 7)      # sai
    assert states == ["OFF", "ON", "OFF", "OFF"]


def test_invalid_thresholds():
    with pytest.raises(ValueError):
        AutoPostureClassifier(stand_rise=0.4, sit_rise=0.7)
