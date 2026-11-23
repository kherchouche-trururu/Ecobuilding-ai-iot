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

echo "== EcoBuilding AI · validation suite =="
echo "package: $PKG"
echo "temp:    $T   broker: $BROKER_HOST:$BROKER_PORT"

echo; echo "--- A. broker security ---"
if [ ! -f "$HOME/.ecobuilding-ai/broker.env" ]; then
  for f in "$HOME/ecobuilding-ai/broker/.credentials.txt" \
           "$HOME/ecobuilding-ai/fog/.credentials.txt"; do
    if [ -f "$f" ]; then
      mkdir -p "$HOME/.ecobuilding-ai"
      EDGE_PW=$(awk -F= '$1=="edge12"{print $2}' "$f")
      FOG_PW=$(awk -F= '$1=="fog12"{print $2}' "$f")
      umask 077
      printf 'EDGE_PW=%s\nFOG_PW=%s\n' "$EDGE_PW" "$FOG_PW" > "$HOME/.ecobuilding-ai/broker.env"
      chmod 600 "$HOME/.ecobuilding-ai/broker.env"
      note "mirrored credentials from $f -> ~/.ecobuilding-ai/broker.env"
      break
    fi
  done
fi
[ -f "$HOME/.ecobuilding-ai/broker.env" ] || { echo "FATAL: no credentials file"; exit 1; }
EDGE_PW=$(awk -F= '$1=="EDGE_PW"{sub(/^[^=]*=/,""); sub(/\r$/,""); print}' "$HOME/.ecobuilding-ai/broker.env")
FOG_PW=$(awk -F= '$1=="FOG_PW"{sub(/^[^=]*=/,""); sub(/\r$/,""); print}' "$HOME/.ecobuilding-ai/broker.env")

no_password_in_package() {
  [ -n "$EDGE_PW" ] && [ -n "$FOG_PW" ] || { echo "EDGE_PW / FOG_PW missing from broker.env"; return 1; }
  local hits
  hits=$(grep -r -F -l -f <(printf '%s\n%s\n' "$EDGE_PW" "$FOG_PW") "$PKG" 2>/dev/null || true)
  [ -z "$hits" ] || { echo "a broker password was found in:"; echo "$hits"; return 1; }
  echo "neither of the 2 broker passwords occurs in the $(find "$PKG" -type f | wc -l) files of the package"
}

mosquitto_pub -h "$BROKER_HOST" -p "$BROKER_PORT" -t x -m x >/dev/null 2>&1
rc=$?
if [ "$rc" != "5" ]; then
  note "broker not reachable (rc=$rc) - trying to start the container..."
  if command -v docker >/dev/null 2>&1; then
    docker start ecobuilding-mosquitto >/dev/null 2>&1 || true
    if [ -f "$PKG/broker/mosquitto/passwd" ]; then
      ( cd "$PKG" && docker compose up -d mosquitto ) >/dev/null 2>&1 || true
    fi
    sleep 3
  fi
  mosquitto_pub -h "$BROKER_HOST" -p "$BROKER_PORT" -t x -m x >/dev/null 2>&1
  [ $? = "5" ] || { echo "FATAL: broker unreachable at $BROKER_HOST:$BROKER_PORT"; exit 1; }
fi
note "broker reachable and refusing anonymous (rc=5)"

if command -v mosquitto_pub >/dev/null 2>&1; then
  ( cd broker && HOST="$BROKER_HOST" PORT="$BROKER_PORT" bash check_broker.sh ) \
      > "$EV/broker-tests.txt" 2>&1
  check "A1 broker security 7/7 (6 tutorial + 1 OTA)" bash -c \
    "grep -E '^(PASS|FAIL)' '$EV/broker-tests.txt'; grep -q 'Result: 7 pass, 0 fail' '$EV/broker-tests.txt'"
else
  skip "A1 broker security" "mosquitto_pub not installed"
fi

echo; echo "--- B. dataset + training (no leakage) ---"
check "B1 synth 1h = 1441 CSV lines" bash -c \
  "\"$PY\" fog/generate_data.py --hours 1 --seed 13 --out '$T/ds1.csv' >/dev/null && [ \$(wc -l < '$T/ds1.csv') = 1441 ]"
"$PY" fog/generate_data.py --hours 24 --noise --out "$T/ds24.csv" > "$EV/synth24.log" 2>&1
check "B2 synth 24h noise = 34561 lines" bash -c "[ \$(wc -l < '$T/ds24.csv') = 34561 ]"
note "$(grep 'labels:' "$EV/synth24.log" | sed 's/^ *//')"

