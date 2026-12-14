// TRANSMITTER (TX / Access Point) - alimentada por powerbank
// Cria a rede Wi-Fi e envia 100 pacotes/s para o receptor (RX).

#include <WiFi.h>
#include <WiFiUdp.h>
#include "esp_wifi.h"

const char* ssid = "Vespa_CSI_TX";
const char* password = "12345678password";
const int CANAL_WIFI = 6;
const uint32_t INTERVALO_US = 10000;   // 10 ms = 100 pacotes/s

WiFiUDP udp;
IPAddress ipRx(192, 168, 4, 2);
uint32_t seq = 0;
uint32_t proximo = 0;
unsigned long ultimoStatus = 0;

void setup() {
  Serial.begin(115200);
  delay(500);

  WiFi.mode(WIFI_AP);
  bool ok = WiFi.softAP(ssid, password, CANAL_WIFI, 0, 4);
  Serial.printf("softAP=%d IP=%s\n", ok, WiFi.softAPIP().toString().c_str());

  udp.begin(4444);
  proximo = micros();
}

void loop() {
  int tam = udp.parsePacket();
  if (tam > 0) {
    ipRx = udp.remoteIP();
    while (udp.available()) udp.read();
  }

  if ((int32_t)(micros() - proximo) >= 0) {
    proximo += INTERVALO_US;
    if ((int32_t)(micros() - proximo) > 100000) proximo = micros();
    udp.beginPacket(ipRx, 4444);
    udp.write((const uint8_t*)&seq, sizeof(seq));
    udp.endPacket();
    seq++;
  }

  if (millis() - ultimoStatus >= 2000) {
    ultimoStatus = millis();
    Serial.printf("clientes=%d rxIP=%s seq=%lu\n",
                  WiFi.softAPgetStationNum(), ipRx.toString().c_str(), (unsigned long)seq);
  }
}
