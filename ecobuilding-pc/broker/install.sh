#!/usr/bin/env bash
set -euo pipefail

MOSQ_DIR="$HOME/ecobuilding-ai/broker"
CREDS_FILE="$MOSQ_DIR/.credentials.txt"

echo "== EcoBuilding AI: broker setup =="

if ! command -v mosquitto >/dev/null 2>&1; then
  echo ">> Installing mosquitto + clients (sudo)..."
  sudo apt-get update -qq
  sudo apt-get install -y mosquitto mosquitto-clients
else
  echo ">> mosquitto already installed: $(mosquitto -h 2>&1 | head -1)"
fi

mkdir -p "$MOSQ_DIR"

cd "$MOSQ_DIR"
declare -A PWS
first=1
for u in edge12 fog12; do
  read -r -p "Password for MQTT user '$u': " pw
  if [ $first -eq 1 ]; then
    mosquitto_passwd -b -c passwd "$u" "$pw"
    first=0
  else
    mosquitto_passwd -b passwd "$u" "$pw"
  fi
  PWS[$u]="$pw"
  echo "   user $u added"
done

mkdir -p "$HOME/.ecobuilding-ai"
cat > "$HOME/.ecobuilding-ai/broker.env" <<EOF
# EcoBuilding AI broker credentials (LOCAL FILE - never commit, never zip)
EDGE_PW=${PWS[edge12]}
FOG_PW=${PWS[fog12]}
EOF
chmod 600 "$HOME/.ecobuilding-ai/broker.env"
cp "$HOME/.ecobuilding-ai/broker.env" "$MOSQ_DIR/.credentials.txt"
chmod 600 "$MOSQ_DIR/.credentials.txt"
echo "   credentials written to ~/.ecobuilding-ai/broker.env (chmod 600)"

cat > "$MOSQ_DIR/aclfile" <<'EOF'
# EcoBuilding AI - topic permissions
user edge12
topic write m2i2a/equipe12/edge/capteurs
topic write m2i2a/equipe12/edge/status
topic read  m2i2a/equipe12/edge/commande/modele
topic read  m2i2a/equipe12/fog/resultats

user fog12
topic readwrite m2i2a/equipe12/#
EOF

cat > "$MOSQ_DIR/mosquitto.conf" <<'EOF'
# EcoBuilding AI - local Mosquitto config
listener 1883 0.0.0.0
allow_anonymous false
password_file /home/CHANGEME/ecobuilding-ai/broker/passwd
acl_file /home/CHANGEME/ecobuilding-ai/broker/aclfile
# Nagle off on the broker's sockets: otherwise a client that publishes AND
# subscribes on one connection (fog, ESP32) sees verdicts stalled ~34 ms
# behind the previous PUBACK (Nagle + delayed-ACK), measured A/B 33.6 -> 0.9 ms.
set_tcp_nodelay true
persistence true
persistence_location /home/CHANGEME/ecobuilding-ai/broker/
log_dest file /home/CHANGEME/ecobuilding-ai/broker/mosquitto.log
log_type error
log_type warning
log_type notice
log_type all
connection_messages true
EOF
sed -i "s|/home/CHANGEME|$HOME|g" "$MOSQ_DIR/mosquitto.conf"

echo ">> Stopping system mosquitto service (we run our own config)..."
sudo systemctl stop mosquitto 2>/dev/null || true
sudo systemctl disable mosquitto 2>/dev/null || true

echo
echo "== DONE =="
echo "Start the broker with:"
echo "  mosquitto -c $MOSQ_DIR/mosquitto.conf"
echo
echo "Quick test (two terminals):"
echo "  mosquitto_sub -h 127.0.0.1 -p 1883 -u fog12 -P <pw> -t 'm2i2a/equipe12/#' -v"
echo "  mosquitto_pub -h 127.0.0.1 -p 1883 -u edge12 -P <pw> -t 'm2i2a/equipe12/edge/capteurs' -m '{\"t\":22.5}'"
echo
echo "Credentials stored in $CREDS_FILE and ~/.ecobuilding-ai/broker.env (chmod 600, never zipped)."