"$PY" cloud/train.py --data "$T/ds24.csv" > "$EV/train.log" 2>&1
check "B3 training completes, results.csv has 3 models" bash -c \
  "[ \$(tail -n +2 cloud/models/results.csv | wc -l) = 3 ]"
check "B4 EM model written and valid (5 ints + ver)" "$PY" -c \
  "import json; d=json.load(open('cloud/edge_model.json')); assert all(k in d for k in ('l_hi','mr_w','m_w','l_w','bias','ver')); print('EM', d['ver'], d)"
check "B5 metrics printed for tree, forest, EM" bash -c \
  "grep -q 'Reference - DecisionTree d=5 \[TEST\]' '$EV/train.log' && grep -q 'Advanced - RandomForest 100x8 \[TEST\]' '$EV/train.log' && grep -q 'Edge EM (5 integers) \[TEST\]' '$EV/train.log'"
grep "compression loss" "$EV/train.log" | sed 's/^ */      /' | head -1
grep "infer ~" "$EV/train.log" | sed 's/^ */      /'

echo; echo "--- C. live pipeline (fog + edge + dashboard) ---"
cp fog/model_fog.joblib "$T/model_fog.joblib"
"$PY" -u cloud/server.py --port "$CLOUD_PORT" --db "$T/cloud.db" \
      > "$EV/cloud.log" 2>&1 & CLOUD_PID=$!
"$PY" -u fog/service.py --broker "$BROKER_HOST" --port "$BROKER_PORT" \
      --api-port "$FOG_API" --db "$T/sensors.db" --model "$T/model_fog.joblib" \
      --cloud-url "$CLOUD_URL" --cloud-poll 5 \
      > "$EV/fog.log" 2>&1 & FOG_PID=$!
sleep 5
"$PY" -u tools/monitor.py --broker "$BROKER_HOST" --csv "$T/log.csv" \
      > "$EV/dash.log" 2>&1 & DASH_PID=$!
sleep 1
"$PY" -u tools/simulator.py --broker "$BROKER_HOST" --scenario busy --duration 10 \
      > "$EV/edge.log" 2>&1
sleep 3

check "C1 fog connected and subscribed" bash -c "grep -q 'connected, subscribing m2i2a/equipe12/#' '$EV/fog.log'"
check "C2 REST /api/health = {ok:true}" bash -c \
  "[ \"\$(curl -s -m 5 http://127.0.0.1:$FOG_API/api/health)\" = '{\"ok\": true}' ]"
check "C3 fog model loaded (not rules-v1)" fogpy "assert d['model'] != 'rules-v1', d['model']"
check "C4 readings stored (>0)" fogpy "assert d['readings'] > 0, d['readings']"
check "C5 verdicts carry occ, e, lat_ms" "$PY" -c "
import urllib.request, json
v = json.load(urllib.request.urlopen('http://127.0.0.1:$FOG_API/api/verdicts?n=3', timeout=8))
assert v and all(('occ' in r and 'lat_ms' in r and 'ver' in r) for r in v)"
check "C6 edge saw fog verdicts (echo)" bash -c "grep -q 'fog says' '$EV/edge.log'"
check "C7 dashboard verdicts + CSV header" bash -c \
  "grep -q 'verdict' '$EV/dash.log' && head -1 '$T/log.csv' | grep -q 'iso_ts,t,h,l,m,mr,e,seq'"
check "C8 edge online in /api/status" fogpy "assert d['edge']['online'] is True"
check "C9 edge status message received" fogpy "assert d['edge']['status'] is not None"

mosquitto_pub -h "$BROKER_HOST" -p "$BROKER_PORT" -u edge12 -P "$EDGE_PW" -q 1 \
  -t m2i2a/equipe12/edge/capteurs -m '{"t":23.0}' >/dev/null 2>&1
sleep 1
check "C10 malformed message rejected and counted" fogpy "assert d['bad_messages'] >= 1"
check "C11 fog still healthy after bad input" fogpy "assert d['mqtt'] is True"
check "C12 unknown REST route -> 404" bash -c \
  "[ \"\$(curl -s -o /dev/null -w '%{http_code}' -m 5 http://127.0.0.1:$FOG_API/api/nope)\" = '404' ]"
check "C13 export.csv joins readings+verdicts" bash -c \
  "curl -s 'http://127.0.0.1:$FOG_API/api/export.csv' | head -1 | grep -q 'ts,t,h,l,m,mr,e,seq,up,occ,lat_ms,ver'"

