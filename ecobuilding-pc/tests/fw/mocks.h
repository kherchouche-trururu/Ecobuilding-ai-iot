#pragma once

#include <atomic>
#include <algorithm>
#include <chrono>
#include <condition_variable>
#include <cstdint>
#include <cstring>
#include <cmath>
#include <deque>
#include <functional>
#include <mutex>
#include <string>
#include <thread>
#include <vector>
#include <cstdio>
#include <cstdlib>
#include <stdexcept>

struct MockState {
    std::atomic<bool> stop{false};
    std::atomic<bool> wifiUp{true};
    std::atomic<int>  ldrValue{700};
    std::atomic<int>  pirState{0};
    std::atomic<float> dhtT{24.0f};
    std::atomic<float> dhtH{45.0f};
    std::mutex pubMtx;
    struct Pub { std::string topic, payload; bool retained; int qos; };
    std::deque<Pub> published;
    std::mutex inMtx;
    std::deque<std::pair<std::string, std::string>> inbox;
    std::vector<std::pair<std::string, int>> subscribed;
    std::atomic<int> connectAttempts{0};
    std::atomic<int> wifiAttempts{0};
    std::atomic<bool> mqttUp{false};
};
extern MockState mock;

#define IRAM_ATTR
#define INPUT 0
#define HIGH 1
#define LOW 0
#define RISING 1
#define WL_CONNECTED 3
#define WL_IDLE_STATUS 0
#define DHT22 22

inline void pinMode(int, int) {}
inline int digitalRead(int) { return mock.pirState.load(); }
inline int analogRead(int) { return mock.ldrValue.load(); }
inline void analogReadResolution(int) {}
using isr_fn = void (*)();
inline isr_fn g_isr = nullptr;
inline void attachInterrupt(int, isr_fn fn, int) { g_isr = fn; }
inline int digitalPinToInterrupt(int pin) { return pin; }

inline unsigned long millis_impl() {
    using namespace std::chrono;
    return (unsigned long)duration_cast<milliseconds>(
        steady_clock::now().time_since_epoch()).count();
}
inline unsigned long micros_impl() {
    using namespace std::chrono;
    return (unsigned long)duration_cast<microseconds>(
        steady_clock::now().time_since_epoch()).count();
}
#define millis millis_impl
#define micros micros_impl

inline void sleep_check(int ms) {
    auto end = std::chrono::steady_clock::now() + std::chrono::milliseconds(ms);
    while (!mock.stop.load()) {
        auto now = std::chrono::steady_clock::now();
        if (now >= end) return;
        auto left = std::chrono::duration_cast<std::chrono::milliseconds>(end - now).count();
        std::this_thread::sleep_for(std::chrono::milliseconds(std::min<long>(left, 5)));
    }
    throw std::runtime_error("stop");
}
inline void delay(unsigned long ms) {
    if (mock.stop.load()) throw std::runtime_error("stop");
    sleep_check((int)ms);
}

class MockSerial {
public:
    void begin(unsigned long) {}
    template <typename... A> void printf(const char *fmt, A... a) {
        char b[512]; snprintf(b, sizeof(b), fmt, a...); log(std::string(b));
    }
    void println(const std::string &s = "") { log(s); }
    void println(const char *s) { log(s ? s : ""); }
    void print(const std::string &s) { log(s); }
    static void log(const std::string &s) {
        static std::mutex m; std::lock_guard<std::mutex> l(m);
        std::printf("[sketch] %s\n", s.c_str()); std::fflush(stdout);
    }
};
extern MockSerial Serial;

class ESPClass { public: unsigned getFreeHeap() { return 200000; } };
extern ESPClass ESP;

class String {
    std::string s_;
public:
    String() {}
    String(const char *s) : s_(s ? s : "") {}
    String(const std::string &s) : s_(s) {}
    String(int v) : s_(std::to_string(v)) {}
    String(long v) : s_(std::to_string(v)) {}
    String(unsigned long v) : s_(std::to_string(v)) {}
    const char *c_str() const { return s_.c_str(); }
    const std::string &std() const { return s_; }
    int indexOf(const String &needle, int from = 0) const {
        auto p = s_.find(needle.s_, (size_t)from);
        return p == std::string::npos ? -1 : (int)p;
    }
    int indexOf(char c, int from = 0) const {
        auto p = s_.find(c, (size_t)from);
        return p == std::string::npos ? -1 : (int)p;
    }
    String substring(int a, int b = -1) const {
        if (b < 0) b = (int)s_.size();
        if (a < 0 || a >= (int)s_.size() || b <= a) return String("");
        return String(s_.substr((size_t)a, (size_t)(b - a)));
    }
    long toInt() const { return std::strtol(s_.c_str(), nullptr, 10); }
    bool operator==(const String &o) const { return s_ == o.s_; }
    bool operator==(const char *o) const { return s_ == o; }
    bool operator!=(const String &o) const { return s_ != o.s_; }
};
inline String operator+(const String &a, const String &b) {
    return String(a.std() + b.std());
}
inline String operator+(const char *a, const String &b) {
    return String(std::string(a) + b.std());
}
inline String operator+(const String &a, const char *b) {
    return String(a.std() + b);
}

