#!/usr/bin/env python3
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Circle, FancyArrowPatch, FancyBboxPatch

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / "docs" / "EcoBuilding_AI_Architecture_E4.png"

EDGE_C, FOG_C, CLOUD_C, EXT_C, INK = "#2e7d32", "#1565c0", "#ef6c00", "#6a1b9a", "#37474f"
EDGE_BG, FOG_BG, CLOUD_BG, EXT_BG = "#eaf5ea", "#e7f0fa", "#fdf1e3", "#f4ecf8"

fig = plt.figure(figsize=(20, 13), dpi=110)
ax = fig.add_axes([0, 0, 1, 1])
ax.set_xlim(0, 100)
ax.set_ylim(0, 100)
ax.axis("off")

def rounded_box(x, y, w, h, fc, ec, lw=1.6, r=0.6, z=2):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle=f"round,pad=0,rounding_size={r}",
                                fc=fc, ec=ec, lw=lw, zorder=z))

def zone(x, y, w, h, color, bg, title, subtitle, why):
    rounded_box(x, y, w, h, bg, color, lw=2.2, r=1.2, z=1)
    ax.text(x + 1.5, y + h - 1.7, title, fontsize=17, fontweight="bold", color=color,
            va="top", ha="left", zorder=3)
    if subtitle:
        ax.text(x + 12.0, y + h - 1.9, subtitle, fontsize=9.6, color="#444444", va="top",
                zorder=3)
    if why:
        ax.text(x + 1.5, y + 0.9, why, fontsize=9.3, style="italic", color="#333333",
                va="bottom", ha="left", zorder=3)

def box(x, y, w, h, title, lines, color, title_fs=11, body_fs=8.6):
    rounded_box(x, y, w, h, "white", color)
    ax.text(x + w / 2, y + h - 1.1, title, fontsize=title_fs, fontweight="bold",
            color=color, ha="center", va="top", zorder=3)
    ax.text(x + w / 2, y + h - 3.6, "\n".join(lines), fontsize=body_fs, color="#222222",
            ha="center", va="top", linespacing=1.4, zorder=3)

def badge(x, y, num, color):
    ax.add_patch(Circle((x, y), 1.0, fc=color, ec="white", lw=1.3, zorder=8))
    ax.text(x, y, str(num), color="white", fontsize=7.8 if len(str(num)) > 1 else 8.6,
            fontweight="bold", ha="center", va="center", zorder=9)

def arrow(p1, p2, num="", color=INK, ls="-", rad=0.0, both=False):
    style = "<|-|>" if both else "-|>"
    ax.add_patch(FancyArrowPatch(p1, p2, arrowstyle=style, mutation_scale=18, lw=1.8,
                                 color=color, linestyle=ls, zorder=6,
                                 connectionstyle=f"arc3,rad={rad}"))
    if num != "":
        badge((p1[0] + p2[0]) / 2, (p1[1] + p2[1]) / 2, num, color)

def legend(x, y, w, h, items, title=None):
    rounded_box(x, y, w, h, "white", "#bbbbbb", lw=1.0, r=0.5, z=4)
    n = len(items)
    step = (h - 0.6) / n
    y0 = y + h - step / 2 - 0.1
    if title:
        ax.text(x + 1.0, y + h - 0.9, title, fontsize=8.8, fontweight="bold",
                color="#333333", va="top", zorder=5)
        y0 -= 1.2
    for i, (num, color, text) in enumerate(items):
        yy = y0 - i * step + (1.2 if title else 0)
        badge(x + 2.0, yy, num, color)
        ax.text(x + 3.6, yy, text, fontsize=8.6, color="#222222", va="center", zorder=5)

ax.text(50, 98.6, "Architecture Edge - Fog - Cloud d'EcoBuilding AI", fontsize=22,
        fontweight="bold", ha="center", va="center", color="#1a1a1a")
ax.text(50, 96.2, "Équipe 12 · M2 I2A · Systèmes Embarqués et IoT — implémentation réelle du "
       "paquet ecobuilding-pc (livrable E4, tâche 2.2)", fontsize=10.5, ha="center",
        color="#555555", va="center")

zone(1.5, 63.5, 97, 30, EDGE_C, EDGE_BG, "EDGE",
     "nœud capteur — ESP32 DevKit v1 sous Wokwi (tâches 3.1 · 3.2)",
     "Pourquoi ici : décision immédiate (≈ µs) sans réseau · le verrou mr et le verdict Edge tournent "
     "sur le nœud · données de présence locales · modèle = 5 entiers")
BY, BH = 67, 15
box(4, BY, 17, BH, "3 capteurs", ["DHT22 : t°, humidité (GPIO 4)", "PIR : mouvement (GPIO 27)",
                                  "LDR / potentiomètre (GPIO 34)", "ADC 12 bits : 0..4095"], EDGE_C)
