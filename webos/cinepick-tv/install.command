#!/bin/sh
# Двойной клик в Finder (macOS): запускает установщик и оставляет окно открытым.
cd "$(dirname "$0")" || exit 1
sh ./bootstrap.sh "$@"
STATUS=$?
printf "\nНажмите Enter для закрытия..."
read -r _
exit "$STATUS"
