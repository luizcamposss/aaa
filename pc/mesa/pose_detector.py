"""Detecção de pose com MediaPipe Pose Landmarker (Tasks API).

Usa RunningMode.VIDEO (detect_for_video, síncrono): simples, determinístico e suficiente
para 1 pessoa a ~30 fps. O modelo .task é baixado na primeira execução.
"""
from __future__ import annotations

import logging
import time
import urllib.request
from pathlib import Path
from typing import Optional

import cv2
import mediapipe as mp
import numpy as np
from mediapipe.tasks.python import BaseOptions
from mediapipe.tasks.python import vision

from .posture_classifier import Landmark

log = logging.getLogger("pose")

MODEL_URL = ("https://storage.googleapis.com/mediapipe-models/pose_landmarker/"
             "pose_landmarker_{v}/float16/latest/pose_landmarker_{v}.task")

# Pares (início, fim) para desenhar o esqueleto
POSE_CONNECTIONS = [(c.start, c.end) for c in vision.PoseLandmarksConnections.POSE_LANDMARKS]


def ensure_model(variant: str, model_dir: Path) -> Path:
    variant = variant.lower()
    if variant not in ("lite", "full", "heavy"):
        raise ValueError("pose.model deve ser lite, full ou heavy")
    model_dir.mkdir(parents=True, exist_ok=True)
    path = model_dir / f"pose_landmarker_{variant}.task"
    if not path.exists():
        url = MODEL_URL.format(v=variant)
        log.info("baixando modelo %s ...", url)
        tmp = path.with_suffix(".part")
        urllib.request.urlretrieve(url, tmp)
        tmp.replace(path)
    return path


class PoseDetector:
    def __init__(self, model_path: Path):
        options = vision.PoseLandmarkerOptions(
            base_options=BaseOptions(model_asset_path=str(model_path)),
            running_mode=vision.RunningMode.VIDEO,
            num_poses=1,
            min_pose_detection_confidence=0.5,
            min_pose_presence_confidence=0.5,
            min_tracking_confidence=0.5,
        )
        self.landmarker = vision.PoseLandmarker.create_from_options(options)
        self._t0 = time.monotonic()
        self._last_ts = -1

    def detect(self, frame_bgr: np.ndarray) -> Optional[list[Landmark]]:
        """Retorna os 33 landmarks normalizados da pessoa, ou None."""
        rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
        image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
        ts = int((time.monotonic() - self._t0) * 1000)
        if ts <= self._last_ts:          # timestamps precisam ser estritamente crescentes
            ts = self._last_ts + 1
        self._last_ts = ts
        result = self.landmarker.detect_for_video(image, ts)
        if not result.pose_landmarks:
            return None
        return [
            Landmark(lm.x, lm.y, lm.visibility if lm.visibility is not None else 0.0)
            for lm in result.pose_landmarks[0]
        ]

    def close(self) -> None:
        self.landmarker.close()
