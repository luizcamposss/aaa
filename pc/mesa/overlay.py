"""Desenho do overlay na janela de vídeo (OpenCV 5+: putText aceita UTF-8/acentos)."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Sequence

import cv2
import numpy as np

from .posture_classifier import Landmark, Posture
from .pose_detector import POSE_CONNECTIONS

FONT = cv2.FONT_HERSHEY_SIMPLEX
GREEN = (80, 200, 80)
RED = (60, 60, 230)
YELLOW = (40, 200, 230)
WHITE = (240, 240, 240)
GRAY = (150, 150, 150)
CYAN = (220, 200, 60)
ORANGE = (40, 140, 255)


@dataclass
class OverlayState:
    posture: Posture
    table_state: str                 # ON / OFF (estado estável decidido)
    candidate: Optional[str]         # troca em andamento
    progress: float                  # 0..1
    stable_seconds: float
    absent_for: float
    no_person_seconds: float
    shoulder_y: Optional[float]
    knee_angle: Optional[float]
    band: Optional[tuple[float, float, float]]  # (lim. em pé, limiar, lim. sentado)
    calib_sitting: Optional[float]
    calib_standing: Optional[float]
    calibrating: Optional[str]       # "SENTADO"/"EM PÉ" durante a coleta
    calib_progress: float
    manual: bool
    mqtt_connected: bool
    esp_conexao: Optional[str]
    esp_status: Optional[str]
    last_command: Optional[str]
    last_command_age: Optional[float]
    message: Optional[str]
    camera_ok: bool
    fps: float
    prompt: Optional[str] = None     # aviso aguardando a mão aberta
    prompt_target: Optional[str] = None
    hold_progress: float = 0.0
    palm_open: bool = False
    auto_mode: bool = False          # sem calibração manual (aprende sozinho)
    learning: Optional[float] = None # 0..1 enquanto aprende a posição sentada
    rise: Optional[float] = None     # subida dos ombros em larguras de ombro


def _text(img, txt, org, color=WHITE, scale=0.6, thick=1):
    x, y = org
    cv2.putText(img, txt, (x + 1, y + 1), FONT, scale, (0, 0, 0), thick, cv2.LINE_AA)  # sombra
    cv2.putText(img, txt, org, FONT, scale, color, thick, cv2.LINE_AA)


def draw_skeleton(img: np.ndarray, landmarks: Optional[Sequence[Landmark]], min_vis: float = 0.5) -> None:
    if not landmarks:
        return
    h, w = img.shape[:2]
    pts = [(int(lm.x * w), int(lm.y * h)) for lm in landmarks]
    for a, b in POSE_CONNECTIONS:
        if landmarks[a].visibility >= min_vis and landmarks[b].visibility >= min_vis:
            cv2.line(img, pts[a], pts[b], (255, 255, 255), 2, cv2.LINE_AA)
    for i, lm in enumerate(landmarks):
        if lm.visibility >= min_vis:
            cv2.circle(img, pts[i], 4, CYAN if i in (11, 12) else ORANGE, -1, cv2.LINE_AA)


def _hline(img, y_norm, color, label, thick=1, dashed=False):
    h, w = img.shape[:2]
    y = int(y_norm * h)
    if dashed:
        for x in range(0, w, 24):
            cv2.line(img, (x, y), (min(x + 12, w), y), color, thick, cv2.LINE_AA)
    else:
        cv2.line(img, (0, y), (w, y), color, thick, cv2.LINE_AA)
    _text(img, label, (w - 260, y - 6), color, 0.5)


def _wrap(txt: str, max_w: int, scale: float, thick: int) -> list[str]:
    lines, cur = [], ""
    for word in txt.split():
        test = f"{cur} {word}".strip()
        if cv2.getTextSize(test, FONT, scale, thick)[0][0] <= max_w or not cur:
            cur = test
        else:
            lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    return lines


def draw_prompt(img: np.ndarray, s: OverlayState) -> None:
    """Banner central com o aviso e a barra de confirmação pela mão aberta."""
    h, w = img.shape[:2]
    scale, thick = 0.9, 2
    margin = 40
    lines = _wrap(s.prompt, w - 2 * margin - 40, scale, thick)
    line_h = cv2.getTextSize("Ag", FONT, scale, thick)[0][1] + 16
    box_h = 30 + line_h * len(lines) + 70
    y0 = h - box_h - 90
    color = GREEN if s.prompt_target == "ON" else CYAN
    overlay = img.copy()
    cv2.rectangle(overlay, (margin, y0), (w - margin, y0 + box_h), (30, 30, 30), -1)
    cv2.addWeighted(overlay, 0.75, img, 0.25, 0, img)
    cv2.rectangle(img, (margin, y0), (w - margin, y0 + box_h), color, 3)
    y = y0 + 20 + line_h
    for ln in lines:
        _text(img, ln, (margin + 20, y), WHITE, scale, thick)
        y += line_h
    # barra de confirmação
    bx, bw, bh = margin + 20, w - 2 * margin - 40, 22
    by = y0 + box_h - 40
    cv2.rectangle(img, (bx, by), (bx + bw, by + bh), GRAY, 1)
    if s.hold_progress > 0:
        cv2.rectangle(img, (bx, by), (bx + int(bw * s.hold_progress), by + bh), color, -1)
    label = "mão aberta: segure..." if s.palm_open else "aguardando a mão aberta"
    _text(img, label, (bx + 8, by + 17), WHITE, 0.55)


def draw_overlay(img: np.ndarray, s: OverlayState) -> None:
    h, w = img.shape[:2]

    # --- linhas de calibração ---
    if s.calib_standing is not None:
        _hline(img, s.calib_standing, GRAY, "calib. em pé", dashed=True)
    if s.calib_sitting is not None:
        _hline(img, s.calib_sitting, GRAY, "base sentado" if s.auto_mode else "calib. sentado", dashed=True)
    if s.band:
        lo, thr, hi = s.band
        if s.auto_mode:
            # linha "em pé" pode ficar acima do topo (câmera baixa): tudo bem, sair do quadro = em pé
            if lo > 0:
                _hline(img, lo, GREEN, "em pé acima daqui", 2)
            _hline(img, hi, (120, 120, 120), "", 1)
        else:
            _hline(img, lo, (120, 120, 120), "", 1)
            _hline(img, hi, (120, 120, 120), "", 1)
            _hline(img, thr, YELLOW, "LIMIAR", 2)
    if s.shoulder_y is not None:
        y = int(s.shoulder_y * h)
        cv2.line(img, (0, y), (60, y), CYAN, 3)
        cv2.line(img, (w - 60, y), (w, y), CYAN, 3)

    # --- painel superior esquerdo ---
    panel = img[0:215, 0:440]
    panel[:] = (panel * 0.45).astype(np.uint8)

    pcolor = {Posture.STANDING: GREEN, Posture.SITTING: CYAN}.get(s.posture, GRAY)
    _text(img, f"Postura: {s.posture.value}", (12, 30), pcolor, 0.8, 2)

    mesa_txt = "ALTA (ON)" if s.table_state == "ON" else "BAIXA (OFF)"
    mode = "MANUAL" if s.manual else "AUTO"
    _text(img, f"Mesa: {mesa_txt}   [{mode}]", (12, 60), ORANGE if s.manual else WHITE, 0.6, 1)

    # barra de estabilidade
    bx, by, bw, bh = 12, 72, 300, 16
    cv2.rectangle(img, (bx, by), (bx + bw, by + bh), GRAY, 1)
    if s.candidate and not s.manual:
        cv2.rectangle(img, (bx, by), (bx + int(bw * s.progress), by + bh), YELLOW, -1)
        restante = max(0.0, s.stable_seconds * (1 - s.progress))
        _text(img, f"-> {s.candidate} em {restante:.1f}s", (bx + bw + 8, by + 13), YELLOW, 0.5)
    elif s.posture == Posture.ABSENT and s.absent_for > 0:
        restante = max(0.0, s.no_person_seconds - s.absent_for)
        frac = min(1.0, s.absent_for / s.no_person_seconds) if s.no_person_seconds else 1
        cv2.rectangle(img, (bx, by), (bx + int(bw * frac), by + bh), RED, -1)
        _text(img, f"ausente: OFF em {restante:.1f}s", (bx + bw + 8, by + 13), RED, 0.5)
    else:
        _text(img, "estável", (bx + bw + 8, by + 13), GRAY, 0.5)

    det = []
    if s.auto_mode and s.rise is not None:
        det.append(f"subida={s.rise:+.2f} ombros")
    else:
        det.append(f"ombro y={s.shoulder_y:.3f}" if s.shoulder_y is not None else "ombro: --")
    det.append(f"joelho={s.knee_angle:.0f}°" if s.knee_angle is not None else "joelho: --")
    _text(img, "   ".join(det), (12, 112), WHITE, 0.5)

    mq_c = GREEN if s.mqtt_connected else RED
    _text(img, f"MQTT: {'conectado' if s.mqtt_connected else 'DESCONECTADO'}", (12, 138), mq_c, 0.55)
    esp_c = GREEN if s.esp_conexao == "online" else RED
    _text(img, f"ESP32: {s.esp_conexao or '?'}  status: {s.esp_status or '?'}", (12, 162), esp_c, 0.55)
    if s.last_command:
        _text(img, f"Último comando: {s.last_command} (há {s.last_command_age:.0f}s)", (12, 186), WHITE, 0.55)
    else:
        _text(img, "Último comando: --", (12, 186), GRAY, 0.55)
    _text(img, f"{s.fps:.0f} fps", (12, 208), GRAY, 0.45)

    # --- avisos ---
    if not s.camera_ok:
        _text(img, "CÂMERA INDISPONÍVEL", (w // 2 - 170, h // 2), RED, 1.0, 2)
    if s.calibrating:
        msg = f"CALIBRANDO {s.calibrating}... fique parado ({int(s.calib_progress * 100)}%)"
        _text(img, msg, (w // 2 - 300, h // 2 + 50), YELLOW, 0.8, 2)
    elif s.auto_mode and s.learning is not None:
        if s.posture == Posture.ABSENT:
            msg = "Sente-se em frente à câmera"
        else:
            msg = f"Aprendendo sua posição sentada... fique à vontade ({int(s.learning * 100)}%)"
        _text(img, msg, (w // 2 - 330, h // 2 + 50), YELLOW, 0.8, 2)
    elif s.band is None:
        _text(img, "Sem calibração: sente e aperte S, fique em pé e aperte E",
              (12, h - 40), YELLOW, 0.6, 1)
    if s.message:
        _text(img, s.message, (12, h - 64), YELLOW, 0.6, 1)
    if s.prompt:
        draw_prompt(img, s)

    help_txt = ("r: reaprender" if s.auto_mode else "s/e: calibrar") + "  m: manual"         + ("  1: ON  0: OFF" if s.manual else "") + "  q: sair"
    _text(img, help_txt, (12, h - 14), WHITE, 0.55)
