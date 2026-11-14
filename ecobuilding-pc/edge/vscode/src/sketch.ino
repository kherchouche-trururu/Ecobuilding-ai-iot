#include <WiFi.h>
#include <MQTT.h>
#include <DHT.h>

const char* WIFI_SSID = "Wokwi-GUEST";
const char* WIFI_PASS = "";

const char* MQTT_HOST = "broker.hivemq.com";
const int   MQTT_PORT = 1883;
const char* MQTT_USER = "";
const char* MQTT_PASS = "";
const char* MQTT_ID   = "equipe12-edge";

#define TOPIC_SENS "m2i2a/equipe12/edge/capteurs"
#define TOPIC_RES  "m2i2a/equipe12/fog/resultats"
#define TOPIC_STAT "m2i2a/equipe12/edge/status"
#define TOPIC_EM   "m2i2a/equipe12/edge/commande/modele"

#define DHTPIN 4
#define DHTTYPE DHT22
#define PIRPIN 27
#define LDRPIN 34        // ADC1_CH6: pots in Wokwi read 0..4095

#define TICK_MS          20       // T1 wake-up granularity: a PIR interrupt is
#define SAMPLE_PERIOD_MS 2500     // sampling period; DHT22 limit is 2 s
#define DHT_MIN_MS       2000     // never poll the DHT22 faster than this
#define STATUS_PERIOD_MS 30000    // heartbeat: cheap, enough for diagnostics
#define BUF_CAP          240      // offline buffer: 240 x 2.5 s = 10 min

DHT dht(DHTPIN, DHTTYPE);
WiFiClient net;
MQTTClient mqtt(512);
QueueHandle_t rawQ;
QueueHandle_t dataQ;

struct Reading { float t, h; int l; bool m, mr; uint32_t seq, up; };
struct Enriched { Reading r; int e; };

volatile uint32_t seqCounter = 0;
volatile bool pirEvent = false;
uint32_t lastPirMs = 0;

struct EdgeModel { int l_hi; int mr_w; int m_w; int l_w; int bias; };
EdgeModel EM = { 1200, 2, 1, 2, 2 };
String emVer = "default";
portMUX_TYPE emMux = portMUX_INITIALIZER_UNLOCKED;

Enriched buf[BUF_CAP];
uint32_t bufHead = 0, bufTail = 0, bufDropped = 0;
inline uint32_t bufCount() { return (bufHead - bufTail + BUF_CAP) % BUF_CAP; }

void IRAM_ATTR onPir() { pirEvent = true; }

bool wasWifiUp = false;
uint32_t lastWifiBegin = 0, lastMqttTry = 0;

bool linkUp() { return WiFi.status() == WL_CONNECTED && mqtt.connected(); }

bool wifiEnsure() {
  if (WiFi.status() == WL_CONNECTED) {
    if (!wasWifiUp) {
      wasWifiUp = true;
      Serial.printf("[wifi] connected, ip=%s rssi=%d\n",
                    WiFi.localIP().toString().c_str(), WiFi.RSSI());
    }
    return true;
  }
  wasWifiUp = false;
  if (millis() - lastWifiBegin > 5000) {
    lastWifiBegin = millis();
    WiFi.begin(WIFI_SSID, WIFI_PASS, 6);
  }
  return false;
}

bool mqttEnsure() {
  if (wifiEnsure() && !mqtt.connected() && millis() - lastMqttTry > 3000) {
    lastMqttTry = millis();
    bool ok = (MQTT_USER[0] != '\0') ? mqtt.connect(MQTT_ID, MQTT_USER, MQTT_PASS)
                                     : mqtt.connect(MQTT_ID);
    if (ok) {
      mqtt.subscribe(TOPIC_RES, 1);
      mqtt.subscribe(TOPIC_EM, 1);
      Serial.println("[mqtt] connected");
    } else {
      Serial.printf("[mqtt] failed rc=%d, retrying\n", (int)mqtt.lastError());
    }
  }
  return linkUp();
}

