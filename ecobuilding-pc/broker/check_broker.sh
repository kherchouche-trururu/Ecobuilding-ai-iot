#!/usr/bin/env bash
set -uo pipefail

HOST=${HOST:-127.0.0.1}; PORT=${PORT:-1883}
ROOT="m2i2a/equipe12"

read_kv() {
  awk -F= -v k="$2" '
    $1 ~ "^[[:space:]]*"k"[[:space:]]*$" { sub(/^[^=]*=/,""); gsub(/^[ \t]+|[ \t]+$/,""); print; exit }
  ' "$1" 2>/dev/null
}
read_cols() {
  awk -v k="$2" '$1==k{print $2; exit}' "$1" 2>/dev/null
}

CREDS=""
for f in "${CREDS_FILE:-}" "$HOME/.ecobuilding-ai/broker.env" \
         "$HOME/ecobuilding-ai/broker/.credentials.txt" \
         "$HOME/ecobuilding-ai/fog/.credentials.txt"; do
  [ -n "$f" ] && [ -f "$f" ] && CREDS="$f" && break
done
if [ -z "$CREDS" ]; then
  echo "!! no credentials file found (looked at CREDS_FILE, ~/.ecobuilding-ai/broker.env,"
  echo "   ~/ecobuilding-ai/broker/.credentials.txt, ~/ecobuilding-ai/fog/.credentials.txt)"
  echo "   -> run install.sh, or export CREDS_FILE=/path/to/credentials"; exit 1
fi

EDGE_PW=$(read_kv "$CREDS" EDGE_PW);  [ -z "$EDGE_PW" ] && EDGE_PW=$(read_cols "$CREDS" edge12)
FOG_PW=$(read_kv "$CREDS" FOG_PW);   [ -z "$FOG_PW" ]  && FOG_PW=$(read_cols "$CREDS" fog12)
if [ -z "$EDGE_PW" ] || [ -z "$FOG_PW" ]; then
  echo "!! could not read EDGE_PW/FOG_PW from $CREDS - run install.sh first"; exit 1
fi
echo "credentials: $CREDS"

pass=0; fail=0
check() {
  if [ "$2" -eq "$3" ]; then echo "PASS  $1"; pass=$((pass+1))
  else echo "FAIL  $1 (rc=$3, expected $2)"; fail=$((fail+1)); fi
}

echo "== EcoBuilding AI broker tests =="

mosquitto_pub -h $HOST -p $PORT -t "x" -m "x" >/dev/null 2>&1
check "T1 anonymous refused" 5 $?

mosquitto_pub -h $HOST -p $PORT -u fog12 -P wrongpw -t "x" -m "x" >/dev/null 2>&1
check "T2 wrong password refused" 5 $?

mosquitto_pub -h $HOST -p $PORT -u edge12 -P "$EDGE_PW" \
  -t "$ROOT/edge/capteurs" -m '{"t":22.5,"h":40.1,"l":1500,"m":0}' >/dev/null 2>&1
check "T3 edge12 publish capteurs" 0 $?

timeout 3 mosquitto_sub -v -h $HOST -p $PORT -u fog12 -P "$FOG_PW" \
  -t "$ROOT/fog/resultats" -C 1 > /tmp/t4.out 2>/dev/null &
SUBPID=$!
sleep 0.5
mosquitto_pub -h $HOST -p $PORT -u edge12 -P "$EDGE_PW" \
  -t "$ROOT/fog/resultats" -m "SMUGGLED" >/dev/null 2>&1
sleep 0.3
mosquitto_pub -h $HOST -p $PORT -u edge12 -P "$EDGE_PW" \
  -t "$ROOT/edge/capteurs" -m '{"t":22.5}' >/dev/null 2>&1
wait $SUBPID
if grep -q SMUGGLED /tmp/t4.out 2>/dev/null; then
  check "T4 edge12 blocked on fog/resultats" 1 0
else
  check "T4 edge12 blocked on fog/resultats" 0 0
fi

timeout 3 mosquitto_sub -v -h $HOST -p $PORT -u fog12 -P "$FOG_PW" \
  -t "$ROOT/edge/capteurs" -C 1 > /tmp/t5.out 2>/dev/null &
sleep 0.5
mosquitto_pub -h $HOST -p $PORT -u edge12 -P "$EDGE_PW" \
  -t "$ROOT/edge/capteurs" -m '{"t":23.0}' >/dev/null 2>&1
wait
grep -q "edge/capteurs" /tmp/t5.out 2>/dev/null
check "T5 fog12 receives edge message" 0 $?

mosquitto_pub -h $HOST -p $PORT -u fog12 -P "$FOG_PW" \
  -t "$ROOT/fog/resultats" -m '{"seq":1,"pred":"normal"}' >/dev/null 2>&1
check "T6 fog12 publish resultats" 0 $?

timeout 3 mosquitto_sub -v -h $HOST -p $PORT -u edge12 -P "$EDGE_PW" \
  -t "$ROOT/edge/commande/modele" -C 1 > /tmp/t7.out 2>/dev/null &
sleep 0.5
mosquitto_pub -h $HOST -p $PORT -u fog12 -P "$FOG_PW" -q 1 \
  -t "$ROOT/edge/commande/modele" -m '{"l_hi":1200,"mr_w":2,"m_w":1,"l_w":1,"bias":2,"ver":"test"}' >/dev/null 2>&1
wait
grep -q "edge/commande/modele" /tmp/t7.out 2>/dev/null
check "T7 edge12 reads model topic (OTA path, F.5)" 0 $?

echo
echo "== Result: $pass pass, $fail fail =="
[ $fail -eq 0 ]