class IPAddress {
public:
    String toString() const { return String("10.13.37.2"); }
};
class WiFiClass {
public:
    void begin(const char*, const char*, int = 0) { mock.wifiAttempts++; }
    int status() { return mock.wifiUp.load() ? WL_CONNECTED : WL_IDLE_STATUS; }
    IPAddress localIP() { return IPAddress(); }
    int RSSI() { return -40; }
};
extern WiFiClass WiFi;
class WiFiClient {};

typedef uint32_t TickType_t;
#define pdMS_TO_TICKS(ms) (TickType_t)(ms)
#define portMAX_DELAY 0xffffffffu
#define pdTRUE 1
struct portMUX_TYPE { int dummy = 0; };
#define portMUX_INITIALIZER_UNLOCKED portMUX_TYPE{}
inline void portENTER_CRITICAL(portMUX_TYPE *) {}
inline void portEXIT_CRITICAL(portMUX_TYPE *) {}

struct Queue {
    std::mutex mtx;
    std::condition_variable cv;
    std::deque<std::vector<uint8_t>> items;
    size_t cap, itemSize;
    Queue(size_t c, size_t s) : cap(c), itemSize(s) {}
};
typedef Queue *QueueHandle_t;
inline QueueHandle_t xQueueCreate(size_t cap, size_t itemSize) {
    return new Queue(cap, itemSize);
}
inline bool xQueueSend(QueueHandle_t q, const void *item, TickType_t) {
    std::lock_guard<std::mutex> l(q->mtx);
    if (q->items.size() >= q->cap) return false;
    const uint8_t *p = (const uint8_t *)item;
    q->items.emplace_back(p, p + q->itemSize);
    q->cv.notify_one();
    return true;
}
inline bool xQueueReceive(QueueHandle_t q, void *out, TickType_t ticksMs) {
    std::unique_lock<std::mutex> l(q->mtx);
    const bool forever = (ticksMs == portMAX_DELAY);
    auto deadline = std::chrono::steady_clock::now() +
                    std::chrono::milliseconds(forever ? 50 : ticksMs);
    for (;;) {
        if (!q->items.empty()) {
            std::memcpy(out, q->items.front().data(), q->itemSize);
            q->items.pop_front();
            return true;
        }
        if (mock.stop.load()) throw std::runtime_error("stop");
        if (forever) {
            q->cv.wait_for(l, std::chrono::milliseconds(50));
        } else if (q->cv.wait_until(l, deadline) == std::cv_status::timeout
                   && q->items.empty()) {
            return false;
        }
    }
}

struct TaskStop {};
inline void task_wrap(std::function<void()> fn) {
    try { fn(); } catch (const std::runtime_error &) {}
      catch (const TaskStop &) {}
}
inline void xTaskCreatePinnedToCore(void (*fn)(void *), const char *, uint32_t,
                                    void *pv, int, void *, int) {
    std::thread([fn, pv] { task_wrap([fn, pv] { fn(pv); }); }).detach();
}
inline TickType_t xTaskGetTickCount() { return (TickType_t)millis(); }
inline void vTaskDelay(TickType_t ms) { sleep_check((int)ms); }
inline void vTaskDelayUntil(TickType_t *wake, TickType_t incMs) {
    TickType_t now = (TickType_t)millis();
    TickType_t next = *wake + incMs;
    if ((int32_t)(next - now) > 0) sleep_check((int)(next - now));
    *wake = next;
}
inline void vTaskSuspendAll() {}
inline void taskYIELD() {}

class DHT {
public:
    DHT(int, int) {}
    void begin() {}
    float readTemperature() { return mock.dhtT.load(); }
    float readHumidity() { return mock.dhtH.load(); }
};

class MQTTClient {
public:
    explicit MQTTClient(int bufSize = 128) { (void)bufSize; }
    void begin(const char *host, int port, WiFiClient &) {
        host_ = host; port_ = port;
    }
    void setOptions(int ka, bool cs, int to) { (void)ka; (void)cs; (void)to; }
    void onMessage(void (*cb)(String &, String &)) { cb_ = cb; }
    bool connect(const char *id, const char *user = nullptr,
                 const char *pass = nullptr, bool skip = false) {
        (void)id; (void)user; (void)pass; (void)skip;
        mock.connectAttempts++;
        mock.mqttUp = mock.wifiUp.load();
        return mock.mqttUp.load();
    }
    bool subscribe(const char *topic, int qos) {
        mock.subscribed.emplace_back(topic, qos);
        return true;
    }
    bool unsubscribe(const char *) { return true; }
    bool publish(const char *topic, const char *payload, bool retained, int qos) {
        if (!connected()) return false;
        std::lock_guard<std::mutex> l(mock.pubMtx);
        mock.published.push_back({topic, payload, retained, qos});
        return true;
    }
    bool publish(const char *topic, const char *payload) {
        return publish(topic, payload, false, 0);
    }
    bool loop() {
        for (;;) {
            std::pair<std::string, std::string> item;
            {
                std::lock_guard<std::mutex> l(mock.inMtx);
                if (mock.inbox.empty()) break;
                item = mock.inbox.front();
                mock.inbox.pop_front();
            }
            if (cb_) {
                String t(item.first), p(item.second);
                cb_(t, p);
            }
        }
        return true;
    }
    bool connected() { return mock.mqttUp.load(); }
    int lastError() { return 0; }
    bool disconnect() { mock.mqttUp = false; return true; }
    const char *host() const { return host_; }
    int port() const { return port_; }
private:
    const char *host_ = "";
    int port_ = 1883;
    void (*cb_)(String &, String &) = nullptr;
};
