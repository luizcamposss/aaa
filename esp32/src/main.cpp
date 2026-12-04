// Firmware da mesa ajustável
// Recebe ON/OFF/STOP via MQTT e aciona o motor da mesa por tempo (ou até a chave de fim de curso):
//   ON  -> D26 (SUBIR)  acionado por TEMPO_SUBIDA_MS
//   OFF -> D25 (DESCER) acionado por TEMPO_DESCIDA_MS
// Os dois pinos nunca ficam ativos juntos. Estado seguro = ambos LOW (motor parado).
//
// Tópicos (todos com o prefixo MQTT_TOPIC_PREFIX/):
//   mesa/comando   (sub)  ON | OFF | STOP
//   mesa/heartbeat (sub)  qualquer payload, a cada ~1 s
//   mesa/status    (pub)  ON | OFF | SUBINDO | DESCENDO | PARADA   (retain)
//                         ON = mesa alta, OFF = mesa baixa,
//                         PARADA = motor parado com posição desconhecida
//   mesa/conexao   (pub)  online | offline  (retain, offline = Last Will)

#include <Arduino.h>
#include <WiFi.h>
#include <PubSubClient.h>

#include "secrets.h"  // antes do config.h: define MQTT_TOPIC_PREFIX
#include "config.h"

static WiFiClient wifiClient;
static PubSubClient mqtt(wifiClient);

// ---------------------------------------------------------------------------
// Estado do motor
// ---------------------------------------------------------------------------

enum class Movimento { PARADO, SUBINDO, DESCENDO };
enum class Posicao { DESCONHECIDA, ALTA, BAIXA };

static Movimento movimento = Movimento::PARADO;
static Posicao posicao = Posicao::DESCONHECIDA;  // sem sensor: só sabemos depois de um curso completo
static Movimento pendente = Movimento::PARADO;   // movimento aguardando a pausa de reversão
static uint32_t inicioMovimentoMs = 0;
static uint32_t paradoDesdeMs = 0;

static uint32_t ultimoHeartbeatMs = 0;
static bool heartbeatExpirado = true;  // começa expirado: sem PC, o motor não se move

// Inicializados "no passado" para a primeira tentativa ser imediata (aritmética unsigned)
static uint32_t ultimaTentativaWifiMs = 0u - WIFI_RETRY_MS;
static uint32_t ultimaTentativaMqttMs = 0u - MQTT_RETRY_MS;
static bool wifiIniciado = false;
static wl_status_t ultimoStatusWifi = WL_IDLE_STATUS;

static char clientId[32];

static void escreverSaida(uint8_t pino, bool ativo) {
  bool nivel = RELE_ATIVO_EM_LOW ? !ativo : ativo;
  digitalWrite(pino, nivel ? HIGH : LOW);
}

// Única função que mexe nos pinos do motor: garante o intertravamento
static void aplicarSaidas(Movimento m) {
  // Sempre desliga primeiro, depois liga só o necessário
  escreverSaida(PIN_SUBIR, false);
  escreverSaida(PIN_DESCER, false);
  if (m == Movimento::SUBINDO) escreverSaida(PIN_SUBIR, true);
  if (m == Movimento::DESCENDO) escreverSaida(PIN_DESCER, true);
}

// ---------------------------------------------------------------------------
// Chaves de fim de curso (com debounce)
// ---------------------------------------------------------------------------

struct ChaveFim {
  uint8_t pino;
  const char *nome;
  bool acionada;        // estado estável (após debounce)
  bool leituraAnterior;
  uint32_t mudouEmMs;
};

static ChaveFim fimTopo = {PIN_FIM_TOPO, "TOPO", false, false, 0};
static ChaveFim fimBase = {PIN_FIM_BASE, "BASE", false, false, 0};

static void lerChave(ChaveFim &c) {
  if (!USAR_FIM_DE_CURSO) return;
  bool leitura = digitalRead(c.pino) == LOW;  // NA para o GND, pull-up interno
  uint32_t agora = millis();
  if (leitura != c.leituraAnterior) {
    c.leituraAnterior = leitura;
    c.mudouEmMs = agora;
  } else if (leitura != c.acionada && agora - c.mudouEmMs >= FIM_CURSO_DEBOUNCE_MS) {
    c.acionada = leitura;
    Serial.printf("[FIM] chave %s %s\n", c.nome, leitura ? "ACIONADA" : "liberada");
  }
}

