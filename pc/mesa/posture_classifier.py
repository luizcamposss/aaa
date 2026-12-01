"""Classificação sentado / em pé — lógica pura, testável sem câmera.

Três peças:
  * extract_observation(): landmarks -> Observation (altura dos ombros, ângulo do joelho)
  * PostureClassifier:     Observation -> Posture por frame (limiar + histerese + joelho)
  * PostureStateMachine:   Posture ao longo do tempo -> estado da mesa (ON/OFF) estável

Convenção de coordenadas: y normalizado, 0 = topo da imagem, 1 = base.
Em pé, os ombros ficam MAIS ALTOS na imagem, ou seja, com y MENOR.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum
from typing import Optional, Sequence

from .calibration import Calibration


class Posture(Enum):
    SITTING = "SENTADO"
    STANDING = "EM PÉ"
    UNKNOWN = "INDEFINIDO"   # pessoa visível, mas sem como decidir
    ABSENT = "AUSENTE"       # ninguém detectado


# Índices do modelo MediaPipe Pose (33 landmarks)
L_SHOULDER, R_SHOULDER = 11, 12
L_HIP, R_HIP = 23, 24
L_KNEE, R_KNEE = 25, 26
L_ANKLE, R_ANKLE = 27, 28


@dataclass
class Landmark:
    x: float
    y: float
    visibility: float = 1.0


@dataclass
class Observation:
    person: bool
    shoulder_y: Optional[float] = None   # None = ombros não visíveis com confiança
    # distância entre os ombros, em unidades de ALTURA da imagem (escala do corpo)
    shoulder_width: Optional[float] = None
    knee_angle: Optional[float] = None   # graus; None = quadril/joelho/tornozelo não visíveis


# ---------------------------------------------------------------------------
# Extração de características
# ---------------------------------------------------------------------------

def _angle_deg(a: Landmark, b: Landmark, c: Landmark, aspect: float) -> float:
    """Ângulo ABC em graus. `aspect` = largura/altura da imagem (corrige x normalizado)."""
    v1 = ((a.x - b.x) * aspect, a.y - b.y)
    v2 = ((c.x - b.x) * aspect, c.y - b.y)
    n1 = math.hypot(*v1)
    n2 = math.hypot(*v2)
    if n1 == 0 or n2 == 0:
        return float("nan")
    cos = (v1[0] * v2[0] + v1[1] * v2[1]) / (n1 * n2)
    return math.degrees(math.acos(max(-1.0, min(1.0, cos))))


def extract_observation(
    landmarks: Optional[Sequence[Landmark]],
    min_visibility: float = 0.5,
    knee_min_visibility: float = 0.7,
    aspect: float = 16 / 9,
) -> Observation:
    if not landmarks:
        return Observation(person=False)

    # Ombro acima da borda superior (y < 0) também vale: em pé, com a câmera na altura
    # de quem está sentado, os ombros costumam sair do quadro, e o MediaPipe ainda
    # estima a posição (com visibilidade baixa). Isso é justamente sinal de "em pé".
    def usable(lm: Landmark) -> bool:
        return lm.visibility >= min_visibility or lm.y < 0.0

    shoulders = [landmarks[i] for i in (L_SHOULDER, R_SHOULDER) if usable(landmarks[i])]
    shoulder_y = sum(s.y for s in shoulders) / len(shoulders) if shoulders else None
    shoulder_width = None
    if len(shoulders) == 2:
        a, b = shoulders
        shoulder_width = math.hypot((a.x - b.x) * aspect, a.y - b.y) or None

    angles = []
    for hip, knee, ankle in ((L_HIP, L_KNEE, L_ANKLE), (R_HIP, R_KNEE, R_ANKLE)):
        pts = [landmarks[hip], landmarks[knee], landmarks[ankle]]
        if all(p.visibility >= knee_min_visibility for p in pts):
            ang = _angle_deg(*pts, aspect=aspect)
            if not math.isnan(ang):
                angles.append(ang)
    knee_angle = sum(angles) / len(angles) if angles else None

    return Observation(person=True, shoulder_y=shoulder_y, shoulder_width=shoulder_width,
                       knee_angle=knee_angle)


# ---------------------------------------------------------------------------
# Classificação por frame
# ---------------------------------------------------------------------------

class PostureClassifier:
    """Decide a postura de um frame.

    Critério principal: altura dos ombros comparada à calibração.
    A posição é normalizada como s = (y - y_em_pé) / (y_sentado - y_em_pé):
    s = 0 na altura "em pé", s = 1 na altura "sentado", limiar em s = 0.5.
    Histerese: para virar EM PÉ precisa s < 0.5 - h; para virar SENTADO, s > 0.5 + h.
    Dentro da faixa morta mantém a última decisão, a menos que o joelho seja decisivo.

    Critério auxiliar (joelho): só é usado quando o ombro não decide
    (sem calibração, ombro invisível, ou dentro da faixa morta).
    """

    def __init__(
        self,
        calibration: Calibration,
        hysteresis: float = 0.15,
        min_calibration_gap: float = 0.03,
        knee_sitting_max_deg: float = 130.0,
        knee_standing_min_deg: float = 160.0,
    ):
        if not 0 <= hysteresis < 0.5:
            raise ValueError("hysteresis deve estar em [0, 0.5)")
        self.calibration = calibration
        self.hysteresis = hysteresis
        self.min_calibration_gap = min_calibration_gap
        self.knee_sitting_max_deg = knee_sitting_max_deg
        self.knee_standing_min_deg = knee_standing_min_deg
        self._last: Posture = Posture.UNKNOWN

    @property
    def calibrated(self) -> bool:
        return self.calibration.is_complete(self.min_calibration_gap)

    def reset(self) -> None:
        self._last = Posture.UNKNOWN

    def band(self) -> Optional[tuple[float, float, float]]:
        """(y_limite_em_pé, y_limiar, y_limite_sentado) em coordenadas de imagem, para o overlay."""
        if not self.calibrated:
            return None
        st, si = self.calibration.standing_y, self.calibration.sitting_y
        g = si - st
        return (st + g * (0.5 - self.hysteresis), st + g * 0.5, st + g * (0.5 + self.hysteresis))

    def _by_knee(self, angle: Optional[float]) -> Posture:
        if angle is None:
            return Posture.UNKNOWN
        if angle <= self.knee_sitting_max_deg:
            return Posture.SITTING
        if angle >= self.knee_standing_min_deg:
            return Posture.STANDING
        return Posture.UNKNOWN

    def _by_shoulder(self, y: Optional[float]) -> Optional[Posture]:
        """STANDING/SITTING fora da faixa morta; None dentro dela; UNKNOWN se não dá para usar."""
        if y is None or not self.calibrated:
            return Posture.UNKNOWN
        st, si = self.calibration.standing_y, self.calibration.sitting_y
        s = (y - st) / (si - st)
        if s < 0.5 - self.hysteresis:
            return Posture.STANDING
        if s > 0.5 + self.hysteresis:
            return Posture.SITTING
        return None  # faixa morta

    def classify(self, obs: Observation, now: float = 0.0) -> Posture:
        if not obs.person:
            # não zera _last: uma piscada da detecção não deve perder a histerese
            return Posture.ABSENT

        shoulder = self._by_shoulder(obs.shoulder_y)
        knee = self._by_knee(obs.knee_angle)

        if shoulder in (Posture.STANDING, Posture.SITTING):
            result = shoulder
        elif shoulder is None:  # faixa morta
            if knee != Posture.UNKNOWN:
                result = knee
            elif self._last in (Posture.STANDING, Posture.SITTING):
                result = self._last
            else:
                result = Posture.UNKNOWN
        else:  # ombro inutilizável
            result = knee

        if result in (Posture.STANDING, Posture.SITTING):
            self._last = result
        return result


# ---------------------------------------------------------------------------
# Estabilidade ao longo do tempo
# ---------------------------------------------------------------------------

class PostureStateMachine:
    """Transforma posturas por frame em um estado de mesa estável ("ON"/"OFF").

    * Só troca se a nova postura se mantiver por `stable_seconds`.
    * Ninguém detectado por `no_person_seconds` -> "OFF" imediatamente.
    * Frames INDEFINIDO cancelam a troca em andamento (não confirmam nada).
    O tempo é sempre passado de fora (`now`, em segundos), o que torna a classe testável.
    """

    def __init__(self, stable_seconds: float = 3.0, no_person_seconds: float = 5.0,
                 initial: str = "OFF", now: float = 0.0):
        self.stable_seconds = stable_seconds
        self.no_person_seconds = no_person_seconds
        self.state = initial
        self.candidate: Optional[str] = None
        self.candidate_since: float = now
        self.last_seen: float = now
        self.last_posture: Posture = Posture.ABSENT
        self._now = now

    def progress(self) -> float:
        """0..1: quanto falta para confirmar a troca em andamento (para a barra do overlay)."""
        if self.candidate is None or self.stable_seconds <= 0:
            return 0.0
        return max(0.0, min(1.0, (self._now - self.candidate_since) / self.stable_seconds))

    def absent_for(self) -> float:
        return self._now - self.last_seen if self.last_posture == Posture.ABSENT else 0.0

    def absence_expired(self) -> bool:
        """True enquanto ninguém é visto há `no_person_seconds` ou mais (OFF por segurança)."""
        return (self.last_posture == Posture.ABSENT
                and self._now - self.last_seen >= self.no_person_seconds)

    def update(self, posture: Posture, now: float) -> Optional[str]:
        """Processa um frame. Retorna o novo estado se ele mudou, senão None."""
        self._now = now
        self.last_posture = posture

        if posture == Posture.ABSENT:
            if now - self.last_seen >= self.no_person_seconds:
                self.candidate = None
                return self._set("OFF")
            return None  # ausência curta: mantém estado e troca em andamento

        self.last_seen = now

        if posture == Posture.UNKNOWN:
            self.candidate = None
            return None

        desired = "ON" if posture == Posture.STANDING else "OFF"
        if desired == self.state:
            self.candidate = None
            return None
        if self.candidate != desired:
            self.candidate = desired
            self.candidate_since = now
        if now - self.candidate_since >= self.stable_seconds:
            self.candidate = None
            return self._set(desired)
        return None

    def _set(self, state: str) -> Optional[str]:
        if state == self.state:
            return None
        self.state = state
        return state
