#!/usr/bin/env bash
set -u
cd "$(dirname "$0")/.."
PKG=$(pwd)

BROKER_HOST=${BROKER_HOST:-127.0.0.1}
BROKER_PORT=${BROKER_PORT:-1883}
FOG_API=${FOG_API:-18000}
CLOUD_PORT=${CLOUD_PORT:-18001}
CLOUD_URL="http://127.0.0.1:${CLOUD_PORT}"
PY=${PY:-python3}
TS=$(date +%Y%m%d-%H%M%S)
EV="$PKG/preuves/validate-$TS"
mkdir -p "$EV"
T=$(mktemp -d /tmp/ecobuilding-validate.XXXXXX)
FOG_PID=""; CLOUD_PID=""; DASH_PID=""; CUT_PID=""
trap 'kill $FOG_PID $CLOUD_PID $DASH_PID $CUT_PID 2>/dev/null; [ "$FAIL" = 0 ] && rm -rf "$T"' EXIT

PASS=0; FAIL=0; SKIP=0
evlog() {
  local s; s=$(echo "$1" | tr -c 'A-Za-z0-9\n' '_' | tr -s '_')
  echo "$EV/check-${s%_}.log"
}