"""Roda o loop real do main.py com câmera, pose, gestos e MQTT simulados.

Roteiro (segundos): sentado e centralizado -> punho (pausa/STOP) -> polegar p/ cima (ON)
-> punho (STOP) -> punho (volta ao automático) -> mão aberta (confirma OFF)
-> sai pela lateral (STOP) -> volta ao centro.
"""
import sys
import types
from pathlib import Path

import numpy as np
import pytest

import main as app
from mesa.posture_classifier import Landmark

FIST, UP, PALM = "Closed_Fist", "Thumb_Up", "Open_Palm"
END = 19.0
DT = 0.05


class Clock:
    t = 0.0


def gestures_at(t):
    if 4.0 <= t < 5.5 or 8.0 <= t < 9.5 or 10.0 <= t < 11.5:
        return {FIST}
    if 6.0 <= t < 7.5:
        return {UP}
    if 13.0 <= t < 14.2:
        return {PALM}
    return set()


def landmarks_at(t):
    pts = [Landmark(0.5, 0.95, 0.0) for _ in range(33)]   # corpo de baixo invisível
    sx = 0.45 if (15.0 <= t < 16.0) else 0.0               # desliza para a lateral
    pts[0] = Landmark(0.5 + sx, 0.40, 1.0)
    pts[11] = Landmark(0.60 + sx, 0.60, 1.0)
    pts[12] = Landmark(0.40 + sx, 0.60, 1.0)
    return pts


class FakeCamera:
    def __init__(self, *a, **k):
        self.ok = True

    def read(self):
        Clock.t += DT
        return np.zeros((72, 128, 3), np.uint8)

    def release(self):
        pass


class FakePose:
    def __init__(self, *a, **k):
        pass

    def detect(self, frame):
        return landmarks_at(Clock.t)

    def close(self):
        pass


class FakeHands:
    def __init__(self, *a, **k):
        pass

    def detect(self, frame):
        return frozenset(gestures_at(Clock.t))

    def close(self):
        pass


class FakeMqtt:
    instance = None

    def __init__(self, cfg):
        FakeMqtt.instance = self
        self.connected = True
        self.esp_conexao = "online"
        self.esp_status = "OFF"
        self.esp_online_events = 0
        self.last_command = None
        self.last_command_at = None
        self.sent = []

    def start(self):
        pass

    def esp_online(self):
        return True

    def publish_command(self, cmd):
        self.sent.append((round(Clock.t, 2), cmd))
        self.last_command, self.last_command_at = cmd, Clock.t
        # ESP32 "instantâneo": termina o curso na hora; STOP com a mesa andando = PARADA
        moving = self.esp_status in ("SUBINDO", "DESCENDO")
        self.esp_status = {"ON": "ON", "OFF": "OFF"}.get(cmd, "PARADA" if moving else self.esp_status)
        if cmd == "ON":
            self.esp_status = "SUBINDO"    # ainda subindo quando chegar o STOP
        return True

    def publish_heartbeat(self):
        pass

    def stop(self, final_command=None):
        self.sent.append((round(Clock.t, 2), f"final:{final_command}"))


class FakeVoice:
    said = []

    def __init__(self, *a, **k):
        FakeVoice.said = []

    def say(self, text):
        FakeVoice.said.append((round(Clock.t, 2), text))

    def stop(self):
        pass


@pytest.fixture
def run_app(monkeypatch):
    Clock.t = 0.0
    monkeypatch.setattr(app, "time", types.SimpleNamespace(monotonic=lambda: Clock.t))
    monkeypatch.setattr(app, "Camera", FakeCamera)
    monkeypatch.setattr(app, "PoseDetector", FakePose)
    monkeypatch.setattr(app, "ensure_model", lambda *a: Path("x"))
    monkeypatch.setattr(app, "HandGestureDetector", FakeHands)
    monkeypatch.setattr(app, "ensure_gesture_model", lambda *a: Path("x"))
    monkeypatch.setattr(app, "MesaMqtt", FakeMqtt)
    monkeypatch.setattr(app, "Voice", FakeVoice)
    monkeypatch.setattr(app.cv2, "namedWindow", lambda *a: None)
    monkeypatch.setattr(app.cv2, "imshow", lambda *a: None)
    monkeypatch.setattr(app.cv2, "destroyAllWindows", lambda *a: None)
    monkeypatch.setattr(app.cv2, "getWindowProperty", lambda *a: 1)
    monkeypatch.setattr(app.cv2, "waitKey", lambda *a: ord("q") if Clock.t >= END else -1)
    cfg = Path(__file__).resolve().parents[1] / "config.yaml"
    monkeypatch.setattr(sys, "argv", ["main.py", "--config", str(cfg)])
    assert app.main() == 0
    return FakeMqtt.instance.sent, FakeVoice.said


def test_full_gesture_and_edge_flow(run_app):
    sent, said = run_app
    cmds = [c for _, c in sent]
    assert cmds == ["OFF",        # início: estado seguro
                    "STOP",       # punho: pausa
                    "ON",         # polegar p/ cima
                    "STOP",       # punho: para a subida
                    # punho de novo: volta ao automático (posição desconhecida -> pede confirmação)
                    "OFF",        # mão aberta confirmou "descer"
                    "STOP",       # saiu pela lateral
                    "OFF",        # voltou ao centro: mesa estava parada embaixo (OFF), segue OFF
                    "final:STOP"]
    times = dict((c, t) for t, c in reversed(sent))
    assert 5.0 <= times["STOP"] < 5.3          # punho segurado 1 s
    assert 7.0 <= times["ON"] < 7.3
    edge_stop = [t for t, c in sent if c == "STOP"][-1]
    assert 15.0 < edge_stop < 15.5             # parou logo ao chegar na borda
    texts = " | ".join(t for _, t in said)
    assert "Mesa parada" in texts and "Controle automático ligado" in texts
    assert "saindo da imagem" in texts
