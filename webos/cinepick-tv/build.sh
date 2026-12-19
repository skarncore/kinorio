#!/bin/sh
# Сборка webOS-приложения CinePick (.ipk).
#
# Нужен Node.js/npm: если ares-package не установлен глобально, скрипт
# запускает его через npx из пакета @webos-tools/cli.
set -eu

ROOT="$(cd "$(dirname "$0")" && pwd)"
BUILD="$ROOT/.build"
STAGE="$BUILD/package"
OUT="$BUILD/out"

rm -rf "$STAGE" "$OUT"
mkdir -p "$STAGE" "$OUT"

cp "$ROOT/appinfo.json" "$ROOT/index.html" "$ROOT/app.js" "$ROOT/styles.css" \
  "$ROOT/icon.png" "$ROOT/largeIcon.png" "$STAGE/"

if command -v ares-package >/dev/null 2>&1; then
  ares-package "$STAGE" -o "$OUT"
else
  npx --yes -p @webos-tools/cli ares-package "$STAGE" -o "$OUT"
fi

IPK=$(find "$OUT" -maxdepth 1 -name '*.ipk' | head -1)
if [ -z "$IPK" ]; then
  echo "IPK не найден в $OUT" >&2
  exit 1
fi
cp "$IPK" "$ROOT/cinepick-tv.ipk"
echo "готово: $ROOT/cinepick-tv.ipk"
