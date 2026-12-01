"""Avisos falados, sem bloquear o loop de vídeo.

No Windows usa a síntese de voz do sistema (System.Speech via PowerShell), sem dependências.
Cada fala roda num processo separado; uma fala nova interrompe a anterior.
Em outros sistemas (ou com voice.enabled: false) só registra no log.
"""
from __future__ import annotations

import base64
import logging
import subprocess
import sys
from typing import Optional

log = logging.getLogger("voz")


class Voice:
    def __init__(self, enabled: bool = True, voice_hint: str = "pt-BR", rate: int = 0):
        self.enabled = enabled and sys.platform == "win32"
        self.voice_hint = voice_hint
        self.rate = rate
        self._proc: Optional[subprocess.Popen] = None

    def say(self, text: str) -> None:
        log.info("\"%s\"", text)
        if not self.enabled:
            return
        self.stop()
        script = (
            "Add-Type -AssemblyName System.Speech;"
            "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer;"
            f"$v = $s.GetInstalledVoices() | Where-Object {{ $_.VoiceInfo.Culture.Name -eq '{_ps(self.voice_hint)}' "
            f"-or $_.VoiceInfo.Name -like '*{_ps(self.voice_hint)}*' }} | Select-Object -First 1;"
            "if ($v) { $s.SelectVoice($v.VoiceInfo.Name) };"
            f"$s.Rate = {int(self.rate)};"
            f"$s.Speak('{_ps(text)}')"
        )
        # -EncodedCommand evita qualquer problema de aspas/acentos na linha de comando
        encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
        try:
            self._proc = subprocess.Popen(
                ["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except OSError as e:
            log.warning("voz indisponível: %s", e)
            self.enabled = False

    def stop(self) -> None:
        if self._proc is not None and self._proc.poll() is None:
            self._proc.kill()
        self._proc = None


def _ps(s: str) -> str:
    """Escapa texto para string PowerShell entre aspas simples."""
    return s.replace("'", "''")
