#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/mosquitto"

if [ -f passwd ]; then
  echo ">> passwd already exists - nothing to do (delete it to regenerate)"
  exit 0
fi

if [ "$#" -ge 2 ]; then
  EDGE_PW="$1"; FOG_PW="$2"
else
  EDGE_PW=$(openssl rand -base64 18 | tr '+/' 'XX')
  FOG_PW=$(openssl rand -base64 18 | tr '+/' 'XX')
fi

IMAGE=eclipse-mosquitto:2
docker image inspect "$IMAGE" >/dev/null 2>&1 || docker pull "$IMAGE"

docker run --rm --user root -v "$PWD:/mosquitto/config" \
  --entrypoint mosquitto_passwd "$IMAGE" -b -c /mosquitto/config/passwd edge12 "$EDGE_PW"
docker run --rm --user root -v "$PWD:/mosquitto/config" \
  --entrypoint mosquitto_passwd "$IMAGE" -b    /mosquitto/config/passwd fog12  "$FOG_PW"
chown 1883:1883 passwd 2>/dev/null || true
chmod 640 passwd

ENV_FILE="$HOME/.ecobuilding-ai/broker.env"
mkdir -p "$HOME/.ecobuilding-ai"
umask 077
printf '# EcoBuilding AI broker credentials (LOCAL FILE - never commit, never zip)\nEDGE_PW=%s\nFOG_PW=%s\n' \
  "$EDGE_PW" "$FOG_PW" > "$ENV_FILE"
chmod 600 "$ENV_FILE"

echo ">> passwd written to $(pwd)/passwd (mode $(stat -c %a passwd))"
echo ">> credentials written to $ENV_FILE (chmod 600, never committed)"
echo ">> start the broker:  docker compose up -d mosquitto"
echo ">> test it:            bash broker/check_broker.sh"
