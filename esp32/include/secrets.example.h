#pragma once
// Copie este arquivo para "secrets.h" (que está no .gitignore) e preencha.

#define WIFI_SSID     "nome-da-rede"
#define WIFI_PASSWORD "senha-da-rede"

// Broker MQTT público da HiveMQ (o mesmo do cliente web mqtt-dashboard.com)
#define MQTT_HOST     "broker.hivemq.com"
#define MQTT_PORT     1883

// Prefixo dos tópicos. O broker é PÚBLICO: qualquer um pode publicar em qualquer
// tópico, então use um prefixo único e difícil de adivinhar (e o mesmo no config.yaml do PC).
#define MQTT_TOPIC_PREFIX "mesa-ajuste-TROQUE-ISTO"

// Deixe vazios se o broker for anônimo (allow_anonymous true)
#define MQTT_USER     ""
#define MQTT_PASSWORD ""
