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