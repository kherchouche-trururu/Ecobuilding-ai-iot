# EcoBuilding AI - Équipe 12 · Contraintes embarquées (E1, tâche 2.1) et choix matériels/logiciels (tâche 2.3)

Ce document est prêt à être repris dans les sections 1-3 du rapport final.
Les étiquettes suivent l'annexe F.7 du cahier des charges : **[M]** mesurée,
**[I]** indicative (simulateur / PC), **[E]** estimée par calcul (méthode
citée à chaque ligne).

## 1. Tableau des contraintes embarquées (E1)

| Contrainte | Valeur cible / limite | Valeur du projet | Méthode et étiquette | Source |
|---|---|---|---|---|
| **Énergie** | autonomie compatible avec un déploiement en nombre ; le nœud est alimenté secteur dans le bâtiment cible | S3 (décision à l'Edge) : **≈ 1,3 mA en moyenne (≈ 32 mAh/jour)**, radio éteinte entre les échantillons ; S2/S1 : **≈ 21,6 mA (≈ 518 mAh/jour)**, radio maintenue associée | Calcul F.7 : I_avg = (I_active·t_active + I_radio·t_radio + I_modem·t_modem)/T_cycle avec I_active = 45 mA / 30 ms, I_radio = 130 mA / 10 ms par trame, I_modem = 20 mA, I_light = 0,8 mA, T_cycle = 2,5 s — constantes documentées dans `tools/compare.py` (**[E]**) | ESP32 datasheet (courants typiques) ; table générée dans `cloud/models/comparative.md` |
| **Mémoire** | ESP32 : ≈ 520 Ko de RAM (F.6) | firmware : 3 tâches de 4 à 6 Ko de pile (≈ 14 Ko) + 2 files de 10 éléments (≈ 0,5 Ko) + buffer offline 240 × 28 o ≈ 6,7 Ko ; modèle Edge : **5 entiers ≈ 20 octets** en RAM/flash ; modèle Fog : 552 Ko sur disque (PC/VM, hors contrainte embarquée) | Comptage statique du code source `edge/vscode/src/sketch.ino` ; sortie de compilation à ajouter après le premier build Wokwi (**[M]** taille fichiers, **[E]** RAM) | cahier des charges F.6 ; sketch.ino |
| **Latence** | décision d'occupation utile en < 1 s de bout en bout | S3 : **≈ 2 µs** sur le nœud ([I], ordre de grandeur firmware ~1 µs) ; S2 : **4,3 ms ± 2,3 (p95 6,7)** ; S1 : **7,5 ms ± 8,8** ; campagne F.7 officielle : **4,6 ms ± 2,2 (p95 5,7, n = 100)** — toutes mesurées avec l'horloge de l'Edge. À noter : les premières campagnes donnaient ≈ 44 ms ; l'écart venait du Nagle du broker (désactivé par `set_tcp_nodelay true`, A/B mesuré 33,6 → 0,9 ms sur la jambe broker) et du fsync SQLite par lecture (passé en WAL, 6,6 → 0,3 ms) — deux réglages documentés dans le rapport | Banc de sonde `tools/latency.py` + `tools/compare.py`, protocole F.7 (**[M]** réseau+fog, **[I]** nœud simulé) | preuves `preuves/validate-*/latency*.log`, `cloud/models/comparative.md` |
| **Coût** | minimiser le coût par point de mesure | nœud ≈ **2 150 DA** (ESP32 DevKit ≈ 1 200 DA, DHT22 ≈ 450 DA, PIR ≈ 250 DA, LDR + fils ≈ 250 DA) ; infrastructure : **0 DA** (PC/VM existante, Docker, offres gratuites) ; coût marginal S1 (trafic cloud) : 0 DA en offre gratuite | Prix catalogue (**[E]**, à remplacer par devis au moment de l'achat) | fiches projet J1 |
| **Justification embarqué vs PC** | — | décision locale sans internet (verrou `mr` + verdict Edge sur le nœud), coût par point ~10× inférieur à un mini-PC, consommation compatible avec un déploiement en nombre, données de présence qui restent locales | Argument repris et chiffré par l'étude comparative S1/S2/S3 (section 4.2 du cahier) | `cloud/models/comparative.md` |

## 2. Choix matériels et logiciels justifiés (tâche 2.3)

| Choix | Justification courte |
|---|---|
| **DHT22 sur GPIO 4** | Température + humidité en un capteur, bibliothèque DHT stable sous ESP32, lisible toutes les 2 s minimum — la période 2,5 s de T1 respecte cette limite |
| **PIR motion sur GPIO 27** | Détection de présence instantanée et disponible en interruption : c'est le capteur événement du projet (chemin événementiel démontrable dans Wokwi) |
| **Potentiomètre sur GPIO 34 (rôle LDR)** | Wokwi n'a pas de photorésistance : le potentiomètre couvre la même plage ADC 0-4095, substitution déclarée au rapport (autorisée par F.1) |
| **ESP32 DevKit v1** | Wi-Fi intégré, FreeRTOS double cœur, ≈ 520 Ko de RAM : la carte cible du module et du cahier des charges |
| **Bibliothèque MQTT (256dpi/arduino-mqtt)** | **Vrai QoS 1** (PUBACK géré) : PubSubClient ne sait publier qu'en QoS 0, le contrat « QoS 1 partout » impose donc cette bibliothèque ; vérifiée contre les sources v2.6.0 |
| **Wokwi (simulateur)** | Obligation E8 de simulation reproductible ; version navigateur pour la démo, version VS Code pour compiler ; le test hôte `tests/fw/` valide en plus la logique du firmware sur PC |
| **Mosquitto 2.x (broker)** | Broker MQTT de référence, mots de passe + ACL natifs : c'est ce qui prouve la sécurité E5 (7/7 tests) |
| **Python 3.10+ / paho-mqtt 2 / scikit-learn** | Pile standard du module pour le fog et l'entraînement (annexe F) ; interface REST sans dépendance (http.server) |
| **SQLite (base)** | Fichier unique sans serveur : suffisant sur le fog, facile à auditer (E6), une seule source de vérité pour l'entraînement |
| **Node-RED (prévu, 5.2)** | Tableau de bord graphique prévu après le J2 (Gantt 6-20 déc.) ; le dashboard terminal sert de v1 et l'API REST alimente Node-RED sans credential MQTT |

## 3. Preuve hôte du firmware (complément E2/E3)

`tests/fw/run.sh` compile le **vrai** `sketch.ino` en C++ sur PC
(HAL simulée : FreeRTOS, MQTT v2.6.0, WiFi, DHT22) et exécute les 3 tâches
dans de vrais threads. **27 vérifications** : période 2,5 s (vTaskDelayUntil),
chemin événementiel PIR (< 1 tick), filtre E3, contrat JSON 8 champs, QoS 1,
mise à jour OTA du modèle appliquée (verdict inversé), buffer offline avec
flush au plus ancien, message de statut retained. Ce test a déjà détecté et
permis de corriger deux défauts réels du firmware (déclaration `emMux` après
usage ; pondération du seuil lumineux incohérente avec la règle documentée).
Il ne remplace pas la compilation Wokwi (E8), qui reste l'action d'équipe
avant la démonstration.
