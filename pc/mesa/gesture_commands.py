"""Gestos de comando segurados por um tempo — lógica pura, testável sem câmera.

Um gesto só dispara depois de mantido por `hold_seconds` e dispara UMA vez:
para repetir, é preciso baixar a mão (ou trocar de gesto) e fazer de novo.
"""
from __future__ import annotations

from typing import Iterable, Optional


class GestureHold:
    def __init__(self, watched: Iterable[str], hold_seconds: float = 1.0):
        self.watched = tuple(watched)   # ordem = prioridade se houver duas mãos
        self.hold_seconds = hold_seconds
        self.current: Optional[str] = None
        self._since = 0.0
        self._fired = False
        self._now = 0.0

    def progress(self) -> float:
        if self.current is None or self._fired or self.hold_seconds <= 0:
            return 0.0
        return max(0.0, min(1.0, (self._now - self._since) / self.hold_seconds))

    def update(self, gestures: Iterable[str], now: float) -> Optional[str]:
        """Retorna o gesto que acabou de completar o tempo, ou None."""
        self._now = now
        present = set(gestures)
        g = next((w for w in self.watched if w in present), None)
        if g != self.current:
            self.current, self._since, self._fired = g, now, False
        if g is None or self._fired:
            return None
        if now - self._since >= self.hold_seconds:
            self._fired = True
            return g
        return None
