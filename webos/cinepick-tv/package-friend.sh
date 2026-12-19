#!/bin/sh
# Собирает zip для передачи другу: ipk + автоустановщик + инструкция.
set -eu

ROOT="$(cd "$(dirname "$0")" && pwd)"
ZIP="$ROOT/cinepick-tv-webos.zip"

cd "$ROOT"
rm -f "$ZIP"
zip -q -r "$ZIP" \
  cinepick-tv.ipk \
  install.mjs \
  install.ps1 \
  bootstrap.sh \
  install.sh \
  install.command \
  install.cmd \
  INSTALL.ru.txt

echo "готово: $ZIP"
