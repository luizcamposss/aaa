# Mesa ajustável por visão computacional + ESP32 via MQTT

A webcam do PC detecta se você está **sentado** ou **em pé**. O PC publica um comando
via MQTT e o ESP32 aciona o motor da mesa:

```
PC (Python + OpenCV + MediaPipe Pose) ──MQTT──► broker.hivemq.com ──MQTT──► ESP32
                                              (broker público, o do mqtt-dashboard.com)
                                                                         D26 = SUBIR
                                                                         D25 = DESCER
```

| Comando  | O que o ESP32 faz |
|----------|-------------------|
| `ON`     | aciona **D26 (subir)** por `TEMPO_SUBIDA_MS` (padrão 15 s) |
| `OFF`    | aciona **D25 (descer)** por `TEMPO_DESCIDA_MS` (padrão 15 s) |
| `STOP`   | para o motor na hora (os dois pinos em LOW) |

- D26 e D25 **nunca** ficam ativos juntos. Ao inverter o sentido, o motor para por 0,5 s antes.
- **Estado seguro = motor parado** (D26 e D25 em LOW). É assim que o ESP32 liga, e é para
  esse estado que ele vai se ficar 5 s sem heartbeat do PC.

## Estrutura

```
├── esp32/        firmware (PlatformIO, Arduino, PubSubClient)
│   ├── include/config.h            pinos, tempos de curso, tópicos
│   ├── include/secrets.example.h   modelo de credenciais (copie para secrets.h)
│   └── src/main.cpp
├── pc/           visão computacional (Python)
│   ├── main.py                     programa principal
│   ├── config.yaml                 configuração
│   ├── mesa/                       camera, pose_detector, posture_classifier,
│   │                               calibration, command_sync, mqtt_client, overlay, config
│   ├── tools/esp32_sim.py          simulador do ESP32 (testa o PC sem hardware)
│   └── tests/                      pytest
└── README.md
```

## Contrato MQTT

