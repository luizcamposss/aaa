"""Captura da webcam com reabertura automática."""
from __future__ import annotations

import logging
import sys
import time
from typing import Optional

import cv2
import numpy as np

log = logging.getLogger("camera")


class Camera:
    def __init__(self, index: int = 0, width: int = 1280, height: int = 720, mirror: bool = True,
                 retry_s: float = 2.0):
        self.index = index
        self.width = width
        self.height = height
        self.mirror = mirror
        self.retry_s = retry_s
        self.cap: Optional[cv2.VideoCapture] = None
        self._last_try = float("-inf")
        self.ok = False

    def _open(self) -> None:
        self._last_try = time.monotonic()
        # No Windows o backend DirectShow abre bem mais rápido que o padrão (MSMF)
        backend = cv2.CAP_DSHOW if sys.platform == "win32" else cv2.CAP_ANY
        cap = cv2.VideoCapture(self.index, backend)
        if not cap.isOpened():
            log.warning("não foi possível abrir a câmera %d", self.index)
            cap.release()
            return
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.width)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.height)
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        self.cap = cap
        log.info("câmera %d aberta (%dx%d)", self.index,
                 int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)))

    def read(self) -> Optional[np.ndarray]:
        """Retorna um frame BGR, ou None se a câmera estiver indisponível (sem bloquear)."""
        if self.cap is None:
            if time.monotonic() - self._last_try >= self.retry_s:
                self._open()
            if self.cap is None:
                self.ok = False
                return None
        ok, frame = self.cap.read()
        if not ok or frame is None:
            log.warning("falha ao ler a câmera; tentando reabrir")
            self.release()
            self.ok = False
            return None
        self.ok = True
        return cv2.flip(frame, 1) if self.mirror else frame

    def release(self) -> None:
        if self.cap is not None:
            self.cap.release()
            self.cap = None
