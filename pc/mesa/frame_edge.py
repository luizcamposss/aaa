"""Pessoa saindo pela borda da imagem -> a mesa para (lógica pura, testável).

Olhamos nariz e ombros. Bordas vigiadas: esquerda, direita e (para os ombros) a de baixo.
A borda de CIMA não conta: ficar de pé com a câmera baixa tira os ombros do quadro por
cima, e isso é justamente como o "em pé" é detectado.
"""
from __future__ import annotations

from typing import Optional, Sequence

from .posture_classifier import Landmark

NOSE, L_SHOULDER, R_SHOULDER = 0, 11, 12


def at_frame_edge(landmarks: Optional[Sequence[Landmark]], margin: float) -> bool:
    if not landmarks or len(landmarks) <= R_SHOULDER:
        return False
    for i in (NOSE, L_SHOULDER, R_SHOULDER):
        if not margin <= landmarks[i].x <= 1.0 - margin:
            return True
    for i in (L_SHOULDER, R_SHOULDER):
        if landmarks[i].y > 1.0 - margin:
            return True
    return False


class EdgeGuard:
    """Debounce: entra na borda após `enter_seconds`, só sai após `exit_seconds` no centro."""

    def __init__(self, enter_seconds: float = 0.2, exit_seconds: float = 1.0):
        self.enter_seconds = enter_seconds
        self.exit_seconds = exit_seconds
        self.active = False
        self._since: Optional[float] = None   # início da condição oposta ao estado atual

    def update(self, at_edge: bool, now: float) -> Optional[str]:
        """Retorna "enter" / "exit" na transição, senão None."""
        if at_edge == self.active:
            self._since = None
            return None
        if self._since is None:
            self._since = now
        wait = self.exit_seconds if self.active else self.enter_seconds
        if now - self._since >= wait:
            self.active = at_edge
            self._since = None
            return "enter" if at_edge else "exit"
        return None
