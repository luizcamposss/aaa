#pragma once
#include <Arduino.h>

// ---------- Pinos do motor ----------
// D26 = SUBIR, D25 = DESCER. Nunca ficam HIGH ao mesmo tempo (intertravamento).
// Repouso / estado seguro = os dois em LOW (motor parado).
constexpr uint8_t PIN_SUBIR  = 26;
constexpr uint8_t PIN_DESCER = 25;
// LED onboard do DOIT DevKit v1
constexpr uint8_t PIN_LED_STATUS = 2;
// Muitos módulos relé de 2 canais são "ativos em LOW" (o relé liga com o pino em LOW).
// Nesse caso troque para true: a lógica continua a mesma, só o nível elétrico inverte.
// Atenção: com relé ativo em LOW, entre o reset e o setup() o pino fica flutuando;
// veja a seção de ligação no README.
constexpr bool RELE_ATIVO_EM_LOW = false;

// ---------- Tempos do motor (ms) ----------
// Tempo que o pino fica acionado em cada movimento. Ajuste para o curso completo
// da sua mesa (cronometre de baixo até em cima) + uma pequena folga.
constexpr uint32_t TEMPO_SUBIDA_MS  = 15000;
constexpr uint32_t TEMPO_DESCIDA_MS = 15000;
// Pausa com o motor parado antes de inverter o sentido (protege motor/relés)
constexpr uint32_t PAUSA_REVERSAO_MS = 500;

// ---------- Tópicos MQTT ----------
// MQTT_TOPIC_PREFIX vem do secrets.h (ex.: "mesa-ajuste-xxxx" -> "mesa-ajuste-xxxx/comando")
#define TOPIC_COMANDO   MQTT_TOPIC_PREFIX "/comando"
#define TOPIC_HEARTBEAT MQTT_TOPIC_PREFIX "/heartbeat"
#define TOPIC_STATUS    MQTT_TOPIC_PREFIX "/status"
#define TOPIC_CONEXAO   MQTT_TOPIC_PREFIX "/conexao"

// ---------- Tempos de rede e segurança (ms) ----------
constexpr uint32_t HEARTBEAT_TIMEOUT_MS   = 5000;  // sem heartbeat -> para o motor
constexpr uint32_t WIFI_RETRY_MS          = 10000; // tempo dado a cada tentativa de Wi-Fi (associação + DHCP)
constexpr uint32_t MQTT_RETRY_MS          = 2000;  // intervalo entre tentativas de MQTT
constexpr uint16_t MQTT_SOCKET_TIMEOUT_S  = 2;     // limita o bloqueio do connect()
constexpr uint16_t MQTT_KEEPALIVE_S       = 10;
// Potência de transmissão do Wi-Fi. Valores menores reduzem o pico de corrente ao ligar
// o rádio (evita "Brownout detector was triggered" com cabo/porta USB fracos), ao custo
// de alcance. Opções: WIFI_POWER_19_5dBm (máx.), 15dBm, 11dBm, 8_5dBm, 5dBm, 2dBm.
#define WIFI_TX_POWER WIFI_POWER_19_5dBm
constexpr uint32_t LED_BLINK_MS           = 250;   // piscando = conectando
