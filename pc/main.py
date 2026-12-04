"""Mesa ajustável por visão computacional — lado PC.

Uso:  python main.py [--config config.yaml] [--camera N]
Gestos (segure ~1 s):
  mão aberta   confirma o ajuste pedido na tela
  punho        PARA a mesa e pausa o automático; punho de novo volta ao automático
  polegar      para cima sobe, para baixo desce (manual)
Teclas: espaço para/pausa, m pausa/retoma, 1 sobe, 0 desce, r reaprende, q sai.
(no modo "calibrated" do config: s / e calibram sentado / em pé)

Antes de mover a mesa sozinho o programa avisa (tela + voz) e espera a mão aberta.
Se a pessoa sair pela lateral (ou por baixo) da imagem, a mesa para na hora.
"""
from __future__ import annotations

import argparse
import logging
import signal
import sys
import time
from pathlib import Path
from typing import Optional

import cv2
import numpy as np

from mesa.auto_classifier import AutoPostureClassifier
from mesa.calibration import Calibration
from mesa.camera import Camera
from mesa.command_sync import CommandSync
from mesa.config import load_config
from mesa.confirmation import ConfirmationGate
from mesa.frame_edge import EdgeGuard, at_frame_edge
from mesa.gesture_commands import GestureHold
from mesa.gesture_detector import (CLOSED_FIST, OPEN_PALM, THUMB_DOWN, THUMB_UP,
                                   HandGestureDetector, ensure_gesture_model)
from mesa.mqtt_client import MesaMqtt
from mesa.overlay import OverlayState, draw_overlay, draw_skeleton
from mesa.pose_detector import PoseDetector, ensure_model
from mesa.voice import Voice
from mesa.posture_classifier import (Posture, PostureClassifier, PostureStateMachine,
                                     extract_observation)

WINDOW = "Mesa ajustavel"
log = logging.getLogger("main")


