# Tableau de bord Node-RED (tâche 5.2, E6)

Le tableau de bord graphique du projet. Il ne se connecte **jamais au broker
MQTT** : il consomme uniquement l'API REST du fog (`/api/readings`,
`/api/verdicts`, `/api/status`), comme l'exige E5 — aucun credential dans le
flux, donc rien à filtrer dans le rapport.

> **Vérifié** : le flux (`tools/node-red-flow.json`, 24 nœuds) a été déployé
> dans un Node-RED réel avec la palette `node-red-dashboard` — déploiement
> accepté, les 10 widgets (`ui_gauge` ×2, `ui_chart`, `ui_text` ×7) bien
> enregistrés, les 3 endpoints REST interrogés sont ceux de la suite C2/C5/C8.

## 1. Installation (2 min)

1. Node-RED : soit le service `nodered` de `docker-compose.yml`
   (`docker compose up -d nodered`, interface sur http://localhost:1880),
   soit un Node-RED local (`npm install -g node-red` puis `node-red`).
2. Installer la palette **node-red-dashboard** (Menu → Manage palette →
   Install → `node-red-dashboard`). Les nœuds `ui_*` du flux en dépendent —
   c'est l'étape qui a été vérifiée avec ce flux exact.
3. Menu → Import → coller le contenu de `tools/node-red-flow.json`
   (ou pointer vers le fichier) → Import → Deploy.
4. Ouvrir http://localhost:1880/ui : trois groupes
   **Capteurs** (température, humidité, courbe LDR, PIR),
   **Verdicts** (occupée/vide + accord Edge/Fog),
   **Santé du système** (edge en ligne, compteurs SQLite, version du modèle,
   état du lien cloud / outbox).

## 2. Adresse du fog

| Node-RED tourne où | URL utilisée par le flux |
|---|---|
| sur le PC hôte (npm local) | `http://127.0.0.1:8000/api/...` (déjà dans le flux) |
| dans docker-compose | remplacer `127.0.0.1:8000` par `fog:8000` dans les 3 nœuds *http request* (le service s'appelle `fog` sur le réseau compose) |

## 3. Ce que la démo doit montrer

- la courbe LDR qui suit les lampes (le seuil ≈ 1200 du modèle EM est
  visible à l'œil) ;
- le verdict fog `OCCUPÉE`/`VIDE` et la latence `lat_ms` affichée (~4 ms) ;
- **l'accord Edge/Fog** : la ligne passe en `DÉSACCORD` si l'on publie un
  modèle EM différent sur le topic retained `edge/commande/modele` (OTA
  simulé, F.5) — c'est la démonstration S3 du rapport ;
- **l'outbox** : tuer le cloud, la ligne cloud passe à `coupé · N en attente`,
  la relancer, elle repasse à `à jour` (E3, F.5).

## 4. Pourquoi du REST et pas MQTT-in

E5 impose que les clients de supervision n'aient pas de credential MQTT : le
fog joue le rôle de passerelle (broker MQTT d'un côté, REST de l'autre). Le
polling 2-2,5 s est suffisant pour un tableau de bord de bâtiment et évite
tout nœud `mqtt in` (donc tout mot de passe dans le fichier de flux, qui
finirait sinon exporté/commité).

`tools/monitor.py` reste le tableau de bord terminal de secours (v1, aucun
prérequis) — les deux cohabitent.
