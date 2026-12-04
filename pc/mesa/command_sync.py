"""Decide QUANDO publicar mesa/comando (lógica pura, testável).

Regras:
  * publica quando o estado desejado muda;
  * se a mudança ocorreu com o broker desconectado, publica o estado ATUAL ao reconectar
    (nunca uma fila de comandos velhos);
  * ressincroniza: ESP32 voltou a ficar online, ou o status dele diverge do desejado
    por `resync_after_s`, então reenvia o comando atual.
"""
from __future__ import annotations

from typing import Optional

# status do ESP32 que "satisfazem" cada comando
SATISFIES = {
    "ON": {"ON", "SUBINDO"},
    "OFF": {"OFF", "DESCENDO"},
    "STOP": {"PARADA", "ON", "OFF"},   # qualquer estado com o motor parado
}


class CommandSync:
    def __init__(self, resync_after_s: float = 2.0):
        self.resync_after_s = resync_after_s
        self.desired: Optional[str] = None
        self._pending = False
        self._mismatch_since: Optional[float] = None
        self._last_sent_at: float = float("-inf")

    def set_desired(self, command: str) -> None:
        if command != self.desired:
            self.desired = command
            self._pending = True
            self._mismatch_since = None

    def notify_esp_online(self) -> None:
        if self.desired is not None:
            self._pending = True

    def tick(self, now: float, connected: bool, esp_online: bool,
             esp_status: Optional[str]) -> Optional[str]:
        """Retorna o comando a publicar agora, ou None."""
        if not connected or self.desired is None:
            self._mismatch_since = None
            return None

        if self._pending:
            return self._send(now)

        if not esp_online or esp_status in SATISFIES[self.desired]:
            self._mismatch_since = None
            return None

        if self._mismatch_since is None:
            self._mismatch_since = now
            return None
        if (now - self._mismatch_since >= self.resync_after_s
                and now - self._last_sent_at >= self.resync_after_s):
            return self._send(now)
        return None

    def _send(self, now: float) -> str:
        self._pending = False
        self._mismatch_since = None
        self._last_sent_at = now
        return self.desired
