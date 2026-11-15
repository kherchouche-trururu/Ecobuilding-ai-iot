#!/usr/bin/env bash
set -uo pipefail

HOST=${HOST:-127.0.0.1}; PORT=${PORT:-1883}
ROOT="m2i2a/equipe12"

read_kv() {
  awk -F= -v k="$2" '
    $1 ~ "^[[:space:]]*"k"[[:space:]]*$" { sub(/^[^=]*=/,""); gsub(/^[ \t]+|[ \t]+$/,""); print; exit }
  ' "$1" 2>/dev/null
}