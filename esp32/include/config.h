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

// ---------- Chaves de fim de curso (opcionais) ----------
// Chave NA (normalmente aberta) entre o pino e o GND; acionada = LOW (pull-up interno).
// Ao tocar a chave no sentido do movimento, o motor para na hora e a posição fica conhecida.
// Sem chaves ligadas os pinos ficam em HIGH (não acionado) e vale só o tempo abaixo.
constexpr bool     USAR_FIM_DE_CURSO     = true;
constexpr uint8_t  PIN_FIM_TOPO          = 32;   // mesa no alto
constexpr uint8_t  PIN_FIM_BASE          = 33;   // mesa embaixo
constexpr uint32_t FIM_CURSO_DEBOUNCE_MS = 30;

// ---------- Tempos do motor (ms) ----------
// Tempo que o pino fica acionado em cada movimento. Ajuste para o curso completo
// da sua mesa (cronometre de baixo até em cima) + uma pequena folga.
// Com chaves de fim de curso, este tempo vira só um limite de segurança.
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
constexpr uint16_t MQTT_SOCKET_TIMEOUT_S  = 5;     // broker na internet: folga para o CONNACK
constexpr uint16_t MQTT_KEEPALIVE_S       = 30;    // 1 ping perdido nao derruba; a seguranca vem do watchdog de heartbeat (5 s)
// Potência de transmissão do Wi-Fi. Valores menores reduzem o pico de corrente ao ligar
// o rádio (evita "Brownout detector was triggered" com cabo/porta USB fracos), ao custo
// de alcance. Opções: WIFI_POWER_19_5dBm (máx.), 15dBm, 11dBm, 8_5dBm, 5dBm, 2dBm.
#define WIFI_TX_POWER WIFI_POWER_19_5dBm
constexpr uint32_t LED_BLINK_MS           = 250;   // piscando = conectando
