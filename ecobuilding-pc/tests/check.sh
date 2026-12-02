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
check() {
  local name="$1"; shift
  local logf; logf=$(evlog "$name")
  if "$@" >"$logf" 2>&1; then
    echo "PASS  $name"; PASS=$((PASS+1)); return 0
  else
    echo "FAIL  $name  (details: $logf)"; FAIL=$((FAIL+1)); return 1
  fi
}
skip() {
  echo "SKIP  $1 ($2)"; SKIP=$((SKIP+1)); echo "SKIP: $2" > "$(evlog "$1")"
}
note() { echo "      $1"; }

fogpy() {
  "$PY" -c "
import urllib.request, json
d = json.load(urllib.request.urlopen('http://127.0.0.1:$FOG_API/api/status', timeout=8))
import sys
exec(sys.argv[1])" "$1"
}
cloud_back_and_drain() {
  local i up="" p=""
  for i in $(seq 1 30); do
    if curl -s -m 2 "$CLOUD_URL/api/health" 2>/dev/null | grep -q '"ok": true'; then up="yes"; break; fi
    sleep 1
  done
  [ -n "$up" ] || { echo "cloud did not answer /api/health within 30 s"; return 1; }
  echo "cloud answering after ~${i} s"
  for i in $(seq 1 20); do
    p=$(curl -s -m 4 "http://127.0.0.1:$FOG_API/api/status" 2>/dev/null | \
        "$PY" -c "import json,sys;print(json.load(sys.stdin)['cloud']['pending'])" 2>/dev/null)
    echo "t+${i}s  outbox pending = ${p:-?}"
    [ "$p" = "0" ] && return 0
    sleep 1
  done
  echo "outbox did not drain within 20 s of the cloud returning"
  return 1
}
broker_cut_buffering() {
  local buffered n_after
  docker stop ecobuilding-mosquitto >/dev/null 2>&1
  "$PY" -u tools/simulator.py --broker "$BROKER_HOST" --scenario busy --duration 16 \
        > "$EV/edge-cut.log" 2>&1 &
  CUT_PID=$!
  sleep 12
  buffered=$(grep -c '(buffered)' "$EV/edge-cut.log" 2>/dev/null || true)
  docker start ecobuilding-mosquitto >/dev/null 2>&1
  wait "$CUT_PID" 2>/dev/null
  sleep 8
  n_after=$(fogpy "print(d['readings'])" 2>/dev/null | tail -1)
  echo "edge buffered ${buffered:-0} samples during the cut; fog readings $N_BEFORE -> ${n_after:-?}"
  echo "fog MQTT reconnects logged during the cut: $(grep -c 'connection lost' "$EV/fog.log")"
  [ "${buffered:-0}" -ge 1 ] && [ -n "$n_after" ] && [ "$n_after" -gt "$N_BEFORE" ]
}