long jsonInt(const String &json, const char *key, long def) {
  int i = json.indexOf("\"" + String(key) + "\"");
  if (i < 0) return def;
  i = json.indexOf(':', i);
  if (i < 0) return def;
  return json.substring(i + 1).toInt();
}

String jsonString(const String &json, const char *key) {
  int i = json.indexOf("\"" + String(key) + "\"");
  if (i < 0) return "";
  i = json.indexOf('"', json.indexOf(':', i) + 1);
  if (i < 0) return "";
  return json.substring(i + 1, json.indexOf('"', i + 1));
}

void onMessage(String &topic, String &payload) {
  if (topic == TOPIC_RES) {
    Serial.printf("[fog] %s\n", payload.c_str());
    return;
  }
  if (topic == TOPIC_EM) {
    EdgeModel em;
    em.l_hi = jsonInt(payload, "l_hi", EM.l_hi);
    em.mr_w = jsonInt(payload, "mr_w", EM.mr_w);
    em.m_w  = jsonInt(payload, "m_w",  EM.m_w);
    em.l_w  = jsonInt(payload, "l_w",  EM.l_w);
    em.bias = jsonInt(payload, "bias", EM.bias);
    portENTER_CRITICAL(&emMux);
    EM = em;
    portEXIT_CRITICAL(&emMux);
    emVer = jsonString(payload, "ver");
    Serial.printf("[edge] model update applied: l_hi=%d mr_w=%d m_w=%d l_w=%d "
                  "bias=%d (ver=%s)\n",
                  EM.l_hi, EM.mr_w, EM.m_w, EM.l_w, EM.bias, emVer.c_str());
  }
}

int inferEdge(const Reading& r) {
  int score = EM.bias;
  if (r.l > EM.l_hi) score -= EM.l_w;
  if (r.m)  score -= EM.m_w;
  if (r.mr) score -= EM.mr_w;
  return score <= 0 ? 1 : 0;
}

bool plausible(float t, float h, int l) {
  (void)l;
  return !std::isnan(t) && !std::isnan(h) && t > -10 && t < 60 && h >= 0 && h <= 100;
}

void sensorTask(void* pv) {
  TickType_t wake = xTaskGetTickCount();
  uint32_t lastSample = 0, lastDht = 0;
  float dhtT = NAN, dhtH = NAN;
  for (;;) {
    vTaskDelayUntil(&wake, pdMS_TO_TICKS(TICK_MS));
    bool periodic = millis() - lastSample >= SAMPLE_PERIOD_MS;
    bool event = pirEvent;
    if (!periodic && !event) continue;
    if (periodic) lastSample = millis();
    pirEvent = false;

    Reading r;
    if (millis() - lastDht >= DHT_MIN_MS) {
      dhtT = dht.readTemperature();
      dhtH = dht.readHumidity();
      lastDht = millis();
    }
    r.t = dhtT; r.h = dhtH;
    r.l = analogRead(LDRPIN);
    r.m = event || digitalRead(PIRPIN) == HIGH;
    if (r.m) lastPirMs = millis();
    r.mr = r.m || (millis() - lastPirMs < 90000);
    r.seq = seqCounter++;
    r.up = millis() & 0x7fffffff;
    bool ok = plausible(r.t, r.h, r.l);
    if (ok) {
      xQueueSend(rawQ, &r, 0);
    } else {
      Serial.println("[edge] implausible reading dropped");
    }
  }
}

EdgeModel emSnapshot() {
  portENTER_CRITICAL(&emMux);
  EdgeModel em = EM;
  portEXIT_CRITICAL(&emMux);
  return em;
}

int inferEdge(const Reading& r, const EdgeModel &em) {
  int score = em.bias;
  if (r.l > em.l_hi) score -= em.l_w;
  if (r.m)  score -= em.m_w;
  if (r.mr) score -= em.mr_w;
  return score <= 0 ? 1 : 0;
}

