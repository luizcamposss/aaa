"""Reconhecimento de gestos da mão com MediaPipe Gesture Recognizer (Tasks API).

O modelo já classifica gestos prontos. Usamos:
  Open_Palm   -> confirma o ajuste pedido na tela
  Closed_Fist -> para a mesa e pausa / retoma o automático
  Thumb_Up    -> sobe a mesa (manual)
  Thumb_Down  -> desce a mesa (manual)
"""
from __future__ import annotations

import logging
import time
import urllib.request
from pathlib import Path

import cv2
import mediapipe as mp
import numpy as np
from mediapipe.tasks.python import BaseOptions
from mediapipe.tasks.python import vision

log = logging.getLogger("gesto")

MODEL_URL = ("https://storage.googleapis.com/mediapipe-models/gesture_recognizer/"
             "gesture_recognizer/float16/latest/gesture_recognizer.task")

OPEN_PALM = "Open_Palm"
CLOSED_FIST = "Closed_Fist"
THUMB_UP = "Thumb_Up"
THUMB_DOWN = "Thumb_Down"


def ensure_gesture_model(model_dir: Path) -> Path:
    model_dir.mkdir(parents=True, exist_ok=True)
    path = model_dir / "gesture_recognizer.task"
    if not path.exists():
        log.info("baixando modelo %s ...", MODEL_URL)
        tmp = path.with_suffix(".part")
        urllib.request.urlretrieve(MODEL_URL, tmp)
        tmp.replace(path)
    return path


class HandGestureDetector:
    def __init__(self, model_path: Path, min_score: float = 0.6):
        self.min_score = min_score
        options = vision.GestureRecognizerOptions(
            base_options=BaseOptions(model_asset_path=str(model_path)),
            running_mode=vision.RunningMode.VIDEO,
            num_hands=2,
            min_hand_detection_confidence=0.5,
            min_hand_presence_confidence=0.5,
            min_tracking_confidence=0.5,
        )
        self.recognizer = vision.GestureRecognizer.create_from_options(options)
        self._t0 = time.monotonic()
        self._last_ts = -1

    def detect(self, frame_bgr: np.ndarray) -> frozenset[str]:
        """Gestos reconhecidos neste quadro (um por mão), com confiança >= min_score."""
        rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
        image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
        ts = int((time.monotonic() - self._t0) * 1000)
        if ts <= self._last_ts:
            ts = self._last_ts + 1
        self._last_ts = ts
        result = self.recognizer.recognize_for_video(image, ts)
        found = set()
        for hand in result.gestures:
            if hand and hand[0].score >= self.min_score and hand[0].category_name != "None":
                found.add(hand[0].category_name)
        return frozenset(found)

    def close(self) -> None:
        self.recognizer.close()