box(23, BY, 17, BH, "T1 sensorTask", ["core 0 · prio 2 · période 2,5 s", "vTaskDelayUntil (tick 20 ms)",
                                      "filtre de vraisemblance (E3)", "verrou mr = mouvement < 90 s"], EDGE_C)
box(42, BY, 17, BH, "T2 inferTask", ["core 0 · prio 1 · événement", "inférence Edge (S3) : modèle EM",
                                     "l_hi, mr_w, m_w, l_w, bias", "→ verdict e (0/1)"], EDGE_C)
box(61, BY, 17, BH, "T3 mqttTask", ["core 1 · prio 1 · événement", "MQTT QoS 1 (vraie bibliothèque QoS 1)",
                                    "JSON 8 champs toutes les 2,5 s", "buffer offline 240 = 10 min"], EDGE_C)
box(80, BY, 16.5, BH, "Interruption PIR", ["ISR RISING (IRAM_ATTR)", "pose un drapeau, rien d'autre",
                                           "T1 sert l'événement", "en < 1 tick (20 ms)"], EDGE_C, title_fs=10.5)
arrow((21, BY + 7.5), (23, BY + 7.5), "", EDGE_C)
arrow((40, BY + 7.5), (42, BY + 7.5), "", EDGE_C)
arrow((59, BY + 7.5), (61, BY + 7.5), "", EDGE_C)
ax.text(41, BY + 9.2, "rawQ", fontsize=8, color=EDGE_C, ha="center", zorder=5)
ax.text(60, BY + 9.2, "dataQ", fontsize=8, color=EDGE_C, ha="center", zorder=5)
ax.text(50.5, BY - 0.9, "files FreeRTOS : rawQ (T1→T2) · dataQ (T2→T3) · EM protégé par un spinlock",
        fontsize=8.3, color="#555555", ha="center", zorder=5)
arrow((88, BY + BH), (31.5, BY + BH), "", EDGE_C, rad=0.16)
ax.text(60, BY + BH + 3.6, "drapeau pirEvent (ISR → T1)", fontsize=8.4, color=EDGE_C,
        ha="center", zorder=5)

arrow((66, BY), (66, 42), "1", EDGE_C)
arrow((71, 42), (71, BY), "5", FOG_C)
arrow((76, 42), (76, BY), "5b", FOG_C)
legend(4, 48, 58, 14.5, [
    ("1", EDGE_C, "m2i2a/equipe12/edge/capteurs  —  QoS 1 · JSON 8 champs · toutes les 2,5 s"),
    ("", EDGE_C, "(+ m2i2a/equipe12/edge/status, retained, toutes les 30 s)"),
    ("5", FOG_C, "m2i2a/equipe12/fog/resultats  —  QoS 1 : seq, pred, occ, e, lat_ms, ver"),
    ("5b", FOG_C, "m2i2a/equipe12/edge/commande/modele  —  retained : seuils EM (OTA simulé, F.5)"),
])

zone(1.5, 28.5, 97, 18.5, FOG_C, FOG_BG, "FOG",
     "passerelle locale — VM Ubuntu / WSL2 (tâches 4.1 · 4.2 · 5.1)",
     "Pourquoi ici : verdict en ≈ 4 ms sur le réseau local (broker sans Nagle + WAL) · un JSON de ~90 octets toutes les 2,5 s au lieu "
     "d'un flux vers le Cloud · tampon SQLite + outbox en cas de coupure · mots de passe + ACL")
FY, FH = 30.5, 11.5
box(4, FY, 12.5, FH, "REST :8000", ["/api/status · /health", "/api/readings · /verdicts",
                                    "/api/export.csv", "POST /api/reload", "sans credential MQTT"],
    FOG_C, title_fs=10.5, body_fs=8.2)
box(23, FY, 11.5, FH, "SQLite", ["fog/data/", "sensors.db", "readings (dataset 6.1)", "verdicts (occ, e,",
                                 "lat_ms, ver)", "outbox (coupure)"], FOG_C, title_fs=10.5, body_fs=8.2)
box(44, FY, 16, FH, "Service fog", ["login fog12 · MQTT + REST", "stocke · infère (S2) · publie",
                                    "EM retained vers l'Edge", "outbox vers le Cloud",
                                    "tire les modèles du Cloud"], FOG_C, title_fs=10.5, body_fs=8.2)
box(64, FY, 33, FH, "Broker Mosquitto 2.x", ["allow_anonymous false  ·  utilisateurs edge12 / fog12 (mots de passe hachés)",
                                             "ACL par utilisateur et par topic (4.3)", "QoS 1 · retained · persistence"],
    FOG_C, title_fs=11, body_fs=8.6)
