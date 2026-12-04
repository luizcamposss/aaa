"""Leitura do config.yaml com valores padrão."""
from __future__ import annotations

from dataclasses import dataclass, field, fields, is_dataclass
from pathlib import Path
from typing import Any

import yaml


@dataclass
class CameraConfig:
    index: int = 0
    width: int = 1280
    height: int = 720
    mirror: bool = True


@dataclass
class TopicsConfig:
    comando: str = "mesa/comando"
    heartbeat: str = "mesa/heartbeat"
    status: str = "mesa/status"
    conexao: str = "mesa/conexao"


@dataclass
class MqttConfig:
    host: str = "broker.hivemq.com"
    topic_prefix: str = ""   # se definido, os tópicos viram "<prefixo>/comando" etc.
    port: int = 1883
    client_id: str = "mesa-pc"
    keepalive: int = 30
    heartbeat_interval_s: float = 1.0
    resync_after_s: float = 2.0
    on_exit: str = "STOP"
    topics: TopicsConfig = field(default_factory=TopicsConfig)


@dataclass
class PoseConfig:
    model: str = "lite"
    model_dir: str = "models"
    min_visibility: float = 0.5


@dataclass
class ClassifierConfig:
    mode: str = "auto"               # auto (aprende sozinho) | calibrated (teclas s/e)
    stand_rise: float = 0.7          # auto: subida (em larguras de ombro) para "em pé"
    sit_rise: float = 0.4            # auto: abaixo disso volta a "sentado"
    learn_seconds: float = 2.0       # auto: tempo para aprender a posição sentada
    relearn_seconds: float = 5.0     # auto: ombros bem abaixo da base por este tempo -> reaprende
    forget_after_absent_s: float = 60.0  # auto: ausência longa -> esquece a base
    stable_seconds: float = 3.0
    no_person_seconds: float = 5.0
    hysteresis: float = 0.15
    min_calibration_gap: float = 0.03
    knee_min_visibility: float = 0.7
    knee_sitting_max_deg: float = 130.0
    knee_standing_min_deg: float = 160.0


@dataclass
class CalibrationConfig:
    file: str = "calibration.json"
    sample_seconds: float = 2.0


@dataclass
class ConfirmationConfig:
    enabled: bool = True
    hold_seconds: float = 0.8
    reminder_seconds: float = 20.0
    gesture_min_score: float = 0.6
    msg_up: str = "Você ficou de pé. Abra a mão para subir a mesa."
    msg_down: str = ("Você sentou. Ajuste a coluna na cadeira, com as costas apoiadas no encosto. "
                     "Depois, abra a mão para descer a mesa.")
    msg_confirmed_up: str = "Subindo a mesa."
    msg_confirmed_down: str = "Descendo a mesa."


@dataclass
class GesturesConfig:
    # punho fechado = para a mesa e pausa/retoma o automático; polegar = sobe/desce (manual)
    enabled: bool = True
    hold_seconds: float = 1.0
    msg_pause: str = ("Mesa parada. Controle automático pausado. Polegar para cima sobe, "
                      "polegar para baixo desce. Feche a mão de novo para voltar ao automático.")
    msg_resume: str = "Controle automático ligado."


@dataclass
class EdgeConfig:
    # pessoa saindo pela lateral (ou pela parte de baixo) da imagem -> a mesa para
    enabled: bool = True
    margin: float = 0.04          # faixa da borda, em fração da largura/altura da imagem
    enter_seconds: float = 0.2
    exit_seconds: float = 1.0
    msg_stop: str = "Você está saindo da imagem. Mesa parada. Volte para o centro."


@dataclass
class VoiceConfig:
    enabled: bool = True
    voice: str = "pt-BR"
    rate: int = 0


@dataclass
class Config:
    camera: CameraConfig = field(default_factory=CameraConfig)
    mqtt: MqttConfig = field(default_factory=MqttConfig)
    pose: PoseConfig = field(default_factory=PoseConfig)
    classifier: ClassifierConfig = field(default_factory=ClassifierConfig)
    calibration: CalibrationConfig = field(default_factory=CalibrationConfig)
    confirmation: ConfirmationConfig = field(default_factory=ConfirmationConfig)
    gestures: GesturesConfig = field(default_factory=GesturesConfig)
    edge: EdgeConfig = field(default_factory=EdgeConfig)
    voice: VoiceConfig = field(default_factory=VoiceConfig)
    base_dir: Path = Path(".")

    def path(self, p: str) -> Path:
        """Resolve um caminho relativo à pasta do config.yaml."""
        pp = Path(p)
        return pp if pp.is_absolute() else self.base_dir / pp


def _apply(obj: Any, data: dict, where: str) -> None:
    valid = {f.name: f for f in fields(obj)}
    for key, value in (data or {}).items():
        if key not in valid:
            raise ValueError(f"config: chave desconhecida '{where}{key}'")
        current = getattr(obj, key)
        if is_dataclass(current):
            if not isinstance(value, dict):
                raise ValueError(f"config: '{where}{key}' deve ser uma seção")
            _apply(current, value, f"{where}{key}.")
        else:
            # converte para o tipo do valor padrão (ex.: "1883" -> 1883)
            setattr(obj, key, type(current)(value) if current is not None else value)


def load_config(path: str | Path) -> Config:
    """Lê config.yaml e, se existir ao lado, config.local.yaml (fora do git, para segredos
    como o prefixo dos tópicos), que sobrescreve as chaves que definir."""
    path = Path(path)
    cfg = Config(base_dir=path.resolve().parent)
    for p in (path, path.with_name(path.stem + ".local" + path.suffix)):
        if p.exists():
            with p.open(encoding="utf-8") as f:
                data = yaml.safe_load(f) or {}
            _apply(cfg, data, "")
    cfg.classifier.mode = cfg.classifier.mode.lower()
    if cfg.classifier.mode not in ("auto", "calibrated"):
        raise ValueError("config: classifier.mode deve ser auto ou calibrated")
    cfg.mqtt.on_exit = cfg.mqtt.on_exit.upper()
    prefix = cfg.mqtt.topic_prefix.strip("/")
    if prefix:
        t = cfg.mqtt.topics
        t.comando, t.heartbeat, t.status, t.conexao = (
            f"{prefix}/comando", f"{prefix}/heartbeat", f"{prefix}/status", f"{prefix}/conexao")
    if cfg.mqtt.on_exit not in ("STOP", "OFF"):
        raise ValueError("config: mqtt.on_exit deve ser STOP ou OFF")
    return cfg