echo; echo "--- D. latency bench (F.7) ---"
if command -v mosquitto_pub >/dev/null 2>&1; then
  "$PY" -u tools/latency.py --broker "$BROKER_HOST" --n 30 > "$EV/latency30.log" 2>&1
  check "D1 latency 30 probes + CSV" bash -c \
    "grep -q 'mean :' '$EV/latency30.log' && [ -f tools/latency_results.csv ]"
  note "$(grep 'mean :' "$EV/latency30.log" | sed 's/^ *//' | head -1)"
  "$PY" -u tools/latency.py --broker "$BROKER_HOST" --n 100 > "$EV/latency100.log" 2>&1
  check "D2 latency 100 probes (official F.7 campaign)" bash -c \
    "grep -q 'mean :' '$EV/latency100.log' && grep -q 'p95' '$EV/latency100.log'"
  note "mean=$(grep 'mean :' "$EV/latency100.log" | awk '{print $3}') ms  std=$(grep 'std' "$EV/latency100.log" | awk '{print $3}') ms  p95=$(grep 'p95' "$EV/latency100.log" | awk '{print $3}') ms"
  cp tools/latency_results.csv "$EV/latency100.csv"
  check "D3 probes kept out of the dataset (probe flag)" "$PY" -c "
import urllib.request, json
base = 'http://127.0.0.1:$FOG_API/api/readings?n=1000&probe='
p1 = json.load(urllib.request.urlopen(base + '1', timeout=8))
p0 = json.load(urllib.request.urlopen(base + '0', timeout=8))
assert p1 and all(r['probe'] == 1 for r in p1), 'probes missing from probe=1'
assert p0 and all(r['probe'] == 0 for r in p0), 'probes leaked into real readings'
print(f'{len(p0)} real readings, {len(p1)} probes visible only via probe=1')"
else
  skip "D1-D3 latency bench" "mosquitto clients not installed"
fi

