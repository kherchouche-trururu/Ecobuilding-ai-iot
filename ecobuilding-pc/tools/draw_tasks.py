#!/usr/bin/env python3
import argparse
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / "docs" / "E2_chronogramme.png"

T1 = [0.05, 2.5, 5.0, 7.5, 10.0, 12.5, 15.0]
PIR = 6.0
T1_EVENT = [PIR + 0.02]
LINK_DOWN = (8.0, 11.0)
SEQ = {0.05: 0, 2.5: 1, 5.0: 2, 6.02: 3, 7.5: 4, 10.0: 5, 12.5: 6, 15.0: 7}
PULSE = 0.12

fig, ax = plt.subplots(figsize=(14, 6), dpi=200)

rows = [("T3 mqttTask\n(core 1, prio 1)", 2, "#1f77b4"),
        ("T2 inferTask\n(core 0, prio 1)", 1, "#2ca02c"),
        ("T1 sensorTask\n(core 0, prio 2)", 0, "#d62728")]

for name, y, color in rows:
    ax.hlines(y, 0, 16.8, color="#bbbbbb", lw=0.8, zorder=1)
    ax.text(-0.15, y, name, ha="right", va="center", fontsize=9)

for t in T1:
    ax.add_patch(Rectangle((t, 0), PULSE, 0.55, color="#d62728", zorder=3))
ax.add_patch(Rectangle((T1_EVENT[0], 0), PULSE * 0.5, 0.55, color="#ff7f0e", zorder=4))

for t in T1 + T1_EVENT:
    ax.add_patch(Rectangle((t + PULSE, 1), PULSE * 0.6, 0.55, color="#2ca02c", zorder=3))

for t in T1 + T1_EVENT:
    if LINK_DOWN[0] <= t + PULSE <= LINK_DOWN[1]:
        ax.add_patch(Rectangle((t + PULSE * 1.6, 2), PULSE * 0.8, 0.55,
                               color="#1f77b4", alpha=0.35, hatch="///", zorder=3))
    else:
        ax.add_patch(Rectangle((t + PULSE * 1.6, 2), PULSE * 0.8, 0.55,
                               color="#1f77b4", zorder=3))
ax.add_patch(Rectangle((LINK_DOWN[1] + 0.1, 2), 0.5, 0.55, color="#1f77b4", zorder=4))

ax.annotate("interruption PIR\n(RISING, ISR: drapeau seul)",
            xy=(PIR, 3.05), xytext=(PIR - 2.4, 3.35), fontsize=9,
            arrowprops=dict(arrowstyle="->", color="#ff7f0e"), color="#ff7f0e")

ax.add_patch(Rectangle((LINK_DOWN[0], -0.65), LINK_DOWN[1] - LINK_DOWN[0], 0.35,
                       color="#555555", alpha=0.25, zorder=2))
ax.text((LINK_DOWN[0] + LINK_DOWN[1]) / 2, -0.48,
        "broker coupé (F3): T1 continue, T3 met en file (buffer 240 = 10 min), "
        "flush au plus ancien à la reconnexion",
        ha="center", fontsize=9, color="#333333")

for t, s in SEQ.items():
    ax.text(t + PULSE / 2, -0.16, f"seq={s}", ha="center", fontsize=8, color="#444444")

ax.annotate("", xy=(2.5, 0.75), xytext=(5.0, 0.75),
            arrowprops=dict(arrowstyle="<->", color="#666666"))
ax.text(3.75, 0.82, "période 2,5 s (vTaskDelayUntil)", ha="center", fontsize=9, color="#444444")

ax.set_xlim(-2.4, 16.8)
ax.set_ylim(-0.85, 3.75)
ax.set_yticks([])
ax.set_xlabel("temps (s)", fontsize=10)
ax.set_title("Chronogramme des 3 tâches FreeRTOS - EcoBuilding AI (E2, tâche 3.2)\n"
             "période T1 = 2,5 s · tick = 20 ms · interruption PIR → échantillon "
             "immédiat · T3 QoS 1, buffer offline",
             fontsize=11)
ax.spines[["top", "right", "left"]].set_visible(False)
OUT.parent.mkdir(exist_ok=True)
fig.tight_layout()
fig.savefig(OUT)
print(f"[chronogram] written {OUT}")