Broker: **`broker.hivemq.com:1883`**, o broker público da HiveMQ, o mesmo usado pelo cliente
web do [mqtt-dashboard.com](http://www.mqtt-dashboard.com). Não precisa instalar nada, e PC
e ESP32 não precisam estar na mesma rede, só ter acesso à internet.

> **Broker público = qualquer pessoa pode ler e publicar em qualquer tópico.** Por isso todos
> os tópicos usam um **prefixo único** (`<prefixo>/comando` etc.), definido em
> `MQTT_TOPIC_PREFIX` (`esp32/include/secrets.h`) e `mqtt.topic_prefix` (`pc/config.local.yaml`). Os dois arquivos ficam **fora do git**.
> Os dois precisam ser **iguais**. Trate o prefixo como uma senha: quem o conhece pode mover a
> sua mesa. O watchdog limita o estrago (sem heartbeat do PC, o motor para em 5 s), mas um
> atacante poderia mandar heartbeats também. Para uso permanente, prefira um broker com
> usuário e senha, ou um broker local.

Nos tópicos abaixo, `mesa/` representa o prefixo.

| Tópico           | Direção      | Payload | Detalhes |
|------------------|--------------|---------|----------|
| `mesa/comando`   | PC → ESP32   | `ON` / `OFF` / `STOP` | QoS 1, **sem** retain |
| `mesa/heartbeat` | PC → ESP32   | timestamp | a cada 1 s, enquanto o loop de vídeo roda |
| `mesa/status`    | ESP32 → PC   | `ON` (mesa alta) / `OFF` (mesa baixa) / `SUBINDO` / `DESCENDO` / `PARADA` (posição desconhecida) | retain |
| `mesa/conexao`   | ESP32        | `online` / `offline` (Last Will) | retain |

O PC publica `mesa/comando` quando o estado muda. Há duas exceções, as **ressincronizações**:
quando o ESP32 volta a ficar `online`, e quando o `mesa/status` diverge do estado desejado
por mais de 2 s. Nos dois casos o PC reenvia o comando atual. É isso que faz a mesa
"voltar a obedecer" depois de uma queda de Wi-Fi (o watchdog terá parado o motor no meio
do caminho).

---

## 1. Broker MQTT

O projeto usa o broker público `broker.hivemq.com` (porta 1883, sem TLS), e não há nada para
instalar. Para escolher o seu prefixo de tópicos, gere algo aleatório, por exemplo
`mesa-ajuste-` + 10 letras e números, e coloque o mesmo valor nos dois arquivos:

- `esp32/include/secrets.h` → `#define MQTT_TOPIC_PREFIX "mesa-ajuste-xxxxxxxxxx"`
- `pc/config.local.yaml` (copie de `pc/config.local.example.yaml`) → `mqtt.topic_prefix: mesa-ajuste-xxxxxxxxxx`

**Acompanhar pelo navegador:** abra o cliente web da HiveMQ (link no
[mqtt-dashboard.com](http://www.mqtt-dashboard.com)), clique em *Connect* e, em
*Subscriptions*, assine `<prefixo>/#`. Pela mesma página dá para publicar comandos.

Se a rede bloquear a porta 1883 de saída, o PC e o ESP32 não conectam. Teste com:

```powershell
Test-NetConnection broker.hivemq.com -Port 1883
```

<details>
<summary>Alternativa: broker local (Mosquitto)</summary>

Instale com `winget install EclipseFoundation.Mosquitto`. No
`C:\Program Files\mosquitto\mosquitto.conf` acrescente `listener 1883 0.0.0.0` e
`allow_anonymous true`, reinicie o serviço (`Restart-Service mosquitto`) e libere a porta:
`New-NetFirewallRule -DisplayName "Mosquitto MQTT 1883" -Direction Inbound -Protocol TCP -LocalPort 1883 -Action Allow -Profile Private`.
Depois use o IP do PC (`ipconfig` → Endereço IPv4) em `MQTT_HOST` e `127.0.0.1` em
`mqtt.host`. Nesse caso, PC e ESP32 precisam estar na mesma rede.
</details>

## 3. Firmware do ESP32 (PlatformIO)

1. Copie `esp32/include/secrets.example.h` para `esp32/include/secrets.h` e preencha o
   SSID e a senha do Wi-Fi (2,4 GHz: o ESP32 não conecta em 5 GHz) e o `MQTT_TOPIC_PREFIX`
   (seção 1). `MQTT_HOST` já vem como `broker.hivemq.com`.
2. Ajuste `esp32/include/config.h`:
   - `TEMPO_SUBIDA_MS` / `TEMPO_DESCIDA_MS`: cronometre a mesa indo de um extremo ao outro
     e some uma folga de 1 a 2 s;
   - `RELE_ATIVO_EM_LOW`: `true` se o seu módulo relé liga com o pino em LOW (veja a seção 7).
3. Grave e abra o monitor serial:

   ```powershell
   cd esp32
   pio run -t upload
   pio device monitor
   ```

   Ou use os botões Upload / Monitor da extensão PlatformIO no VS Code. Para isso, abra o
   workspace **`mesa-ajuste.code-workspace`** (Arquivo → Abrir Workspace do Arquivo...) em vez
   da pasta raiz: a extensão só reconhece projetos cujo `platformio.ini` esteja na raiz de
   uma pasta aberta.

Saída esperada no monitor (115200):

```
[MESA] D26 (subir) e D25 (descer) inativos, motor parado
[WIFI] conectando em 'MinhaRede'...
[WIFI] conectado, IP 192.168.0.42, RSSI -55 dBm
[MQTT] conectando em broker.hivemq.com:1883 como mesa-esp32-A1B2C3...
[MQTT] conectado
[MQTT] status -> PARADA
```

LED azul onboard (GPIO 2): **piscando** = conectando ao Wi-Fi/MQTT; **aceso** = conectado.

Se aparecer `[MQTT] falhou (rc=-2)`, o ESP32 não alcança o broker: a rede pode estar
bloqueando a porta 1883 de saída (teste com o hotspot do celular).

Se aparecer `Brownout detector was triggered` em loop, a alimentação não aguenta o pico do
Wi-Fi: troque o cabo USB (curto e bom), use outra porta, desconecte cargas da placa ou ponha
um capacitor de 100–470 µF entre 3V3 e GND.

## 4. Testar o ESP32 sem câmera (mosquitto_pub / mosquitto_sub)

Mais fácil: use o cliente web (seção 1). Pela linha de comando, use os utilitários
`mosquitto_pub` / `mosquitto_sub`, que vêm com o instalador do Mosquitto (o serviço não é
necessário). Em cada terminal, defina antes o prefixo: `$P = "mesa-ajuste-xxxxxxxxxx"`.

Num terminal, acompanhe tudo:

```powershell
& "C:\Program Files\mosquitto\mosquitto_sub.exe" -h broker.hivemq.com -v -t "$P/#"
```

Como o ESP32 tem watchdog, **um comando sozinho só vale por 5 s**: o comando conta como
heartbeat, e sem novos heartbeats o motor para. Para um teste completo, deixe um heartbeat
rodando em outro terminal:

```powershell
while ($true) { & "C:\Program Files\mosquitto\mosquitto_pub.exe" -h broker.hivemq.com -t "$P/heartbeat" -m hb; Start-Sleep -Milliseconds 1000 }
```

E, num terceiro terminal, mande os comandos:

```powershell
$pub = "C:\Program Files\mosquitto\mosquitto_pub.exe"
& $pub -h broker.hivemq.com -q 1 -t "$P/comando" -m ON     # D26 HIGH pelo tempo de subida
& $pub -h broker.hivemq.com -q 1 -t "$P/comando" -m OFF    # para, 0,5 s, D25 HIGH pelo tempo de descida
& $pub -h broker.hivemq.com -q 1 -t "$P/comando" -m STOP   # para na hora
```

Roteiro de verificação:

| Teste | Esperado |
|-------|----------|
| `ON` com heartbeat rodando | status `SUBINDO`; D26 HIGH; depois do tempo de subida, D26 LOW e status `ON` |
| `OFF` durante a subida | D26 LOW, status `PARADA`, 0,5 s depois D25 HIGH e status `DESCENDO` |
| Parar o loop de heartbeat (Ctrl+C) com o motor andando | em até 5 s: `[SEG] sem heartbeat...`, os dois pinos em LOW, status `PARADA` |
| Desligar o roteador / tirar o ESP32 do alcance | LED volta a piscar; o broker publica `mesa/conexao offline` (Last Will) em até ~15 s |
| Religar o roteador | reconecta sozinho, publica `online` e volta a aceitar comandos |
| Apertar EN/RESET no ESP32 | os dois pinos começam em LOW |

### Testar o PC sem o ESP32 (simulador)

O `pc/tools/esp32_sim.py` imita o firmware (pulsos, intertravamento, watchdog, Last Will):

```powershell
cd pc
.venv\Scripts\python tools\esp32_sim.py --prefix mesa-ajuste-xxxxxxxxxx --curso 5
```

## 5. Ambiente Python e execução

Requisitos: **Python 3.9 a 3.14** (o `mediapipe` 1.2.3 publica wheels para essas versões;
o projeto foi testado com 3.11 no Windows 11) e uma webcam.

```powershell
cd pc
py -3.11 -m venv .venv
.venv\Scripts\python -m pip install --upgrade pip
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python main.py              # usa config.yaml
.venv\Scripts\python main.py --camera 1   # outra webcam
```

Na primeira execução o modelo `pose_landmarker_lite.task` (~6 MB) é baixado para `pc/models/`.

Testes unitários (não precisam de câmera nem broker):

```powershell
.venv\Scripts\python -m pytest -q
```

**Sobre o MediaPipe:** o código usa a API atual, **Pose Landmarker (MediaPipe Tasks)**, em
`RunningMode.VIDEO`. A API legada `mp.solutions.pose` nem existe mais no mediapipe 1.x.
O esqueleto é desenhado com OpenCV a partir de `PoseLandmarksConnections`.

### Gestos

Segure o gesto por ~1 s (uma barra laranja no canto superior direito mostra o progresso):

| Gesto | Ação |
|-------|------|
| ✋ **mão aberta** | confirma o ajuste pedido na tela (subir ao ficar de pé / descer ao sentar) |
| ✊ **punho fechado** | **PARA** a mesa (`STOP`) e **pausa** o automático: nada mais é enviado sozinho |
| ✊ punho de novo (já pausado) | volta ao **automático** (se a mesa parou no meio, pede a mão aberta de novo) |
| 👍 **polegar p/ cima** | **sobe** a mesa (manual; o automático fica pausado) |
| 👎 **polegar p/ baixo** | **desce** a mesa (manual) |

Depois de um polegar, um punho para a mesa; outro punho volta ao automático.

### Borda da imagem

Se o nariz ou os ombros entram na faixa da **lateral** ou da parte de **baixo** da imagem
(4% por padrão, linhas tracejadas na tela), a mesa **para na hora** (`STOP`) e a tela fica
vermelha. Ao voltar para o centro (1 s), nada se move sozinho: se a mesa parou no meio,
o aviso + mão aberta aparece de novo. A borda de **cima** não conta, porque ficar de pé
tira os ombros do quadro por cima. Ajuste a câmera até você ficar centralizado, longe
das linhas tracejadas.

### Teclas

| Tecla | Ação |
|-------|------|
| `espaço` | **para** a mesa e pausa o automático (igual ao punho) |
| `m` | pausa / volta ao automático |
| `1` / `0` | sobe / desce (manual, igual ao polegar) |
| `r` | reaprende a posição sentada (modo automático) |
| `s` / `e` | calibra sentado / em pé (só no modo `calibrated`) |
| `q` ou `Esc` | sai: envia `STOP` e desconecta |

Fechar a janela no X ou dar Ctrl+C também encerra de forma limpa.

> **Ao sair** o padrão é `STOP` (`mqtt.on_exit` no `config.yaml`), coerente com
> "estado seguro = motor parado". Com `OFF` a mesa começa a descer, mas como o heartbeat
> para junto com o programa, o watchdog do ESP32 corta a descida 5 s depois. Por isso
> `OFF` na saída não garante a mesa embaixo.

### `config.yaml` (principais)

| Chave | Padrão | Significado |
|-------|--------|-------------|
| `camera.index` | 0 | índice da webcam |
| `mqtt.host` / `port` | broker.hivemq.com / 1883 | broker |
| `mqtt.topic_prefix` | — | prefixo único dos tópicos (igual ao do ESP32); defina em `config.local.yaml` |
| `mqtt.on_exit` | STOP | comando ao sair (`STOP` ou `OFF`) |
| `classifier.stable_seconds` | 3 | tempo que a nova postura precisa se manter |
| `classifier.no_person_seconds` | 5 | ninguém no quadro por este tempo → `OFF` |
| `classifier.hysteresis` | 0.15 | margem: fração da distância entre as calibrações |
| `pose.model` | lite | `lite` / `full` / `heavy` |
| `gestures.enabled` / `hold_seconds` | true / 1.0 | punho e polegar; tempo segurando |
| `edge.enabled` / `margin` | true / 0.04 | parar na borda; largura da faixa |

### Como a postura é decidida

1. **Ombros (critério principal):** altura média dos ombros na imagem, comparada com as
   duas calibrações. O limiar é o ponto médio. A histerese (padrão 15% da distância
   sentado↔em pé) cria uma faixa morta em volta do limiar. Para trocar, o ombro precisa
   sair da faixa; dentro dela vale a última decisão.
2. **Joelho (auxiliar, opcional):** se quadril, joelho e tornozelo estiverem visíveis com
   boa confiança, o ângulo do joelho (< 130° sentado, > 160° em pé) decide **apenas**
   quando o ombro não decide (dentro da faixa morta, ombro invisível ou sem calibração).
3. **Estabilidade:** a mudança só vale se a nova postura se mantiver por 3 s. A barra
   amarela no overlay mostra o progresso.
4. **Ausência:** ninguém detectado por 5 s → `OFF`.
5. **Heartbeat:** publicado pelo próprio loop de vídeo. Se a câmera ou o programa travar, o
   heartbeat para e o ESP32 para o motor.

## 6. Posicionamento da câmera e calibração

**Posicionamento**

- Câmera de frente, na altura da tela, com você **centralizado** (longe das linhas tracejadas
  das laterais: entrar nelas para a mesa), enquadrando **cabeça e ombros**.
  Em pé, os ombros não podem sair pelo topo da imagem: se saírem, incline a câmera
  um pouco para cima ou afaste-a.
- Evite luz forte atrás de você (janela), porque ela derruba a confiança da detecção.
- Não mova a câmera depois de calibrar. Se mover, calibre de novo.
- Os joelhos não precisam aparecer: o sistema funciona só com os ombros.

**Calibração**

1. Rode `python main.py`. Sem calibração, aparece um aviso no rodapé.
2. **Sente** na posição normal de trabalho, olhando para a tela, e aperte `s`. Fique parado
   durante os 2 s da coleta.
3. **Fique em pé** na posição normal de trabalho e aperte `e`. Fique parado durante os 2 s.
4. Aparecem as linhas tracejadas (calib. sentado / em pé), a linha amarela **LIMIAR** e duas
   linhas cinza (a faixa de histerese). A marca ciano nas bordas é a altura atual dos ombros.
5. Teste: levante, e em ~3 s a barra enche e o comando `ON` é enviado. Sente, e em ~3 s vai `OFF`.
6. A calibração fica salva em `pc/calibration.json` e é carregada ao iniciar. Para
   recalibrar, basta apertar `s` / `e` de novo.

Se a troca ficar "sensível demais" (troca com você só se inclinando), aumente
`classifier.hysteresis` (ex.: 0.25). Se demorar a reconhecer, diminua.

## 7. Ligação dos pinos

GPIO 25 e 26 não são pinos de boot (strapping), então não atrapalham a gravação nem a inicialização.

### Protótipo com LEDs

```
D26 ──[ 330 Ω ]──►|── GND      (LED "SUBINDO")
D25 ──[ 330 Ω ]──►|── GND      (LED "DESCENDO")
               anodo  catodo (perna curta)
```

### Módulo relé de 2 canais

```
ESP32              Módulo relé (2 canais, com optoacoplador)
VIN (5 V) ───────► VCC
GND ─────────────► GND
D26 ─────────────► IN1   → relé 1 = SUBIR
D25 ─────────────► IN2   → relé 2 = DESCER
```

- Use um **módulo** (com transistor/optoacoplador e diodo), não um relé solto ligado direto
  no pino. O ESP32 fornece 3,3 V e poucos mA.
- **Ativo em LOW?** A maioria dos módulos baratos liga o relé com o pino em **LOW**. Nesse
  caso, defina `RELE_ATIVO_EM_LOW = true` no `config.h`. Atenção: durante o reset do ESP32,
  os pinos ficam em alta impedância por alguns milissegundos. Com módulo ativo em LOW, os
  relés podem dar um "clique". Para evitar, coloque um **resistor de 10 kΩ de cada IN para
  3,3 V** (pull-up), ou use um módulo ativo em HIGH.
- **Onde ligar na mesa:** os contatos NA (normalmente abertos) dos relés vão **em paralelo
  com os botões de subir/descer** do controle da mesa (contato seco: o relé "aperta o botão").
  Não ligue os relés direto no motor nem na rede elétrica sem conhecer o circuito da mesa.
- **Intertravamento em hardware (recomendado):** além do intertravamento do firmware, você
  pode passar o comum do relé DESCER pelo contato **NF** do relé SUBIR. Assim, mesmo com
  uma falha, os dois botões nunca ficam "apertados" juntos.
- **Alimentação:** se o ESP32 reinicia/cai do MQTT quando o relé liga (status para em
  `SUBINDO`/`DESCENDO` e vira `offline`), é queda de tensão. Alimente o VCC do módulo relé
  com uma fonte de 5 V separada (GND em comum), use 470 µF entre VIN e GND do ESP32 e uma
  fonte de 5 V ≥ 1 A.

### Chaves de fim de curso (opcionais)

```
ESP32
D32 ──── chave NA ──── GND     (TOPO: mesa no alto)
D33 ──── chave NA ──── GND     (BASE: mesa embaixo)
```

- Pull-up interno: acionada = LOW. Ao tocar a chave no sentido do movimento, o motor
  **para na hora** e a posição fica conhecida (`ON` no topo, `OFF` na base). O outro
  sentido continua liberado.
- Sem chaves ligadas, nada muda: vale só o tempo (`TEMPO_SUBIDA_MS` / `TEMPO_DESCIDA_MS`),
  que com chaves passa a ser só um limite de segurança.
- Desligue em `config.h` com `USAR_FIM_DE_CURSO = false`. Use fio blindado ou trançado se o
  cabo passar perto do motor.

## Critérios de aceite e como verificar

| Critério | Como verificar |
|----------|----------------|
| Levantar → ~3 s depois o motor sobe; sentar → desce | overlay (barra de 3 s) + monitor serial do ESP32 |
| Sair do quadro → `OFF` (desce) | overlay mostra "ausente: OFF em Xs" |
| Matar o Python à força → motor para em até 5 s | Gerenciador de Tarefas → finalizar `python.exe`; o serial mostra `[SEG] sem heartbeat` |
| Wi-Fi do ESP32 cai e volta → reconecta e obedece | desligar/religar o roteador; o PC reenvia o comando atual ao ver `online` |
