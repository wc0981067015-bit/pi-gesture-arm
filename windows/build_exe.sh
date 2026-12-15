#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
OUT="${1:-pi-gesture-arm.exe}"
x86_64-w64-mingw32-gcc -O2 -municode -mwindows -static -o "$OUT" main.c -lshell32 -lole32
echo "EXE built: $OUT"