arrow((23, FY + 10.5), (16.5, FY + 10.5), "3", FOG_C)
ax.text(19.75, FY + 12.3, "INSERT", fontsize=7.8, color=FOG_C, ha="center", zorder=7)
arrow((16.5, FY + 4), (23, FY + 4), "", FOG_C)
ax.text(19.75, FY + 5.6, "SELECT", fontsize=7.8, color=FOG_C, ha="center", zorder=7)
arrow((44, FY + 10.5), (34.5, FY + 10.5), "3", FOG_C)
ax.text(39.25, FY + 12.3, "readings+verdicts", fontsize=7.8, color=FOG_C, ha="center", zorder=7)
arrow((34.5, FY + 4), (44, FY + 4), "", FOG_C)
ax.text(39.25, FY + 5.6, "fenêtres / métriques", fontsize=7.8, color=FOG_C, ha="center", zorder=7)
arrow((60, FY + 10.5), (64, FY + 10.5), "4", FOG_C)
arrow((64, FY + 4), (60, FY + 4), "2", FOG_C)
legend(63.5, 42.3, 33.5, 4.4, [
    ("4", FOG_C, "verdict QoS 1 → fog/resultats"),
    ("2", FOG_C, "abonnement m2i2a/equipe12/# (capteurs, status)"),
])
arrow((10, FY), (10, 20.5), "6", FOG_C)
ax.text(12.2, 24.5, "GET /api/* sans credential MQTT (E5)", fontsize=8.6, color=FOG_C,
        va="center", zorder=7)

arrow((50, FY), (50, 15), "7", FOG_C)
arrow((55, 15), (55, FY), "8", CLOUD_C)
arrow((60, 15), (60, FY), "9", CLOUD_C)
arrow((40, 15), (47, FY), "8a", CLOUD_C, ls="--")
legend(63.5, 20.6, 33.5, 8.0, [
    ("7", FOG_C, "POST /api/mesures (REST, obligatoire F.2),"),
    ("", FOG_C, "outbox pendant la coupure du Cloud"),
    ("8", CLOUD_C, "GET /api/modele/latest → model_fog.joblib"),
    ("9", CLOUD_C, "POST /api/predict (scénario S1, repli local)"),
    ("8a", CLOUD_C, "livraison par fichier + POST /api/reload"),
])

zone(1.5, 1.5, 24, 18.5, EXT_C, EXT_BG, "EXTÉRIEUR", "",
     "tableau de bord, rapport, journaux — aucun credential MQTT requis")
box(3.5, 5.5, 20, 10, "Clients REST", ["dashboard terminal / navigateur", "Node-RED (5.2, prévu)",
                                       "curl · tests · rapport"], EXT_C, title_fs=10.5)

zone(27.5, 1.5, 71, 18.5, CLOUD_C, CLOUD_BG, "CLOUD",
     "plateforme centrale — API + entraînement (tâches 6.2 · 6.3 · 6.4 · 7.2)",
     "Pourquoi ici : puissance de calcul pour l'entraînement et le ré-entraînement · versionnement des "
     "modèles (sha256) · vue globale et étude comparative S1 / S2 / S3")
box(30, 5.5, 18, 10, "Entraînement", ["scikit-learn : arbre · forêt · EM", "split chronologique sans fuite",
                                      "perte de compression mesurée", "generate_data.py --noise"],
    CLOUD_C, title_fs=10.5)
box(51.5, 5.5, 19, 10, "API Cloud :8001", ["POST /api/mesures (F.2)", "GET /api/modele/info · /latest",
                                           "GET /api/modele/edge", "POST /api/predict (S1)"],
    CLOUD_C, title_fs=10.5)
box(74.5, 5.5, 22.5, 10, "Modèles versionnés", ["cloud/models/ : arbre, forêt (joblib)",
                                                "fog/model_fog.joblib (déployé)", "cloud/edge_model.json (EM → OTA)",
                                                "results.csv · comparative.md"], CLOUD_C, title_fs=10.5)
arrow((48, 10.5), (51.5, 10.5), "8", CLOUD_C)
arrow((70.5, 10.5), (74.5, 10.5), "", CLOUD_C)

rounded_box(1.5, -0.3, 97, 1.6, "#f5f5f5", "#cccccc", lw=1, r=0.4, z=1)
ax.text(50, 0.5, "Numéros = ordre des flux du guide J2  ·  MQTT QoS 1 sur les 4 topics  ·  étiquettes F.7 : "
        "latence Edge [I] · latence Fog / réseau [M] · énergie [E]  ·  mesures : cloud/models/comparative.md",
        fontsize=8.6, ha="center", va="center", color="#444444", zorder=3)

OUT.parent.mkdir(exist_ok=True)
fig.savefig(OUT)
print(f"[architecture] written {OUT}  ({fig.get_size_inches()[0] * 110:.0f} px wide)")
