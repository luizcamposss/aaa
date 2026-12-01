"""Confirmação do ajuste com a mão aberta — lógica pura, testável sem câmera.

Fluxo:
  1. A máquina de estados propõe um novo estado (postura estável por N s).
  2. O portão emite "prompt" (aviso na tela + voz) e fica PENDENTE.
  3. A pessoa abre a mão e a mantém aberta por `hold_seconds` -> "confirmed":
     o estado confirmado (o que vai para o ESP32) muda.
  4. Se a postura voltar ao estado atual antes disso -> "cancelled".
  5. Sem gesto, espera indefinidamente (com lembrete a cada `reminder_seconds`).
  6. `force=True` (ex.: ninguém no quadro por 5 s -> OFF) aplica na hora, sem gesto.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class Event:
    kind: str     # prompt | reminder | confirmed | cancelled | forced
    target: str   # ON | OFF


class ConfirmationGate:
    def __init__(self, hold_seconds: float = 0.8, reminder_seconds: float = 20.0,
                 enabled: bool = True, initial: str = "OFF"):
        self.hold_seconds = hold_seconds
        self.reminder_seconds = reminder_seconds
        self.enabled = enabled
        self.confirmed = initial
        self.pending: Optional[str] = None
        self._palm_since: Optional[float] = None
        self._last_prompt_at = 0.0
        self._now = 0.0

    def hold_progress(self) -> float:
        """0..1 do tempo de mão aberta necessário (para a barra do overlay)."""
        if self.pending is None or self._palm_since is None or self.hold_seconds <= 0:
            return 0.0
        return max(0.0, min(1.0, (self._now - self._palm_since) / self.hold_seconds))

    def reset_to(self, state: str) -> None:
        """Define o estado confirmado sem gesto (ex.: ao sair do modo manual)."""
        self.confirmed = state
        self.pending = None
        self._palm_since = None

    def update(self, proposed: str, open_palm: bool, now: float, force: bool = False) -> list[Event]:
        self._now = now

        if force or not self.enabled:
            self.pending = None
            self._palm_since = None
            if proposed != self.confirmed:
                self.confirmed = proposed
                return [Event("forced", proposed)]
            return []

        if proposed == self.confirmed:
            if self.pending is not None:
                cancelled = self.pending
                self.pending = None
                self._palm_since = None
                return [Event("cancelled", cancelled)]
            return []

        if self.pending != proposed:
            self.pending = proposed
            self._palm_since = None          # a mão precisa abrir DEPOIS do aviso
            self._last_prompt_at = now
            return [Event("prompt", proposed)]

        # pedido pendente: aguardando a mão aberta
        if open_palm:
            if self._palm_since is None:
                self._palm_since = now
            if now - self._palm_since >= self.hold_seconds:
                self.confirmed = self.pending
                self.pending = None
                self._palm_since = None
                return [Event("confirmed", self.confirmed)]
        else:
            self._palm_since = None

        if self.reminder_seconds > 0 and now - self._last_prompt_at >= self.reminder_seconds:
            self._last_prompt_at = now
            return [Event("reminder", self.pending)]
        return []
