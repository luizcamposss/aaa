"""Cliente MQTT (paho-mqtt v2) que nunca bloqueia o loop de vídeo.

A conexão e as reconexões rodam na thread do próprio paho (connect_async + loop_start).
"""
from __future__ import annotations

import logging
import threading
import time
import uuid
from typing import Optional

import paho.mqtt.client as mqtt
from paho.mqtt.enums import CallbackAPIVersion

from .config import MqttConfig

log = logging.getLogger("mqtt")


class MesaMqtt:
    def __init__(self, cfg: MqttConfig):
        self.cfg = cfg
        self.t = cfg.topics
        self._lock = threading.Lock()
        self.connected = False
        self.esp_conexao: Optional[str] = None   # online / offline (retain)
        self.esp_status: Optional[str] = None    # ON / OFF / SUBINDO / DESCENDO / PARADA
        self.esp_online_events = 0               # incrementa a cada "online" recebido
        self.last_command: Optional[str] = None
        self.last_command_at: Optional[float] = None
        self.last_error: Optional[str] = None

        self.client = mqtt.Client(
            CallbackAPIVersion.VERSION2,
            client_id=f"{cfg.client_id}-{uuid.uuid4().hex[:10]}",  # único: o broker é compartilhado
            clean_session=True,
        )
        self.client.reconnect_delay_set(min_delay=1, max_delay=5)
        self.client.on_connect = self._on_connect
        self.client.on_disconnect = self._on_disconnect
        self.client.on_message = self._on_message

    # ---------- ciclo de vida ----------

    def start(self) -> None:
        if self.t.comando == "mesa/comando" and "hivemq" in self.cfg.host:
            log.warning("broker PÚBLICO sem prefixo de tópicos: qualquer pessoa pode mover a mesa. "
                        "Defina mqtt.topic_prefix em config.local.yaml")
        log.info("conectando ao broker %s:%d (em segundo plano)", self.cfg.host, self.cfg.port)
        self.client.connect_async(self.cfg.host, self.cfg.port, keepalive=self.cfg.keepalive)
        self.client.loop_start()

    def stop(self, final_command: Optional[str] = "STOP", timeout: float = 2.0) -> None:
        if final_command and self.connected:
            info = self.client.publish(self.t.comando, final_command, qos=1)
            try:
                info.wait_for_publish(timeout)
                log.info("comando final %s enviado", final_command)
            except (RuntimeError, ValueError) as e:
                log.warning("não foi possível enviar %s: %s", final_command, e)
        elif final_command:
            log.warning("broker desconectado: comando final %s NÃO enviado "
                        "(o watchdog do ESP32 para o motor em 5 s)", final_command)
        self._stopping = True
        self.client.disconnect()
        self.client.loop_stop()

    # ---------- publicação ----------

    def publish_command(self, command: str) -> bool:
        if not self.connected:
            return False
        info = self.client.publish(self.t.comando, command, qos=1)
        if info.rc != mqtt.MQTT_ERR_SUCCESS:
            return False
        self.last_command = command
        self.last_command_at = time.monotonic()
        log.info("-> %s %s", self.t.comando, command)
        return True

    def publish_heartbeat(self) -> None:
        if self.connected:
            self.client.publish(self.t.heartbeat, str(int(time.time())), qos=0)

    def esp_online(self) -> bool:
        return self.esp_conexao == "online"

    # ---------- callbacks (thread do paho) ----------

    def _on_connect(self, client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            self.last_error = str(reason_code)
            log.warning("conexão recusada: %s", reason_code)
            return
        self.connected = True
        self.last_error = None
        log.info("conectado ao broker")
        client.subscribe([(self.t.status, 1), (self.t.conexao, 1)])

    def _on_disconnect(self, client, userdata, flags, reason_code, properties):
        if self.connected:
            if getattr(self, "_stopping", False):
                log.info("desconectado do broker")
            else:
                log.warning("desconectado do broker (%s); reconectando...", reason_code)
        self.connected = False

    def _on_message(self, client, userdata, msg):
        payload = msg.payload.decode("utf-8", errors="replace").strip()
        with self._lock:
            if msg.topic == self.t.conexao:
                # mensagem ao vivo (não retida) = o ESP32 acabou de (re)conectar,
                # mesmo que o broker nem tenha percebido a queda
                if payload == "online" and (not msg.retain or self.esp_conexao != "online"):
                    self.esp_online_events += 1
                self.esp_conexao = payload
                log.info("ESP32 %s", payload)
            elif msg.topic == self.t.status:
                if payload != self.esp_status:
                    log.info("ESP32 status: %s", payload)
                self.esp_status = payload