static const char *textoStatus() {
  switch (movimento) {
    case Movimento::SUBINDO:  return "SUBINDO";
    case Movimento::DESCENDO: return "DESCENDO";
    default: break;
  }
  if (pendente == Movimento::SUBINDO) return "SUBINDO";
  if (pendente == Movimento::DESCENDO) return "DESCENDO";
  switch (posicao) {
    case Posicao::ALTA:  return "ON";
    case Posicao::BAIXA: return "OFF";
    default:             return "PARADA";
  }
}

static void publicarStatus() {
  if (!mqtt.connected()) return;
  const char *payload = textoStatus();
  bool ok = mqtt.publish(TOPIC_STATUS, payload, true);
  Serial.printf("[MQTT] status -> %s%s\n", payload, ok ? "" : " (FALHOU)");
}

static void pararMotor(const char *motivo) {
  bool estavaMovendo = movimento != Movimento::PARADO || pendente != Movimento::PARADO;
  if (movimento != Movimento::PARADO) {
    // Interrompido no meio do curso: não sabemos mais onde a mesa está
    posicao = Posicao::DESCONHECIDA;
    paradoDesdeMs = millis();
  }
  movimento = Movimento::PARADO;
  pendente = Movimento::PARADO;
  aplicarSaidas(Movimento::PARADO);
  if (estavaMovendo) {
    Serial.printf("[MESA] motor PARADO, D%u e D%u em LOW (%s)\n", PIN_SUBIR, PIN_DESCER, motivo);
    publicarStatus();
  }
}

static void iniciarMovimento(Movimento m) {
  movimento = m;
  pendente = Movimento::PARADO;
  inicioMovimentoMs = millis();
  posicao = Posicao::DESCONHECIDA;
  aplicarSaidas(m);
  if (m == Movimento::SUBINDO)
    Serial.printf("[MESA] SUBINDO: D%u HIGH por %lu ms\n", PIN_SUBIR, (unsigned long)TEMPO_SUBIDA_MS);
  else
    Serial.printf("[MESA] DESCENDO: D%u HIGH por %lu ms\n", PIN_DESCER, (unsigned long)TEMPO_DESCIDA_MS);
  publicarStatus();
}

// Pede um movimento (vindo de comando ON/OFF)
static void solicitarMovimento(Movimento m) {
  Posicao alvo = (m == Movimento::SUBINDO) ? Posicao::ALTA : Posicao::BAIXA;

  if (movimento == m || pendente == m) {
    Serial.println("[MESA] ja esta indo nesse sentido, ignorado");
    return;
  }
  if (movimento == Movimento::PARADO && pendente == Movimento::PARADO && posicao == alvo) {
    Serial.println("[MESA] ja esta na posicao pedida, ignorado");
    return;
  }
  ChaveFim &limite = (m == Movimento::SUBINDO) ? fimTopo : fimBase;
  if (limite.acionada) {
    if (movimento != Movimento::PARADO) pararMotor("reversao");
    posicao = alvo;
    Serial.printf("[FIM] chave %s ja acionada, nao move\n", limite.nome);
    return;
  }

  if (movimento != Movimento::PARADO) {
    // Sentido oposto em andamento: para, espera a pausa e só então inverte
    pararMotor("reversao");
  }
  pendente = m;  // o status é publicado por quem chamou
}

// Chamado no loop: timers de fim de curso e de reversão
static void cuidarMotor() {
  uint32_t agora = millis();
  lerChave(fimTopo);
  lerChave(fimBase);

  // Fim de curso: para na hora, no sentido do movimento (o outro sentido continua livre)
  if (movimento == Movimento::SUBINDO && fimTopo.acionada) {
    movimento = Movimento::PARADO;
    paradoDesdeMs = agora;
    aplicarSaidas(Movimento::PARADO);
    posicao = Posicao::ALTA;
    Serial.println("[FIM] TOPO alcancado, mesa ALTA");
    publicarStatus();
    return;
  }
  if (movimento == Movimento::DESCENDO && fimBase.acionada) {
    movimento = Movimento::PARADO;
    paradoDesdeMs = agora;
    aplicarSaidas(Movimento::PARADO);
    posicao = Posicao::BAIXA;
    Serial.println("[FIM] BASE alcancada, mesa BAIXA");
    publicarStatus();
    return;
  }
  // Parada com uma chave acionada: a posição é conhecida
  if (movimento == Movimento::PARADO && pendente == Movimento::PARADO) {
    Posicao p = fimTopo.acionada ? Posicao::ALTA : fimBase.acionada ? Posicao::BAIXA : posicao;
    if (p != posicao) {
      posicao = p;
      publicarStatus();
    }
  }

  if (movimento == Movimento::PARADO && pendente != Movimento::PARADO) {
    if (agora - paradoDesdeMs >= PAUSA_REVERSAO_MS) iniciarMovimento(pendente);
    return;
  }

  if (movimento == Movimento::SUBINDO && agora - inicioMovimentoMs >= TEMPO_SUBIDA_MS) {
    movimento = Movimento::PARADO;
    paradoDesdeMs = agora;
    aplicarSaidas(Movimento::PARADO);
    posicao = Posicao::ALTA;
    Serial.println("[MESA] subida concluida, mesa ALTA");
    publicarStatus();
  } else if (movimento == Movimento::DESCENDO && agora - inicioMovimentoMs >= TEMPO_DESCIDA_MS) {
    movimento = Movimento::PARADO;
    paradoDesdeMs = agora;
    aplicarSaidas(Movimento::PARADO);
    posicao = Posicao::BAIXA;
    Serial.println("[MESA] descida concluida, mesa BAIXA");
    publicarStatus();
  }
}

