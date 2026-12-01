"""Classificação sentado / em pé SEM calibração manual (lógica pura, testável).

Ideia: numa mesa, quem aparece na câmera normalmente está sentado. O classificador
aprende sozinho a "linha de base" (altura dos ombros sentado) nos primeiros segundos
e mede o quanto os ombros sobem em relação a ela, em LARGURAS DE OMBRO.
Usar a largura dos ombros como régua torna a medida independente da distância
e da posição da câmera.

    subida = (y_base - y_atual) / largura_dos_ombros_base
    subida >= stand_rise (0,7)  -> EM PÉ
    subida <= sit_rise   (0,4)  -> SENTADO
    entre os dois               -> mantém a decisão anterior (histerese) ou usa o joelho

Autocorreção:
  * a base acompanha devagar a postura enquanto a pessoa está sentada (deriva da cadeira);
  * ombros MUITO abaixo da base, e parados, por `relearn_seconds` -> a base estava errada
    (a pessoa tinha chegado em pé): reaprende ali;
  * ninguém no quadro por `forget_after_absent_s` -> esquece a base (outra pessoa/cadeira).
"""
from __future__ import annotations

import statistics
from typing import Optional

from .posture_classifier import Observation, Posture


class AutoPostureClassifier:
    def __init__(
        self,
        stand_rise: float = 0.7,
        sit_rise: float = 0.4,
        learn_seconds: float = 2.0,
        learn_max_jitter: float = 0.15,
        relearn_drop: float = 0.8,
        relearn_seconds: float = 5.0,
        adapt_seconds: float = 60.0,
        forget_after_absent_s: float = 60.0,
        knee_sitting_max_deg: float = 130.0,
        knee_standing_min_deg: float = 160.0,
    ):
        if not sit_rise < stand_rise:
            raise ValueError("sit_rise precisa ser menor que stand_rise")
        self.stand_rise = stand_rise
        self.sit_rise = sit_rise
        self.learn_seconds = learn_seconds
        self.learn_max_jitter = learn_max_jitter
        self.relearn_drop = relearn_drop
        self.relearn_seconds = relearn_seconds
        self.adapt_seconds = adapt_seconds
        self.forget_after_absent_s = forget_after_absent_s
        self.knee_sitting_max_deg = knee_sitting_max_deg
        self.knee_standing_min_deg = knee_standing_min_deg

        self.baseline_y: Optional[float] = None
        self.baseline_scale: Optional[float] = None
        self.just_learned = False        # vira True no frame em que a base é (re)aprendida
        self.last_rise: Optional[float] = None
        self._samples: list[tuple[float, float, float]] = []   # (t, y, largura)
        self._low: list[tuple[float, float, Optional[float]]] = []
        self._last = Posture.UNKNOWN
        self._absent_since: Optional[float] = None
        self._last_t: Optional[float] = None
        self._now = 0.0

    # ---------- estado / overlay ----------

    @property
    def calibrated(self) -> bool:
        return self.baseline_y is not None

    def learning_progress(self) -> Optional[float]:
        """None se já aprendeu; senão 0..1 do tempo de aprendizado."""
        if self.calibrated:
            return None
        if not self._samples:
            return 0.0
        return min(1.0, (self._samples[-1][0] - self._samples[0][0]) / self.learn_seconds)

    def band(self) -> Optional[tuple[float, float, float]]:
        """(linha "em pé", meio, linha "sentado") em y da imagem, para o overlay."""
        if not self.calibrated:
            return None
        b, s = self.baseline_y, self.baseline_scale
        return (b - self.stand_rise * s,
                b - (self.stand_rise + self.sit_rise) / 2 * s,
                b - self.sit_rise * s)

    def reset(self) -> None:
        self.baseline_y = None
        self.baseline_scale = None
        self._samples.clear()
        self._low.clear()
        self._last = Posture.UNKNOWN
        self.last_rise = None

    # ---------- classificação ----------

    def _by_knee(self, angle: Optional[float]) -> Posture:
        if angle is None:
            return Posture.UNKNOWN
        if angle <= self.knee_sitting_max_deg:
            return Posture.SITTING
        if angle >= self.knee_standing_min_deg:
            return Posture.STANDING
        return Posture.UNKNOWN

    def _set_baseline(self, y: float, scale: float) -> Posture:
        self.baseline_y = y
        self.baseline_scale = scale
        self.just_learned = True
        self._samples.clear()
        self._low.clear()
        self._last = Posture.SITTING
        self.last_rise = 0.0
        return Posture.SITTING

    def _learn(self, obs: Observation, now: float) -> Posture:
        y, w = obs.shoulder_y, obs.shoulder_width
        # só aprende com os ombros DENTRO do quadro e a largura conhecida
        if w is None or not 0.0 <= y <= 1.0:
            self._samples.clear()
            return self._by_knee(obs.knee_angle)
        self._samples.append((now, y, w))
        ys = [s[1] for s in self._samples]
        med_w = statistics.median(s[2] for s in self._samples)
        if max(ys) - min(ys) > self.learn_max_jitter * med_w:
            self._samples = [(now, y, w)]          # mexeu demais: recomeça
        elif now - self._samples[0][0] >= self.learn_seconds:
            return self._set_baseline(statistics.median(ys), med_w)
        return self._by_knee(obs.knee_angle)

    def classify(self, obs: Observation, now: float = 0.0) -> Posture:
        self.just_learned = False
        dt = 0.0 if self._last_t is None else max(0.0, min(1.0, now - self._last_t))
        self._last_t = now
        self._now = now

        if not obs.person:
            if self._absent_since is None:
                self._absent_since = now
            if self.calibrated and now - self._absent_since >= self.forget_after_absent_s:
                self.reset()
            self._samples.clear()
            return Posture.ABSENT
        self._absent_since = None

        if obs.shoulder_y is None:
            self.last_rise = None
            knee = self._by_knee(obs.knee_angle)
            if knee != Posture.UNKNOWN:
                self._last = knee
            return knee

        if not self.calibrated:
            self.last_rise = None
            return self._learn(obs, now)

        y = obs.shoulder_y
        rise = (self.baseline_y - y) / self.baseline_scale
        self.last_rise = rise

        # ombros bem abaixo da base, parados, por um tempo -> a base estava errada
        if rise < -self.relearn_drop and 0.0 <= y <= 1.0:
            self._low.append((now, y, obs.shoulder_width))
            ys = [s[1] for s in self._low]
            if max(ys) - min(ys) > self.learn_max_jitter * self.baseline_scale:
                self._low = [(now, y, obs.shoulder_width)]
            elif now - self._low[0][0] >= self.relearn_seconds:
                widths = [s[2] for s in self._low if s[2]]
                return self._set_baseline(statistics.median(ys),
                                          statistics.median(widths) if widths else self.baseline_scale)
        else:
            self._low.clear()

        if rise >= self.stand_rise:
            result = Posture.STANDING
        elif rise <= self.sit_rise:
            result = Posture.SITTING
        else:  # faixa morta
            knee = self._by_knee(obs.knee_angle)
            if knee != Posture.UNKNOWN:
                result = knee
            elif self._last in (Posture.STANDING, Posture.SITTING):
                result = self._last
            else:
                result = Posture.UNKNOWN

        # acompanha devagar pequenas mudanças da postura sentada
        if result == Posture.SITTING and abs(rise) < 0.25 and self.adapt_seconds > 0 and dt > 0:
            a = dt / self.adapt_seconds
            self.baseline_y += a * (y - self.baseline_y)
            if obs.shoulder_width:
                self.baseline_scale += a * (obs.shoulder_width - self.baseline_scale)

        if result in (Posture.STANDING, Posture.SITTING):
            self._last = result
        return result
