# EcoBuilding AI - comparative study S1/S2/S3 (task 7.2)

Measured 2026-12-04 18:32 on 127.0.0.1:1883, 30 probes per scenario (probe protocol, Annexe F.7).

| Metric | S3 tout-Edge | S2 Fog | S1 tout-Cloud |
|---|---|---|---|
| Decision latency | 0.0022 ms [I] (simulated node; firmware order: ~1 us) | 4.3 ms [M] RTT edge->fog->edge, std 2.3 ms, p95 6.7 ms (n=30) | 7.5 ms [M] RTT edge->fog->cloud->fog->edge, std 8.8 ms, p95 7.3 ms (n=30) |
| Network volume | 0 B/min | up 2112 B/min, down 3216 B/min | up 16128 B/min, down 16176 B/min |
| Model on the layer | EM, 139 B [M] | joblib, 2 Ko [M] | joblib, 2 Ko [M] |
| Model quality (test F1) | 0.9848 [M] | 0.9848 [M] | 0.9848 [M] |
| Robustness | broker down: keeps deciding + buffers 240 samples (10 min) [M]; no dependency on fog/cloud | broker down: fog keeps its data; edge buffers [M]; cloud down: no impact (decision is local) [M] | cloud down: fog falls back to its local model, verdicts continue (6/6 answered during the crash) [M] |
| Energy (node) | see below [E] | see below [E] | see below [E] |
| Cost (infra) | 0 DA (existing PC/VM) [E] | 0 DA [E] | 0 DA (free tier) [E] |

## Energy estimate of the node [E]

Not measurable in simulation (Annexe F.1): estimated with the
F.7 formula  I_avg = (I_active x t_active + I_radio x t_radio + I_sleep x t_sleep) / T_cycle,
typical ESP32 datasheet values, assumptions:

- I_active = 45.0 mA for 30.0 ms per sample (CPU + DHT22 polling), T_cycle = 2.5 s
- I_radio = 130.0 mA for 10.0 ms per MQTT frame exchanged (publish QoS 1, or verdict received)
- I_modem = 20.0 mA while Wi-Fi stays associated (modem-sleep); I_light = 0.8 mA in light sleep (radio off, RTC wake-up)

| Scenario | Radio use of the node | I_avg | mAh/day | vs S2 |
|---|---|---|---|---|
| S3 tout-Edge | off between samples (light sleep), 1 status sync / 5 min | 1.3 mA | 32 | x16.0 |
| S2 Fog | kept associated, 1 publish + 1 verdict per sample | 21.6 mA | 518 | x1.0 |
| S1 tout-Cloud | same as S2 for the node (cloud leg is on the fog) | 21.6 mA | 518 | x1.0 |

The node draws the same current in S2 and S1 (the cloud leg is on the
fog, not on the node): what the Edge placement buys is the ability to
switch the radio off between decisions.