void inferTask(void* pv) {
  for (;;) {
    Enriched d;
    if (xQueueReceive(rawQ, &d.r, portMAX_DELAY) == pdTRUE) {
      EdgeModel em = emSnapshot();
      uint32_t t0 = micros();
      d.e = inferEdge(d.r, em);
      uint32_t dt = micros() - t0;
      Serial.printf("[infer] seq=%lu e=%d (%lu us)\n",
                    (unsigned long)d.r.seq, d.e, (unsigned long)dt);
      xQueueSend(dataQ, &d, 0);
    }
  }
}

void formatReading(char *b, size_t n, const Enriched &d) {
  snprintf(b, n,
    "{\"t\":%.1f,\"h\":%.1f,\"l\":%d,\"m\":%d,\"mr\":%d,\"e\":%d,"
    "\"seq\":%lu,\"up\":%lu}",
    d.r.t, d.r.h, d.r.l, d.r.m ? 1 : 0, d.r.mr ? 1 : 0, d.e,
    (unsigned long)d.r.seq, (unsigned long)d.r.up);
}

void publishStatus() {
  char b[224];
  snprintf(b, sizeof(b),
    "{\"node\":\"esp32\",\"wifi\":\"ok\",\"rssi\":%d,\"ip\":\"%s\","
    "\"buf\":%lu,\"dropped\":%lu,\"heap\":%u,\"seq\":%lu,\"up\":%lu,"
    "\"model\":\"%s\"}",
    WiFi.RSSI(), WiFi.localIP().toString().c_str(),
    (unsigned long)bufCount(), (unsigned long)bufDropped,
    (unsigned)ESP.getFreeHeap(), (unsigned long)seqCounter,
    (unsigned long)(millis() & 0x7fffffff), emVer.c_str());
  mqtt.publish(TOPIC_STAT, b, true, 1);
}

void mqttTask(void* pv) {
  char b[192];
  uint32_t lastStatus = 0;
  for (;;) {
    Enriched d;
    if (xQueueReceive(dataQ, &d, pdMS_TO_TICKS(100)) == pdTRUE) {
      if (linkUp()) {
        while (bufCount() > 0) {
          formatReading(b, sizeof(b), buf[bufTail]);
          bufTail = (bufTail + 1) % BUF_CAP;
          mqtt.publish(TOPIC_SENS, b, false, 1);
        }
        formatReading(b, sizeof(b), d);
        mqtt.publish(TOPIC_SENS, b, false, 1);
        Serial.printf("[pub] %s\n", b);
      } else {
        if (bufCount() >= BUF_CAP - 1) {
          bufTail = (bufTail + 1) % BUF_CAP;
          bufDropped++;
          Serial.println("[edge] buffer full: oldest reading dropped");
        }
        buf[bufHead] = d;
        bufHead = (bufHead + 1) % BUF_CAP;
      }
    }
    if (mqttEnsure()) {
      mqtt.loop();
      if (millis() - lastStatus >= STATUS_PERIOD_MS) {
        lastStatus = millis();
        publishStatus();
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
  mqtt.begin(MQTT_HOST, MQTT_PORT, net);
  mqtt.setOptions(10, true, 1000);
  mqtt.onMessage(onMessage);
  uint32_t t0 = millis();
  while (!mqttEnsure() && millis() - t0 < 15000) delay(50);
  rawQ  = xQueueCreate(10, sizeof(Reading));
  dataQ = xQueueCreate(10, sizeof(Enriched));
  xTaskCreatePinnedToCore(sensorTask, "sensor", 4096, NULL, 2, NULL, 0);
  xTaskCreatePinnedToCore(inferTask,  "infer",  4096, NULL, 1, NULL, 0);
  xTaskCreatePinnedToCore(mqttTask,   "mqtt",   6144, NULL, 1, NULL, 1);
}

void loop() {
  vTaskDelay(portMAX_DELAY);
}
