#!/usr/bin/env bash
set -uo pipefail

HOST=127.0.0.1; PORT=1883
ROOT="m2i2a/equipe12"
CREDS="$HOME/ecobuilding-ai/broker/.credentials.txt"

EDGE_PW=$(awk '$1=="edge12"{print $2}' "$CREDS")
FOG_PW=$(awk '$1=="fog12"{print $2}' "$CREDS")
if [ -z "$EDGE_PW" ] || [ -z "$FOG_PW" ]; then
  echo "!! could not read passwords from $CREDS - run install.sh first"; exit 1
fi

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

timeout 3 mosquitto_sub -h $HOST -p $PORT -u fog12 -P "$FOG_PW" \
  -t "$ROOT/#" -C 1 > /tmp/t4.out 2>/dev/null &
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

timeout 3 mosquitto_sub -h $HOST -p $PORT -u fog12 -P "$FOG_PW" -t "$ROOT/#" -C 1 > /tmp/t5.out 2>/dev/null &
sleep 0.5
mosquitto_pub -h $HOST -p $PORT -u edge12 -P "$EDGE_PW" \
  -t "$ROOT/edge/capteurs" -m '{"t":23.0}' >/dev/null 2>&1
wait
grep -q "edge/capteurs" /tmp/t5.out 2>/dev/null
check "T5 fog12 receives edge message" 0 $?

mosquitto_pub -h $HOST -p $PORT -u fog12 -P "$FOG_PW" \
  -t "$ROOT/fog/resultats" -m '{"seq":1,"pred":"normal"}' >/dev/null 2>&1
check "T6 fog12 publish resultats" 0 $?

echo
echo "== Result: $pass pass, $fail fail =="
[ $fail -eq 0 ]