// ---------------------------------------------------------------------------
// Heartbeat / segurança
// ---------------------------------------------------------------------------

static void registrarHeartbeat() {
  ultimoHeartbeatMs = millis();
  if (heartbeatExpirado) {
    heartbeatExpirado = false;
    Serial.println("[SEG] heartbeat recebido, controle liberado");
  }
}

// Sem heartbeat por HEARTBEAT_TIMEOUT_MS -> para o motor (estado seguro)
static void verificarHeartbeat() {
  if (heartbeatExpirado) return;
  if (millis() - ultimoHeartbeatMs >= HEARTBEAT_TIMEOUT_MS) {
    heartbeatExpirado = true;
    Serial.printf("[SEG] sem heartbeat ha %lu ms -> estado seguro\n",
                  (unsigned long)(millis() - ultimoHeartbeatMs));
    pararMotor("timeout de heartbeat");
  }
}

// ---------------------------------------------------------------------------
// MQTT
// ---------------------------------------------------------------------------

static void aoReceberMensagem(char *topic, byte *payload, unsigned int length) {
  // Copia e normaliza o payload (sem espaços, maiúsculo)
  char msg[16];
  unsigned int n = 0;
  for (unsigned int i = 0; i < length && n < sizeof(msg) - 1; i++) {
    char c = (char)payload[i];
    if (c == ' ' || c == '\r' || c == '\n' || c == '\t') continue;
    msg[n++] = (char)toupper((unsigned char)c);
  }
  msg[n] = '\0';

  if (strcmp(topic, TOPIC_HEARTBEAT) == 0) {
    registrarHeartbeat();
    return;
  }

  if (strcmp(topic, TOPIC_COMANDO) == 0) {
    Serial.printf("[MQTT] comando recebido: '%s'\n", msg);
    if (strcmp(msg, "ON") == 0) {
      registrarHeartbeat();  // um comando também prova que o PC está vivo
      solicitarMovimento(Movimento::SUBINDO);
    } else if (strcmp(msg, "OFF") == 0) {
      registrarHeartbeat();
      solicitarMovimento(Movimento::DESCENDO);
    } else if (strcmp(msg, "STOP") == 0) {
      pararMotor("comando STOP");
    } else {
      Serial.println("[MQTT] comando ignorado (esperado ON, OFF ou STOP)");
    }
    publicarStatus();  // confirma o estado mesmo sem mudança (ajuda o PC a ressincronizar)
  }
}

static void tentarConectarMqtt() {
  Serial.printf("[MQTT] conectando em %s:%d como %s...\n", MQTT_HOST, MQTT_PORT, clientId);

  const char *user = strlen(MQTT_USER) ? MQTT_USER : nullptr;
  const char *pass = strlen(MQTT_PASSWORD) ? MQTT_PASSWORD : nullptr;

  bool ok = mqtt.connect(clientId, user, pass,
                         TOPIC_CONEXAO, 1, true, "offline",  // Last Will
                         true);                               // clean session
  if (!ok) {
    Serial.printf("[MQTT] falhou (rc=%d), nova tentativa em %lu ms\n", mqtt.state(),
                  (unsigned long)MQTT_RETRY_MS);
    return;
  }

  Serial.println("[MQTT] conectado");
  mqtt.publish(TOPIC_CONEXAO, "online", true);
  mqtt.subscribe(TOPIC_COMANDO, 1);
  mqtt.subscribe(TOPIC_HEARTBEAT, 0);
  publicarStatus();
}

// ---------------------------------------------------------------------------
// Wi-Fi (não bloqueante)
// ---------------------------------------------------------------------------

