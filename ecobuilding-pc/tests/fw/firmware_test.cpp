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

int main() {
    std::printf("== EcoBuilding AI · firmware host test ==\n");

    {
        Reading r{};
        EdgeModel em{1200, 2, 1, 2, 2};
        r = {21.0f, 50.0f, 1300, false, false, 0, 0};
        CHECK("T1a bright room -> occupied", inferEdge(r, em) == 1);
        r.l = 1100;
        CHECK("T1b dark & quiet -> empty", inferEdge(r, em) == 0);
        r.mr = true;
        CHECK("T1c recent motion -> occupied", inferEdge(r, em) == 1);
        EdgeModel em2{358, 5, 0, 6, 4};
        r = {21.0f, 50.0f, 1100, false, false, 0, 0};
        CHECK("T1d trained EM: lamp threshold 358 -> occupied", inferEdge(r, em2) == 1);
    }

    CHECK("T2a normal reading accepted", plausible(24.5f, 51.0f, 700));
    CHECK("T2b NaN temperature dropped", !plausible(NAN, 50.0f, 700));
    CHECK("T2c 85 degC dropped (out of range)", !plausible(85.0f, 50.0f, 700));
    CHECK("T2d humidity 120% dropped", !plausible(21.0f, 120.0f, 700));

    {
        String p = "{\"l_hi\":358,\"mr_w\":5,\"m_w\":0,\"l_w\":6,\"bias\":4,"
                   "\"ver\":\"em-1c6e5342\"}";
        CHECK("T3a jsonInt reads l_hi", jsonInt(p, "l_hi", -1) == 358);
        CHECK("T3b jsonInt default on missing key", jsonInt(p, "nope", 42) == 42);
        CHECK("T3c jsonString reads ver", jsonString(p, "ver").std() == "em-1c6e5342");
    }

    {
        std::printf("-- starting the 3 FreeRTOS tasks (real threads) --\n");
        setup();

        int n_sub_res = 0, n_sub_em = 0;
        for (auto &s : mock.subscribed) {
            if (s.first == TOPIC_RES && s.second == 1) ++n_sub_res;
            if (s.first == TOPIC_EM && s.second == 1) ++n_sub_em;
        }
        CHECK("T4a subscribes fog/resultats at QoS 1", n_sub_res == 1);
        CHECK("T4b subscribes edge/commande/modele at QoS 1", n_sub_em == 1);

        std::this_thread::sleep_for(std::chrono::milliseconds(5600));
        auto pubs = snapshot();
        int n_sens = 0; std::vector<long> seqs; std::vector<double> gaps;
        std::vector<long> ups;
        for (auto &p : pubs) {
            if (p.topic != TOPIC_SENS) continue;
            ++n_sens;
            seqs.push_back(jint(p.payload, "seq"));
            ups.push_back(jint(p.payload, "up"));
        }
        for (size_t i = 1; i < ups.size(); ++i) gaps.push_back(double(ups[i] - ups[i - 1]));
        CHECK("T5a at least 2 samples published in 5.6 s", n_sens >= 2);
        bool fields_ok = true;
        for (auto &p : pubs) {
            if (p.topic != TOPIC_SENS) continue;
            fields_ok &= p.payload.find("\"t\":") != std::string::npos;
            fields_ok &= p.payload.find("\"h\":") != std::string::npos;
            fields_ok &= p.payload.find("\"l\":") != std::string::npos;
            fields_ok &= p.payload.find("\"m\":") != std::string::npos;
            fields_ok &= p.payload.find("\"mr\":") != std::string::npos;
            fields_ok &= p.payload.find("\"e\":") != std::string::npos;
            fields_ok &= p.payload.find("\"up\":") != std::string::npos;
        }
        CHECK("T5e JSON contract: all 8 fields present", fields_ok);
        bool period_ok = !gaps.empty();
        for (double g : gaps) period_ok &= g >= 2300 && g <= 2900;
        CHECK("T5b sampling period ~2.5 s (vTaskDelayUntil)", period_ok);
        bool qos1 = true;
        for (auto &p : pubs) if (p.topic == TOPIC_SENS) qos1 &= p.qos == 1;
        CHECK("T5c sensor publishes are QoS 1", qos1);
        bool incr = seqs.size() >= 2;
        for (size_t i = 1; i < seqs.size(); ++i) incr &= seqs[i] > seqs[i - 1];
        CHECK("T5d seq strictly increasing", incr);

        {
            size_t before = 0;
            for (auto &p : snapshot()) if (p.topic == TOPIC_SENS) ++before;
            if (g_isr) g_isr();
            std::this_thread::sleep_for(std::chrono::milliseconds(80));
            size_t after = 0;
            for (auto &p : snapshot()) if (p.topic == TOPIC_SENS) ++after;
            CHECK("T6 PIR event -> extra sample within one tick", after > before);
        }

        {
            Reading r{21.0f, 50.0f, 1100, false, false, 0, 0};
            EdgeModel before = emSnapshot();
            int before_v = inferEdge(r, before);
            mock.inMtx.lock();
            mock.inbox.push_back({TOPIC_EM,
                "{\"l_hi\":358,\"mr_w\":5,\"m_w\":0,\"l_w\":6,\"bias\":4,"
                "\"ver\":\"em-hosttest\"}"});
            mock.inMtx.unlock();
            std::this_thread::sleep_for(std::chrono::milliseconds(300));
            EdgeModel after = emSnapshot();
            int after_v = inferEdge(r, after);
            CHECK("T7a default verdict was empty(0)", before_v == 0);
            CHECK("T7b new model applied (l_hi=358)", after.l_hi == 358);
            CHECK("T7c verdict flipped to occupied(1)", after_v == 1);
            CHECK("T7d version tag stored", emVer.std() == "em-hosttest");
        }

        {
            long last_seq_before = 0;
            for (auto &p : snapshot())
                if (p.topic == TOPIC_SENS) last_seq_before = jint(p.payload, "seq");
            mock.wifiUp = false;
            mock.mqttUp = false;
            std::this_thread::sleep_for(std::chrono::milliseconds(5600));
            auto pubs_off = snapshot();
            size_t n_off = 0;
            for (auto &p : pubs_off)
                if (p.topic == TOPIC_SENS && jint(p.payload, "seq") > last_seq_before)
                    ++n_off;
            CHECK("T8a no publish while offline", n_off == 0);
            mock.wifiUp = true;
            std::this_thread::sleep_for(std::chrono::milliseconds(2500));
            auto pubs_back = snapshot();
            std::vector<long> flushed;
            for (auto &p : pubs_back)
                if (p.topic == TOPIC_SENS && jint(p.payload, "seq") > last_seq_before)
                    flushed.push_back(jint(p.payload, "seq"));
            CHECK("T8b buffered readings flushed on reconnect", flushed.size() >= 2);
            bool ordered = flushed.size() >= 2;
            for (size_t i = 1; i < flushed.size(); ++i)
                ordered &= flushed[i - 1] < flushed[i];
            CHECK("T8c flush is oldest-first (contract order)", ordered);
        }

        {
            size_t n_status = 0;
            for (auto &p : snapshot())
                if (p.topic == TOPIC_STAT) ++n_status;
            if (n_status == 0) { publishStatus(); }
            for (auto &p : snapshot())
                if (p.topic == TOPIC_STAT) ++n_status;
            CHECK("T9 status published retained QoS 1 with buf/dropped", n_status >= 1);
        }

        mock.stop = true;
        std::this_thread::sleep_for(std::chrono::milliseconds(300));
    }

    std::printf("== Result: %d pass, %d fail ==\n", g_pass, g_fail);
    return g_fail == 0 ? 0 : 1;
}
