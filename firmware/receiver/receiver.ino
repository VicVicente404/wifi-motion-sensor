// RECEIVER (RX) - conectada ao computador via USB
// Conecta no AP do transmissor, captura CSI e envia pela serial.

#include <WiFi.h>
#include <WiFiUdp.h>
#include "esp_wifi.h"

#define BAUD 1000000   // monitor serial em 1000000

const char* ssid = "Vespa_CSI_TX";
const char* password = "12345678password";
const int CANAL_WIFI = 6;

#define TAM_MAX 128

typedef struct {
  uint32_t ts;
  int8_t rssi;
  uint8_t len;
  int8_t buf[TAM_MAX];
} csi_t;

QueueHandle_t fila;
volatile uint32_t descartados = 0;
volatile uint32_t cbCount = 0;
uint32_t seqSaida = 0;

WiFiUDP udp;

void wifi_csi_cb(void *ctx, wifi_csi_info_t *info) {
  cbCount++;
  if (!info || !info->buf) return;
  csi_t d;
  d.ts = info->rx_ctrl.timestamp;
  d.rssi = info->rx_ctrl.rssi;
  d.len = info->len > TAM_MAX ? TAM_MAX : info->len;
  memcpy(d.buf, info->buf, d.len);
  if (xQueueSend(fila, &d, 0) != pdTRUE) descartados++;
}

static int escreveInt(char *b, int pos, int v) {
  if (v < 0) { b[pos++] = '-'; v = -v; }
  char tmp[11]; int n = 0;
  do { tmp[n++] = '0' + (v % 10); v /= 10; } while (v);
  while (n) b[pos++] = tmp[--n];
  return pos;
}

void onWifiEvent(WiFiEvent_t event, WiFiEventInfo_t info) {
  if (event == ARDUINO_EVENT_WIFI_STA_DISCONNECTED) {
    Serial.printf("# desconectou, motivo=%d\n", info.wifi_sta_disconnected.reason);
  }
}

void setup() {
  Serial.setTxBufferSize(8192);
  Serial.begin(BAUD);
  delay(1000);
  Serial.println("\n# RX boot");

  fila = xQueueCreate(64, sizeof(csi_t));

  WiFi.mode(WIFI_STA);
  WiFi.disconnect(true);
  delay(200);
  WiFi.onEvent(onWifiEvent);

  // scan: mostra o que o RX enxerga
  Serial.println("# Escaneando redes...");
  int n = WiFi.scanNetworks();
  bool achou = false;
  for (int i = 0; i < n; i++) {
    Serial.printf("#  %s | canal %d | rssi %d\n",
                  WiFi.SSID(i).c_str(), WiFi.channel(i), WiFi.RSSI(i));
    if (WiFi.SSID(i) == ssid) achou = true;
  }
  Serial.printf("# %s %s\n", ssid, achou ? "ENCONTRADO" : "NAO ENCONTRADO");

  WiFi.begin(ssid, password);   // sem fixar canal, deixa ele achar sozinho

  Serial.print("# Conectando");
  int tent = 0;
  while (WiFi.status() != WL_CONNECTED) {
    delay(500);
    Serial.print(".");
    if (++tent % 20 == 0) {
      Serial.printf("\n# status=%d, tentando de novo\n", WiFi.status());
      WiFi.disconnect();
      delay(100);
      WiFi.begin(ssid, password);
    }
  }
  Serial.printf("\n# Conectado! IP=%s GW=%s RSSI=%d\n",
                WiFi.localIP().toString().c_str(),
                WiFi.gatewayIP().toString().c_str(),
                WiFi.RSSI());

  esp_wifi_set_ps(WIFI_PS_NONE);

  wifi_csi_config_t cfg = {};
  cfg.lltf_en = true;
  cfg.htltf_en = false;
  cfg.stbc_htltf2_en = false;
  cfg.ltf_merge_en = true;
  cfg.channel_filter_en = false;
  cfg.manu_scale = false;
  esp_wifi_set_csi_config(&cfg);
  esp_wifi_set_csi_rx_cb(&wifi_csi_cb, NULL);
  esp_wifi_set_csi(true);

  udp.begin(4444);
  Serial.println("# CSI ativo");
}

unsigned long ultimoOi = 0, ultimoStatus = 0;
char linha[700];

void loop() {
  unsigned long agora = millis();

  if (agora - ultimoOi >= 1000) {
    ultimoOi = agora;
    udp.beginPacket(WiFi.gatewayIP(), 4444);
    udp.write((const uint8_t*)"oi", 2);
    udp.endPacket();
  }

  if (agora - ultimoStatus >= 1000) {
    ultimoStatus = agora;
    Serial.printf("# wifi=%d callbacks=%lu descartados=%lu\n",
                  WiFi.status(), (unsigned long)cbCount, (unsigned long)descartados);
  }

  csi_t d;
  if (xQueueReceive(fila, &d, pdMS_TO_TICKS(5)) == pdTRUE) {
    int pos = 0;
    memcpy(linha, "CSI,", 4); pos = 4;
    pos = escreveInt(linha, pos, seqSaida++);      linha[pos++] = ',';
    pos = escreveInt(linha, pos, (int)d.ts);       linha[pos++] = ',';
    pos = escreveInt(linha, pos, d.rssi);          linha[pos++] = ',';
    pos = escreveInt(linha, pos, (int)descartados);

    for (int i = 0; i + 1 < d.len; i += 2) {
      int im = d.buf[i], re = d.buf[i + 1];
      int amp = (int)sqrtf((float)(re * re + im * im));
      linha[pos++] = ',';
      pos = escreveInt(linha, pos, amp);
    }
    linha[pos++] = '\n';
    Serial.write((const uint8_t*)linha, pos);
  }
}
