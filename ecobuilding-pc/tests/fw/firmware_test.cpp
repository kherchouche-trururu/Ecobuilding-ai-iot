#include "mocks.h"

MockState mock;
MockSerial Serial;
ESPClass ESP;
WiFiClass WiFi;

#include "../../edge/vscode/src/sketch.ino"

#include <iostream>
static int g_pass = 0, g_fail = 0;
#define CHECK(name, cond) do { \
    if (cond) { std::printf("PASS  %s\n", name); ++g_pass; } \
    else      { std::printf("FAIL  %s\n", name); ++g_fail; } \
} while (0)

static std::vector<MockState::Pub> snapshot() {
    std::lock_guard<std::mutex> l(mock.pubMtx);
    return std::vector<MockState::Pub>(mock.published.begin(), mock.published.end());
}
static long jint(const std::string &json, const char *k) {
    std::string needle = std::string("\"") + k + "\"";
    auto p = json.find(needle);
    if (p == std::string::npos) return -999999;
    return std::strtol(json.c_str() + json.find(':', p) + 1, nullptr, 10);
}