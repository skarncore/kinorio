#!/bin/sh
# Запуск автоустановщика в терминале (macOS/Linux).
# Node.js и @webos-tools/cli установщик скачает сам при необходимости.
cd "$(dirname "$0")" || exit 1
exec sh ./bootstrap.sh "$@"
