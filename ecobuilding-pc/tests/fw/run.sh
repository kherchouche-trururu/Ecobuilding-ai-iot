#!/usr/bin/env bash
set -uo pipefail
cd "$(dirname "$0")"
EXE=fw_test

if [ -n "${COMPILER:-}" ]; then
  CMD=($COMPILER)
elif command -v zig >/dev/null 2>&1; then
  CMD=(zig c++ -std=c++17 -O1)
else
  ZPKG=${ZIGLANG_PKG:-}
  if [ -z "$ZPKG" ]; then
    for c in "$HOME/AppData/Local/Temp/djerbi_zig/pkg" /tmp/djerbi_zig/pkg; do
      [ -d "$c" ] && ZPKG="$c" && break
    done
  fi
  [ -n "$ZPKG" ] && export PYTHONPATH="$ZPKG"
  PYBIN=""
  for cand in ${PY:-} python3 python py; do
    [ -n "$cand" ] || continue
    if command -v "$cand" >/dev/null 2>&1 && "$cand" -m ziglang version >/dev/null 2>&1; then
      PYBIN="$cand"; break
    fi
  done
  if [ -z "$PYBIN" ]; then
    echo "!! no C++ compiler found. Options:" >&2
    echo "   COMPILER='g++ -std=c++17 -O1' bash $0" >&2
    echo "   pip install ziglang && bash $0" >&2
    exit 2
  fi
  CMD=("$PYBIN" -m ziglang c++ -std=c++17 -O1)
fi

echo "== host-side firmware test (real sketch.ino + mock HAL) =="
echo "compiler: ${CMD[*]}"
case "$(uname -s)" in MINGW*|MSYS*|CYGWIN*) EXE=fw_test.exe ;; esac
"${CMD[@]}" -I include -o "$EXE" firmware_test.cpp 2> build_errors.log
rc=$?
if [ $rc -ne 0 ]; then
  echo "!! compilation of sketch.ino FAILED (a real firmware defect):" >&2
  head -40 build_errors.log >&2
  exit 1
fi
./"$EXE"
