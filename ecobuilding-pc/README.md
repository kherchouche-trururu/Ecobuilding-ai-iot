# EcoBuilding

ESP32, MQTT et services Python pour suivre une salle et comparer les predictions
sur le noeud, le PC et le serveur.

## Lancement local

Python 3.11+, Mosquitto et g++ sont necessaires pour les tests PC.

```sh
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
bash broker/install.sh
python3 fog/generate_data.py --hours 24 --noise
python3 cloud/train.py --data fog/data/dataset.csv
```

Lancer ensuite dans des terminaux separes :

```sh
python3 cloud/server.py
python3 fog/service.py --cloud-url http://127.0.0.1:8001
python3 tools/simulator.py --scenario busy
python3 tools/monitor.py
```

Etat du fog : http://127.0.0.1:8000/api/status.
Etat du cloud : http://127.0.0.1:8001/api/health.

Les mots de passe restent dans ~/.ecobuilding-ai/broker.env ou dans les variables
EDGE_PW et FOG_PW. Le fichier de mots de passe du broker se genere localement.
Les ACL se trouvent dans broker/mosquitto/acl.

## Tests et mesures

```sh
COMPILER='g++ -std=c++17 -O1' bash tests/check.sh
python3 tools/latency.py --help
python3 tools/compare.py --help
```

La suite lance ses services sur des ports temporaires et conserve ses logs dans
preuves/. Le test de coupure du broker utilise Docker ; sans conteneur local,
il est ignore. Le test C++ verifie la logique du sketch avec des mocks, pas le
materiel ESP32 ni sa radio.

## Fichiers

- edge/vscode/src/sketch.ino : firmware pour Wokwi.
- fog/ : acquisition MQTT, stockage et inference locale.
- cloud/ : entrainement et API HTTP.
- tools/ : simulateur, affichage et mesures.
- tests/ : verification de la chaine et test C++ sur PC.
- docs/ : schemas et notes du projet.

Le format MQTT reste celui du projet d'origine : topics sous m2i2a/equipe12/,
mesures t, h, l, m et mr, verdicts avec seq, occ et e. Les sondes de latence
restent hors du jeu d'entrainement. Base du projet : EcoBuilding AI, equipe 12.