echo; echo "--- E. fog -> cloud (F.5) ---"
check "E1 cloud received forwarded verdicts" "$PY" -c "
import urllib.request, json
s = json.load(urllib.request.urlopen('$CLOUD_URL/api/status', timeout=8))
assert s['mesures'] > 0, s['mesures']
print('mesures on the cloud:', s['mesures'])"
M_BEFORE=$("$PY" -c "
import urllib.request, json
print(json.load(urllib.request.urlopen('$CLOUD_URL/api/status', timeout=8))['mesures'])" 2>/dev/null)
kill "$CLOUD_PID" 2>/dev/null; wait "$CLOUD_PID" 2>/dev/null; CLOUD_PID=""
"$PY" -u tools/simulator.py --broker "$BROKER_HOST" --scenario busy --duration 8 \
      > "$EV/edge2.log" 2>&1
sleep 2
check "E2 cloud cut -> verdicts buffered in the fog outbox" fogpy \
  "assert d['cloud']['pending'] >= 1, d['cloud']; print('cloud ok =', d['cloud']['ok'], '/ outbox pending =', d['cloud']['pending'])"
P_AT_CUT=$(fogpy "print(d['cloud']['pending'])" 2>/dev/null | tail -1)
"$PY" -u cloud/server.py --port "$CLOUD_PORT" --db "$T/cloud.db" \
      > "$EV/cloud2.log" 2>&1 & CLOUD_PID=$!
check "E3 cloud back -> outbox drains to 0" cloud_back_and_drain
check "E4 the buffered verdicts specifically arrived" "$PY" -c "
import urllib.request, json
n = json.load(urllib.request.urlopen('$CLOUD_URL/api/status', timeout=8))['mesures']
before, buffered = int('${M_BEFORE:-0}'), int('${P_AT_CUT:-0}')
print(f'cloud mesures {before} -> {n}; buffered during the cut: {buffered}')
assert n - before >= buffered >= 1, (n, before, buffered)"

OLD_VER=$(fogpy "print(d['model_version'])" 2>/dev/null | tail -1)
if [ -f cloud/models/model_forest.joblib ] && [ -n "$OLD_VER" ]; then
  cp cloud/models/model_forest.joblib cloud/models/model_fog.joblib
  sleep 12
  check "E5 new model pulled from the cloud and hot-reloaded" fogpy \
    "assert d['model_version'] != '$OLD_VER' and d['model'] == 'RandomForestClassifier', (d['model_version'], d['model']); print(d['model_version'], d['model'])"
  cp cloud/models/model_tree_d5.joblib cloud/models/model_fog.joblib
else
  skip "E5 model pull" "no training archive found"
fi

check "E6 edge applied the retained model update (OTA sim)" bash -c \
  "grep -q 'model update applied' '$EV/edge.log' && grep -q 'em-' '$EV/edge.log'"

echo; echo "--- F. robustness ---"
"$PY" -u tools/simulator.py --broker "$BROKER_HOST" --scenario busy --duration 8 \
      --fault sensor --fault-every 3 > "$EV/edge-fault.log" 2>&1
check "F1 sensor faults dropped by the E3 filter" bash -c \
  "grep -q 'implausible reading dropped' '$EV/edge-fault.log'"
"$PY" -u tools/simulator.py --broker "$BROKER_HOST" --scenario busy --duration 12 \
      --fault loss > "$EV/edge-loss.log" 2>&1
check "F2 message loss injected and logged" bash -c \
  "grep -q 'lost on the wire' '$EV/edge-loss.log'"

N_BEFORE=$(fogpy "print(d['readings'])" 2>/dev/null | tail -1)
if [ "$BROKER_HOST" = "127.0.0.1" ] && command -v docker >/dev/null 2>&1; then
  check "F3 broker cut: edge buffers and flushes on reconnect" broker_cut_buffering
else
  skip "F3 broker cut" "needs docker + local broker"
fi

echo; echo "--- G. hygiene + firmware structure (E2) ---"
check "G1 no password anywhere in the package" no_password_in_package
SKETCH=edge/vscode/src/sketch.ino
check "G2 firmware: 3 FreeRTOS tasks (E2)" bash -c "[ \$(grep -c xTaskCreatePinnedToCore '$SKETCH') = 3 ]"
check "G3 firmware: 2 queues (E2)" bash -c "[ \$(grep -c xQueueCreate '$SKETCH') = 2 ]"
check "G4 firmware: 1 PIR interrupt (E2)" bash -c "[ \$(grep -c attachInterrupt '$SKETCH') = 1 ]"
check "G5 firmware: stable period vTaskDelayUntil (E2)" bash -c "grep -q vTaskDelayUntil '$SKETCH'"
check "G6 firmware: E3 plausibility filter + 90 s latch" bash -c \
  "grep -q 'implausible reading dropped' '$SKETCH' && grep -q 90000 '$SKETCH'"
check "G7 firmware: QoS 1 publish on the sensor topic" bash -c \
  "grep -q 'publish(TOPIC_SENS, b, false, 1)' '$SKETCH'"
check "G9 firmware: MQTT library = MQTT (QoS 1 capable), not PubSubClient" bash -c \
  "grep -q '#include <MQTT.h>' '$SKETCH' && ! grep -q 'PubSubClient.h' '$SKETCH' && grep -q '^MQTT$' edge/vscode/libraries.txt"
check "G10 firmware: model update on retained topic edge/commande/modele" bash -c \
  "grep -q 'TOPIC_EM' '$SKETCH' && grep -q 'edge/commande/modele' '$SKETCH'"
check "G8 package: README + requirements present" bash -c "[ -f README.md ] && [ -f requirements.txt ]"
check "G11 Wokwi project stays credential-free (option A: empty MQTT_USER/PASS)" bash -c \
  "grep -q 'const char\* MQTT_USER = \"\"' '$SKETCH' && grep -q 'const char\* MQTT_PASS = \"\"' '$SKETCH'"

echo; echo "--- H. firmware logic on the host (real sketch.ino, mock HAL) ---"
bash tests/fw/run.sh > "$EV/firmware-host.log" 2>&1
HRC=$?
if [ "$HRC" = "2" ]; then
  skip "H1 firmware host test" "no C++ compiler (pip install ziglang, or COMPILER=g++)"
else
  check "H1 firmware host test: real sketch.ino on the mock HAL" bash -c \
    "[ '$HRC' = 0 ] && grep -o '[0-9]* pass, [0-9]* fail' '$EV/firmware-host.log' | tail -1 || { tail -20 '$EV/firmware-host.log'; exit 1; }"
fi

kill "$DASH_PID" 2>/dev/null
echo
echo "==============================================="
echo "== Result: $PASS pass, $FAIL fail, $SKIP skip =="
echo "==============================================="
{
  echo "PASS=$PASS FAIL=$FAIL SKIP=$SKIP   $(date)"
  echo "latency30:  $(grep 'mean :' "$EV/latency30.log" 2>/dev/null | sed 's/^ *//')"
  echo "latency100: $(grep 'mean :' "$EV/latency100.log" 2>/dev/null | sed 's/^ *//')  std=$(grep 'std ' "$EV/latency100.log" 2>/dev/null | awk '{print $3}')"
} > "$EV/summary.txt"
cp "$T/ds1.csv" "$EV/ds1.csv" 2>/dev/null || true
echo "evidence: $EV"
[ "$FAIL" = "0" ]
