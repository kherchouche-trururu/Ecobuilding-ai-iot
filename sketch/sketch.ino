#include <WiFi.h>
#include <PubSubClient.h>
#include <DHT.h>

const char* WIFI_SSID = "Wokwi-GUEST";
const char* WIFI_PASS = "";

const char* MQTT_HOST = "broker.hivemq.com";
const int   MQTT_PORT = 1883;
const char* MQTT_USER = "";
const char* MQTT_PASS = "";

#define TOPIC_SENS "m2i2a/equipe12/edge/capteurs"
#define TOPIC_RES  "m2i2a/equipe12/fog/resultats"

#define DHTPIN 4
#define DHTTYPE DHT22
#define PIRPIN 27
#define LDRPIN 34        // ADC1_CH6: pots in Wokwi read 0..4095

DHT dht(DHTPIN, DHTTYPE);
WiFiClient net;
PubSubClient mqtt(net);
QueueHandle_t rawQ;
QueueHandle_t dataQ;

struct Reading { float t, h; int l; bool m, mr; uint32_t seq, up; };
struct Enriched { Reading r; int e; };

volatile uint32_t seqCounter = 0;
volatile bool pirEvent = false;
uint32_t lastPirMs = 0;

struct EdgeModel { int l_hi; int mr_w; int m_w; int l_w; int bias; };
const EdgeModel EM = { 1200, 2, 1, 1, 2 };

void IRAM_ATTR onPir() { pirEvent = true; }

void connectAll() {
  if (WiFi.status() != WL_CONNECTED) {
    WiFi.begin(WIFI_SSID, WIFI_PASS, 6);
    while (WiFi.status() != WL_CONNECTED) delay(100);
    Serial.printf("[wifi] connected, ip=%s rssi=%d\n",
                  WiFi.localIP().toString().c_str(), WiFi.RSSI());
  }
  while (!mqtt.connected()) {
    if (mqtt.connect("equipe12-edge", MQTT_USER, MQTT_PASS)) {
      mqtt.subscribe(TOPIC_RES, 1);
      Serial.println("[mqtt] connected");
    } else {
      Serial.printf("[mqtt] failed rc=%d, retrying\n", mqtt.state());
      delay(1000);
    }
  }
}

void onMessage(char* topic, byte* payload, unsigned int len) {
  payload[len] = 0;
  Serial.printf("[fog] %s\n", (char*)payload);
}

void sensorTask(void* pv) {
  TickType_t wake = xTaskGetTickCount();
  for (;;) {
    Reading r;
    r.t = dht.readTemperature();
    r.h = dht.readHumidity();
    r.l = analogRead(LDRPIN);
    r.m = digitalRead(PIRPIN) == HIGH;
    if (r.m) lastPirMs = millis();
    r.mr = r.m || (millis() - lastPirMs < 90000);
    r.seq = seqCounter++;
    r.up = millis() & 0x7fffffff;
    bool ok = !std::isnan(r.t) && !std::isnan(r.h) && r.t > -10 && r.t < 60 && r.h >= 0 && r.h <= 100;
    if (ok) {
      xQueueSend(rawQ, &r, 0);
    } else {
      Serial.println("[edge] implausible reading dropped");
    }
    if (pirEvent) {
      pirEvent = false;
      Reading e = r; e.m = true; e.mr = true; e.seq = seqCounter++;
      xQueueSend(rawQ, &e, 0);
    }
    vTaskDelayUntil(&wake, pdMS_TO_TICKS(2500));
  }
}

int inferEdge(const Reading& r) {
  int score = EM.bias;
  if (r.l > EM.l_hi) score -= EM.l_w;
  if (r.m)  score -= EM.m_w;
  if (r.mr) score -= EM.mr_w;
  return score <= 0 ? 1 : 0;
}

void inferTask(void* pv) {
  for (;;) {
    Enriched d;
    if (xQueueReceive(rawQ, &d.r, portMAX_DELAY) == pdTRUE) {
      uint32_t t0 = micros();
      d.e = inferEdge(d.r);
      uint32_t dt = micros() - t0;
      Serial.printf("[infer] seq=%lu e=%d (%lu us)\n",
                    (unsigned long)d.r.seq, d.e, (unsigned long)dt);
      xQueueSend(dataQ, &d, 0);
    }
  }
}

void mqttTask(void* pv) {
  char buf[192];
  for (;;) {
    Enriched d;
    if (xQueueReceive(dataQ, &d, portMAX_DELAY) == pdTRUE) {
      Reading r = d.r;
      if (WiFi.status() == WL_CONNECTED && mqtt.connected()) {
        snprintf(buf, sizeof(buf),
          "{\"t\":%.1f,\"h\":%.1f,\"l\":%d,\"m\":%d,\"mr\":%d,\"e\":%d,"
          "\"seq\":%lu,\"up\":%lu}",
          r.t, r.h, r.l, r.m ? 1 : 0, r.mr ? 1 : 0, d.e,
          (unsigned long)r.seq, (unsigned long)r.up);
        mqtt.publish(TOPIC_SENS, buf);
        Serial.printf("[pub] %s\n", buf);
      } else {
        connectAll();
      }
    }
  }
}

void setup() {
  Serial.begin(115200);
  dht.begin();
  pinMode(PIRPIN, INPUT);
  attachInterrupt(digitalPinToInterrupt(PIRPIN), onPir, RISING);
  analogReadResolution(12);
  mqtt.setServer(MQTT_HOST, MQTT_PORT);
  mqtt.setCallback(onMessage);
  connectAll();
  rawQ  = xQueueCreate(10, sizeof(Reading));
  dataQ = xQueueCreate(10, sizeof(Enriched));
  xTaskCreatePinnedToCore(sensorTask, "sensor", 4096, NULL, 2, NULL, 0);
  xTaskCreatePinnedToCore(inferTask,  "infer",  4096, NULL, 1, NULL, 0);
  xTaskCreatePinnedToCore(mqttTask,   "mqtt",   6144, NULL, 1, NULL, 1);
}

void loop() {
  mqtt.loop();
  vTaskDelay(10);
}