class Calibrator:
    """Coleta a altura dos ombros por alguns segundos e grava a média."""

    def __init__(self, duration_s: float):
        self.duration_s = duration_s
        self.which: Optional[str] = None   # "sitting" | "standing"
        self.started = 0.0
        self.samples: list[float] = []

    def start(self, which: str, now: float) -> None:
        self.which, self.started, self.samples = which, now, []

    def label(self) -> Optional[str]:
        return {"sitting": "SENTADO", "standing": "EM PÉ"}.get(self.which)

    def progress(self, now: float) -> float:
        return min(1.0, (now - self.started) / self.duration_s) if self.which else 0.0

    def feed(self, shoulder_y: Optional[float], now: float) -> Optional[tuple[str, Optional[float]]]:
        """Retorna (qual, média) ao terminar a coleta; média None se não houve amostras suficientes."""
        if not self.which:
            return None
        if shoulder_y is not None:
            self.samples.append(shoulder_y)
        if now - self.started < self.duration_s:
            return None
        which, samples = self.which, self.samples
        self.which = None
        if len(samples) < 5:
            return which, None
        return which, sum(samples) / len(samples)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default=str(Path(__file__).with_name("config.yaml")))
    ap.add_argument("--camera", type=int, help="sobrescreve camera.index")
    args = ap.parse_args()

    # Windows: fora de um console "de verdade" (painel Output do VS Code, tarefa, pipe)
    # o Python escreve em cp1252 e os acentos viram lixo. Força UTF-8.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    if int(cv2.__version__.split(".")[0]) < 5:
        print("AVISO: OpenCV < 5 não desenha acentos na janela. "
              "Rode: pip install -r requirements.txt", file=sys.stderr)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)-6s %(message)s", datefmt="%H:%M:%S")
    cfg = load_config(args.config)
    if args.camera is not None:
        cfg.camera.index = args.camera

    calib_path = cfg.path(cfg.calibration.file)
    calibration = Calibration.load(calib_path)
    cc = cfg.classifier
    auto_mode = cc.mode == "auto"
    if auto_mode:
        classifier = AutoPostureClassifier(
            stand_rise=cc.stand_rise, sit_rise=cc.sit_rise, learn_seconds=cc.learn_seconds,
            relearn_seconds=cc.relearn_seconds, forget_after_absent_s=cc.forget_after_absent_s,
            knee_sitting_max_deg=cc.knee_sitting_max_deg, knee_standing_min_deg=cc.knee_standing_min_deg)
        log.info("modo automático: a posição sentada é aprendida sozinha (sem calibração)")
    else:
        classifier = PostureClassifier(calibration, cc.hysteresis, cc.min_calibration_gap,
                                       cc.knee_sitting_max_deg, cc.knee_standing_min_deg)
        if classifier.calibrated:
            log.info("calibração carregada: sentado y=%.3f, em pé y=%.3f",
                     calibration.sitting_y, calibration.standing_y)
        else:
            log.info("sem calibração válida: use as teclas s / e")

    now = time.monotonic()
    machine = PostureStateMachine(cc.stable_seconds, cc.no_person_seconds, initial="OFF", now=now)
    sync = CommandSync(cfg.mqtt.resync_after_s)
    sync.set_desired("OFF")   # começa no estado seguro
    calibrator = Calibrator(cfg.calibration.sample_seconds)
    conf = cfg.confirmation
    gate = ConfirmationGate(conf.hold_seconds, conf.reminder_seconds, conf.enabled, initial="OFF")
    voice = Voice(cfg.voice.enabled, cfg.voice.voice, cfg.voice.rate)
    prompts = {"ON": conf.msg_up, "OFF": conf.msg_down}
    confirmed_msgs = {"ON": conf.msg_confirmed_up, "OFF": conf.msg_confirmed_down}

    detector = PoseDetector(ensure_model(cfg.pose.model, cfg.path(cfg.pose.model_dir)))
    gcfg, ecfg = cfg.gestures, cfg.edge
    hands = (HandGestureDetector(ensure_gesture_model(cfg.path(cfg.pose.model_dir)), conf.gesture_min_score)
             if conf.enabled or gcfg.enabled else None)
    hold = GestureHold((CLOSED_FIST, THUMB_UP, THUMB_DOWN), gcfg.hold_seconds)
    edge = EdgeGuard(ecfg.enter_seconds, ecfg.exit_seconds)
    camera = Camera(cfg.camera.index, cfg.camera.width, cfg.camera.height, cfg.camera.mirror)
    mqttc = MesaMqtt(cfg.mqtt)
    mqttc.start()

    stop = {"flag": False}
    signal.signal(signal.SIGINT, lambda *_: stop.__setitem__("flag", True))

    manual = False              # True = automático pausado (punho / polegar / teclas)
    learn_announced = False     # já falou "fique sentado..." neste aprendizado
    greeted_learned = False     # já falou "pronto, aprendi..."
    manual_state = "STOP"       # ON | OFF | STOP enquanto manual
    last_hb = float("-inf")
    seen_online_events = 0
    message: Optional[str] = None
    message_until = 0.0
    fps, fps_t, fps_n = 0.0, time.monotonic(), 0

    def flash(msg: str, now: float, secs: float = 4.0) -> None:
        nonlocal message, message_until
        message, message_until = msg, now + secs
        log.info(msg)

    def known_position() -> str:
        """Onde a mesa está, se o ESP32 souber; senão STOP (exige nova confirmação)."""
        return mqttc.esp_status if mqttc.esp_status in ("ON", "OFF") else "STOP"

    def pause(now: float) -> None:
        nonlocal manual, manual_state
        manual, manual_state = True, "STOP"
        gate.reset_to(gate.confirmed)   # descarta pedido pendente
        voice.say(gcfg.msg_pause)
        flash("PAUSADO: mesa parada. Polegar sobe/desce, punho volta ao automático", now, 6)

    def resume(now: float) -> None:
        nonlocal manual
        manual = False
        # a partir da posição em que a mesa ficou; se for desconhecida (parou no meio)
        # ou diferente da postura, o aviso + mão aberta aparece de novo
        gate.reset_to(known_position())
        voice.say(gcfg.msg_resume)
        flash("Controle AUTOMÁTICO", now)

    def manual_move(target: str, now: float) -> None:
        nonlocal manual, manual_state
        if edge.active:
            flash("Volte para o centro da imagem antes de mover a mesa", now)
            return
        manual, manual_state = True, target
        gate.reset_to(gate.confirmed)
        voice.say(confirmed_msgs[target])
        flash(f"Manual: {'SUBIR' if target == 'ON' else 'DESCER'} (punho = parar)", now)

    def toggle_pause(now: float) -> None:
        # punho: se algo pode estar andando -> para e pausa; se já está pausado e parado -> automático
        if manual and manual_state == "STOP":
            resume(now)
        else:
            pause(now)

    cv2.namedWindow(WINDOW, cv2.WINDOW_NORMAL)
    try:
        while not stop["flag"]:
            frame = camera.read()
            now = time.monotonic()
            if frame is None:
                frame = np.zeros((cfg.camera.height, cfg.camera.width, 3), np.uint8)
                landmarks = None
            else:
                landmarks = detector.detect(frame)

            h, w = frame.shape[:2]
            obs = extract_observation(landmarks, cfg.pose.min_visibility,
                                      cc.knee_min_visibility, aspect=w / h)
            posture = classifier.classify(obs, now)

            # --- aprendizado automático: avisos ---
            if auto_mode:
                if classifier.just_learned:
                    if not greeted_learned:
                        voice.say("Pronto. Aprendi sua posição sentada. Quando quiser, fique de pé.")
                        greeted_learned = True
                    flash("Posição sentada aprendida", now)
                    learn_announced = False
                elif (not classifier.calibrated and posture != Posture.ABSENT
                      and not learn_announced):
                    voice.say("Olá. Fique sentado normalmente por alguns segundos.")
                    learn_announced = True
                    greeted_learned = False
            machine.update(posture, now)

            # --- calibração ---
            done = calibrator.feed(obs.shoulder_y, now)
            if done:
                which, value = done
                if value is None:
                    flash("Calibração falhou: ombros não visíveis. Tente de novo.", now)
                else:
                    setattr(calibration, f"{which}_y", value)
                    calibration.save(calib_path)
                    classifier.reset()
                    nome = "SENTADO" if which == "sitting" else "EM PÉ"
                    flash(f"Calibrado {nome}: ombros em y={value:.3f}", now)
                    if calibration.sitting_y is not None and calibration.standing_y is not None \
                            and not classifier.calibrated:
                        flash("Calibração com pouca diferença entre sentado e em pé: refaça", now)
                    elif calibration.sitting_y is not None and calibration.standing_y is not None \
                            and calibration.standing_y > calibration.sitting_y:
                        flash("Atenção: em pé ficou ABAIXO de sentado. Refazer a calibração?", now)

            # --- gestos da mão ---
            gestures = frozenset()
            if hands is not None and camera.ok and obs.person and not calibrator.which:
                gestures = hands.detect(frame)
            palm_open = OPEN_PALM in gestures
            fired = hold.update(gestures if gcfg.enabled else (), now)
            if fired == CLOSED_FIST:
                toggle_pause(now)
            elif fired == THUMB_UP:
                manual_move("ON", now)
            elif fired == THUMB_DOWN:
                manual_move("OFF", now)

            # --- pessoa saindo pela borda da imagem -> PARA ---
            at_edge = ecfg.enabled and obs.person and at_frame_edge(landmarks, ecfg.margin)
            edge_ev = edge.update(at_edge, now)
            if edge_ev == "enter":
                if manual:
                    manual_state = "STOP"
                else:
                    gate.reset_to("STOP")
                voice.say(ecfg.msg_stop)
                flash("Saindo da imagem: mesa PARADA", now)
            elif edge_ev == "exit":
                if not manual:
                    gate.reset_to(known_position())
                voice.stop()
                flash("De volta ao centro", now)

            # --- confirmação pela mão aberta (só no automático) ---
            if not manual and not calibrator.which and not edge.active:
                events = gate.update(machine.state, palm_open, now, force=machine.absence_expired())
                for ev in events:
                    if ev.kind in ("prompt", "reminder"):
                        voice.say(prompts[ev.target])
                    elif ev.kind == "confirmed":
                        voice.say(confirmed_msgs[ev.target])
                        flash(f"Confirmado com a mão aberta: {ev.target}", now)
                    elif ev.kind == "cancelled":
                        voice.stop()
                        flash("Pedido de ajuste cancelado (postura voltou)", now)
                    elif ev.kind == "forced":
                        flash(f"Ninguém no quadro: {ev.target} automático", now)

            # --- comando desejado ---
            desired = manual_state if manual else gate.confirmed
            sync.set_desired(desired)
            if mqttc.esp_online_events != seen_online_events:
                seen_online_events = mqttc.esp_online_events
                sync.notify_esp_online()
            cmd = sync.tick(now, mqttc.connected, mqttc.esp_online(), mqttc.esp_status)
            if cmd:
                mqttc.publish_command(cmd)

            # heartbeat no próprio loop de vídeo: se o loop travar, o ESP32 para o motor
            if now - last_hb >= cfg.mqtt.heartbeat_interval_s:
                mqttc.publish_heartbeat()
                last_hb = now

            # --- desenho ---
            fps_n += 1
            if now - fps_t >= 1.0:
                fps, fps_t, fps_n = fps_n / (now - fps_t), now, 0
            if now > message_until:
                message = None

            draw_skeleton(frame, landmarks, cfg.pose.min_visibility)
            draw_overlay(frame, OverlayState(
                posture=posture,
                table_state=desired,
                candidate=machine.candidate,
                progress=machine.progress(),
                stable_seconds=cc.stable_seconds,
                absent_for=machine.absent_for(),
                no_person_seconds=cc.no_person_seconds,
                shoulder_y=obs.shoulder_y,
                knee_angle=obs.knee_angle,
                band=classifier.band(),
                calib_sitting=classifier.baseline_y if auto_mode else calibration.sitting_y,
                calib_standing=None if auto_mode else calibration.standing_y,
                calibrating=calibrator.label(),
                calib_progress=calibrator.progress(now),
                manual=manual,
                mqtt_connected=mqttc.connected,
                esp_conexao=mqttc.esp_conexao,
                esp_status=mqttc.esp_status,
                last_command=mqttc.last_command,
                last_command_age=(now - mqttc.last_command_at) if mqttc.last_command_at else None,
                message=message,
                camera_ok=camera.ok,
                fps=fps,
                prompt=(None if manual or edge.active or gate.pending is None
                        else prompts[gate.pending]),
                prompt_target=gate.pending,
                hold_progress=gate.hold_progress(),
                palm_open=palm_open,
                auto_mode=auto_mode,
                learning=classifier.learning_progress() if auto_mode else None,
                rise=classifier.last_rise if auto_mode else None,
                edge_margin=ecfg.margin if ecfg.enabled else None,
                edge_active=edge.active,
                gesture=hold.current,
                gesture_progress=hold.progress(),
                gestures_enabled=gcfg.enabled,
            ))
            cv2.imshow(WINDOW, frame)

            # --- teclado ---
            key = cv2.waitKey(1) & 0xFF
            if key in (ord("q"), 27):
                break
            if auto_mode and key == ord("r"):
                classifier.reset()
                gate.reset_to(gate.confirmed)
                learn_announced = False
                flash("Reaprendendo a posição sentada: fique sentado", now)
            elif not auto_mode and key == ord("s"):
                calibrator.start("sitting", now)
                flash("Calibrando SENTADO: fique sentado e parado", now, cfg.calibration.sample_seconds)
            elif not auto_mode and key == ord("e"):
                calibrator.start("standing", now)
                flash("Calibrando EM PÉ: fique em pé e parado", now, cfg.calibration.sample_seconds)
            elif key == ord("m"):
                if manual:
                    resume(now)
                else:
                    pause(now)
            elif key == ord(" "):
                pause(now)
            elif key == ord("1"):
                manual_move("ON", now)
            elif key == ord("0"):
                manual_move("OFF", now)

            if cv2.getWindowProperty(WINDOW, cv2.WND_PROP_VISIBLE) < 1:
                break   # janela fechada no X
    finally:
        log.info("encerrando: enviando %s", cfg.mqtt.on_exit)
        mqttc.stop(final_command=cfg.mqtt.on_exit)
        camera.release()
        detector.close()
        if hands is not None:
            hands.close()
        voice.stop()
        cv2.destroyAllWindows()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