static void cuidarWifi() {
  wl_status_t st = WiFi.status();

  if (st != ultimoStatusWifi) {
    if (st == WL_CONNECTED) {
      Serial.printf("[WIFI] conectado, IP %s, RSSI %d dBm\n",
                    WiFi.localIP().toString().c_str(), WiFi.RSSI());
    } else if (ultimoStatusWifi == WL_CONNECTED) {
      Serial.printf("[WIFI] conexao perdida (status %d)\n", st);
      wifiClient.stop();                 // descarta o socket MQTT antigo
      ultimaTentativaWifiMs = millis();  // dá tempo ao driver antes de reiniciar
    }
    ultimoStatusWifi = st;
  }

  if (st == WL_CONNECTED) return;

  uint32_t agora = millis();
  if (agora - ultimaTentativaWifiMs < WIFI_RETRY_MS) return;
  ultimaTentativaWifiMs = agora;

  Serial.printf("[WIFI] conectando em '%s'...\n", WIFI_SSID);
  if (wifiIniciado) WiFi.disconnect();
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  WiFi.setTxPower(WIFI_TX_POWER);  // reaplica: alguns cores resetam a potência no begin()
  wifiIniciado = true;
}

static void cuidarMqtt() {
  if (WiFi.status() != WL_CONNECTED) return;

  if (mqtt.connected()) {
    mqtt.loop();
    return;
  }

  uint32_t agora = millis();
  if (agora - ultimaTentativaMqttMs < MQTT_RETRY_MS) return;
  ultimaTentativaMqttMs = agora;
  tentarConectarMqtt();
}

// ---------------------------------------------------------------------------
// LED de status: piscando = conectando, aceso = Wi-Fi + MQTT ok
// ---------------------------------------------------------------------------

static void atualizarLed() {
  static bool estadoAnterior = false;
  bool conectado = WiFi.status() == WL_CONNECTED && mqtt.connected();
  if (conectado != estadoAnterior) {
    estadoAnterior = conectado;
    if (!conectado) Serial.println("[MQTT] desconectado");
  }
  bool aceso = conectado ? true : ((millis() / LED_BLINK_MS) % 2 == 0);
  digitalWrite(PIN_LED_STATUS, aceso ? HIGH : LOW);
}

// ---------------------------------------------------------------------------

void setup() {
  // Primeira coisa: motor parado (os dois pinos inativos)
  aplicarSaidas(Movimento::PARADO);
  pinMode(PIN_SUBIR, OUTPUT);
  pinMode(PIN_DESCER, OUTPUT);
  aplicarSaidas(Movimento::PARADO);
  pinMode(PIN_LED_STATUS, OUTPUT);
  digitalWrite(PIN_LED_STATUS, LOW);
  if (USAR_FIM_DE_CURSO) {
    pinMode(PIN_FIM_TOPO, INPUT_PULLUP);
    pinMode(PIN_FIM_BASE, INPUT_PULLUP);
  }
  paradoDesdeMs = millis();

  Serial.begin(115200);
  delay(50);
  Serial.println();
  Serial.println("==============================");
  Serial.println(" Mesa ajustavel - ESP32 / MQTT");
  Serial.println("==============================");
  Serial.printf("[MESA] D%u (subir) e D%u (descer) inativos, motor parado\n", PIN_SUBIR, PIN_DESCER);
  Serial.printf("[MESA] curso: subida %lu ms, descida %lu ms\n",
                (unsigned long)TEMPO_SUBIDA_MS, (unsigned long)TEMPO_DESCIDA_MS);
  if (USAR_FIM_DE_CURSO)
    Serial.printf("[FIM] chaves de fim de curso: topo D%u, base D%u (NA para o GND)\n",
                  PIN_FIM_TOPO, PIN_FIM_BASE);

  uint8_t mac[6];
  WiFi.macAddress(mac);
  snprintf(clientId, sizeof(clientId), "mesa-esp32-%02X%02X%02X", mac[3], mac[4], mac[5]);

  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(false);  // a reconexão é feita por cuidarWifi()
  WiFi.setSleep(false);          // menor latência no MQTT
  WiFi.setTxPower(WIFI_TX_POWER); // menor pico de corrente (veja config.h)

  mqtt.setServer(MQTT_HOST, MQTT_PORT);
  mqtt.setCallback(aoReceberMensagem);
  mqtt.setKeepAlive(MQTT_KEEPALIVE_S);
  mqtt.setSocketTimeout(MQTT_SOCKET_TIMEOUT_S);
}

void loop() {
  cuidarWifi();
  cuidarMqtt();
  verificarHeartbeat();
  cuidarMotor();
  atualizarLed();
}
