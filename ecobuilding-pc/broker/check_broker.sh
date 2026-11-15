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