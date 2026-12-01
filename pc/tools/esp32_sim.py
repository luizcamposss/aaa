"""Simulador do firmware do ESP32 via MQTT — para testar o lado PC sem hardware.

Reproduz o contrato do firmware: pulso temporizado em SUBIR/DESCER, intertravamento,
watchdog de heartbeat (para o motor), Last Will e status com retain.

Uso:  python tools/esp32_sim.py --prefix <mqtt.topic_prefix> [--curso 15]
"""
from __future__ import annotations

import argparse
import threading
import time

import paho.mqtt.client as mqtt
import uuid
from paho.mqtt.enums import CallbackAPIVersion

T = {k: f"mesa/{k}" for k in ("comando", "heartbeat", "status", "conexao")}


class SimMesa:
    def __init__(self, curso_s: float, heartbeat_timeout_s: float, pausa_s: float, client):
        self.curso_s = curso_s
        self.hb_timeout = heartbeat_timeout_s
        self.pausa_s = pausa_s
        self.client = client
        self.lock = threading.Lock()
        self.movimento = "PARADO"     # PARADO | SUBINDO | DESCENDO
        self.posicao = "DESCONHECIDA"  # ALTA | BAIXA | DESCONHECIDA
        self.pendente = "PARADO"
        self.inicio = 0.0
        self.parado_desde = time.monotonic()
        self.ultimo_hb = 0.0
        self.hb_expirado = True

    def status(self) -> str:
        m = self.movimento if self.movimento != "PARADO" else self.pendente
        if m != "PARADO":
            return m
        return {"ALTA": "ON", "BAIXA": "OFF"}.get(self.posicao, "PARADA")

    def pub_status(self):
        st = self.status()
        self.client.publish(T["status"], st, qos=0, retain=True)
        print(f"[SIM] status -> {st}   (D26={'H' if self.movimento == 'SUBINDO' else 'L'} "
              f"D25={'H' if self.movimento == 'DESCENDO' else 'L'})")

    def hb(self):
        self.ultimo_hb = time.monotonic()
        if self.hb_expirado:
            self.hb_expirado = False
            print("[SIM] heartbeat recebido, controle liberado")

    def parar(self, motivo):
        mov = self.movimento != "PARADO" or self.pendente != "PARADO"
        if self.movimento != "PARADO":
            self.posicao = "DESCONHECIDA"
            self.parado_desde = time.monotonic()
        self.movimento = self.pendente = "PARADO"
        if mov:
            print(f"[SIM] motor PARADO ({motivo})")
            self.pub_status()

    def solicitar(self, m):
        alvo = "ALTA" if m == "SUBINDO" else "BAIXA"
        if self.movimento == m or self.pendente == m:
            return
        if self.movimento == "PARADO" and self.pendente == "PARADO" and self.posicao == alvo:
            return
        if self.movimento != "PARADO":
            self.parar("reversao")
        self.pendente = m

    def comando(self, msg):
        with self.lock:
            print(f"[SIM] comando: {msg}")
            if msg == "ON":
                self.hb(); self.solicitar("SUBINDO")
            elif msg == "OFF":
                self.hb(); self.solicitar("DESCENDO")
            elif msg == "STOP":
                self.parar("comando STOP")
            self.pub_status()

    def tick(self):
        with self.lock:
            agora = time.monotonic()
            if not self.hb_expirado and agora - self.ultimo_hb >= self.hb_timeout:
                self.hb_expirado = True
                print(f"[SIM] sem heartbeat ha {agora - self.ultimo_hb:.1f}s -> estado seguro")
                self.parar("timeout de heartbeat")
            if self.movimento == "PARADO" and self.pendente != "PARADO":
                if agora - self.parado_desde >= self.pausa_s:
                    self.movimento, self.pendente, self.inicio = self.pendente, "PARADO", agora
                    self.posicao = "DESCONHECIDA"
                    self.pub_status()
            elif self.movimento != "PARADO" and agora - self.inicio >= self.curso_s:
                self.posicao = "ALTA" if self.movimento == "SUBINDO" else "BAIXA"
                self.movimento, self.parado_desde = "PARADO", agora
                print(f"[SIM] curso concluido, mesa {self.posicao}")
                self.pub_status()


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--host", default="broker.hivemq.com")
    ap.add_argument("--prefix", default="", help="mesmo mqtt.topic_prefix do config.yaml")
    ap.add_argument("--port", type=int, default=1883)
    ap.add_argument("--curso", type=float, default=15.0, help="tempo de curso em segundos")
    ap.add_argument("--hb-timeout", type=float, default=5.0)
    ap.add_argument("--pausa", type=float, default=0.5)
    args = ap.parse_args()
    if args.prefix:
        T.update({k: f"{args.prefix.strip('/')}/{k}" for k in T})

    client = mqtt.Client(CallbackAPIVersion.VERSION2, client_id=f"mesa-esp32-sim-{uuid.uuid4().hex[:8]}")
    client.will_set(T["conexao"], "offline", qos=1, retain=True)
    sim = SimMesa(args.curso, args.hb_timeout, args.pausa, client)

    def on_connect(c, u, f, rc, p):
        print(f"[SIM] conectado ao broker ({rc})")
        c.publish(T["conexao"], "online", qos=1, retain=True)
        c.subscribe([(T["comando"], 1), (T["heartbeat"], 0)])
        sim.pub_status()

    def on_message(c, u, msg):
        payload = msg.payload.decode(errors="replace").strip().upper()
        if msg.topic == T["heartbeat"]:
            with sim.lock:
                sim.hb()
        else:
            sim.comando(payload)

    client.on_connect = on_connect
    client.on_message = on_message
    client.connect(args.host, args.port, keepalive=10)
    client.loop_start()
    print("[SIM] rodando. Ctrl+C para sair (sem enviar 'offline': o broker usa o Last Will)")
    try:
        while True:
            sim.tick()
            time.sleep(0.05)
    except KeyboardInterrupt:
        pass
    finally:
        client.loop_stop()
        client.socket().close() if client.socket() else None  # queda "suja" -> Last Will


if __name__ == "__main__":
    main()
