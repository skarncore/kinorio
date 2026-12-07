#!/usr/bin/env bash
# Запуск API CinePick для локальной разработки против NAS.
#
# Подхватывает корневой .env: адреса Arr, Jellyfin и qBittorrent, ключи и
# root folders. Без --env-file uvicorn не читает .env из корня проекта, и
# приложение молча берёт дефолты (127.0.0.1 для всех сервисов).
#
# Использование:
#   scripts/dev.sh                 # 127.0.0.1:8000, автоперезагрузка
#   HOST=0.0.0.0 scripts/dev.sh    # доступ из локальной сети
#   PORT=8001 scripts/dev.sh       # другой порт
#   RELOAD=0 scripts/dev.sh        # без автоперезагрузки
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_FILE="$ROOT/.env"

if [[ ! -f "$ENV_FILE" ]]; then
  echo "нет $ENV_FILE — создайте его из .env.example и заполните адреса NAS" >&2
  exit 1
fi

PY="$ROOT/.venv/bin/python"
if [[ ! -x "$PY" ]]; then
  PY="$(command -v python3 || true)"
  echo "предупреждение: .venv не найден, использую $PY" >&2
fi

if [[ -z "${PY:-}" ]] || ! "$PY" -c "import uvicorn" >/dev/null 2>&1; then
  echo "uvicorn не установлен в $PY" >&2
  echo "  $PY -m pip install -r $ROOT/backend/requirements.txt" >&2
  exit 1
fi

HOST="${HOST:-127.0.0.1}"
PORT="${PORT:-8000}"
RELOAD="${RELOAD:-1}"

if lsof -nP -iTCP:"$PORT" -sTCP:LISTEN >/dev/null 2>&1; then
  echo "порт $PORT уже занят:" >&2
  lsof -nP -iTCP:"$PORT" -sTCP:LISTEN | tail -n +2 >&2
  echo "остановите процесс или задайте другой порт: PORT=8001 scripts/dev.sh" >&2
  exit 1
fi

# Короткая сводка, куда смотрит приложение — чтобы не гадать при 401/502.
echo "CinePick dev → http://$HOST:$PORT"
grep -E '^(RADARR_URL|SONARR_URL|PROWLARR_URL|JELLYFIN_URL|QBITTORRENT_URL)=' "$ENV_FILE" \
  | sed 's/^/  /' || true

ARGS=(app.main:app --host "$HOST" --port "$PORT" --env-file "$ENV_FILE")
[[ "$RELOAD" == "1" ]] && ARGS+=(--reload)

cd "$ROOT/backend"
exec "$PY" -m uvicorn "${ARGS[@]}"
