#!/usr/bin/env sh
# CinePick: установка «под ключ» на Docker Compose.
# Скрипт ничего не публикует и не меняет .env с секретами без --force.
set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
cd "$ROOT"

FORCE=0
MODE="install"
PURGE=0
for arg in "$@"; do
  case "$arg" in
    --force) FORCE=1 ;;
    --update) MODE="update" ;;
    --uninstall) MODE="uninstall" ;;
    --purge) MODE="uninstall"; PURGE=1 ;;
    --backup) MODE="backup" ;;
    -h|--help)
      echo "Usage: ./install.sh [--force|--update|--uninstall [--purge]|--backup]"
      echo "  (без аргументов)  установка; если .env уже есть — обновление"
      echo "  --update          пересобрать и поднять api/web/worker"
      echo "  --uninstall       остановить и удалить контейнеры, данные сохранить"
      echo "  --purge           то же + удалить базы и файлы (спросит подтверждение)"
      echo "  --backup          дамп PostgreSQL в ./backups (хранится 14 дней)"
      exit 0
      ;;
    *) echo "Unknown argument: $arg" >&2; exit 2 ;;
  esac
done

if ! command -v docker >/dev/null 2>&1; then
  echo "Docker не найден. Установите Docker Desktop / Docker Engine." >&2
  exit 1
fi

if docker compose version >/dev/null 2>&1; then
  COMPOSE="docker compose"
elif command -v docker-compose >/dev/null 2>&1; then
  COMPOSE="docker-compose"
else
  echo "Docker Compose не найден (нужен docker compose или docker-compose)." >&2
  exit 1
fi

COMPOSE_ARGS="-f docker-compose.yml -f compose.install.yml"

rand_hex() {
  if command -v openssl >/dev/null 2>&1; then
    openssl rand -hex "$1"
  else
    od -An -N "$1" -tx1 /dev/urandom | tr -d ' \n'
  fi
}

rand_fernet() {
  if command -v openssl >/dev/null 2>&1; then
    openssl rand -base64 32 | tr '+/' '-_' | tr -d '\n'
  else
    python3 -c 'import base64,os; print(base64.urlsafe_b64encode(os.urandom(32)).decode())'
  fi
}

lan_ip() {
  if command -v ip >/dev/null 2>&1; then
    ip route get 1.1.1.1 2>/dev/null | awk '{for (i=1;i<=NF;i++) if ($i=="src") {print $(i+1); exit}}'
    return
  fi
  if command -v ipconfig >/dev/null 2>&1; then
    ipconfig getifaddr en0 2>/dev/null || ipconfig getifaddr en1 2>/dev/null
    return
  fi
  echo "127.0.0.1"
}

set_env() {
  key=$1
  value=$2
  tmp=".env.tmp"
  grep -v "^${key}=" .env > "$tmp" || true
  printf '%s=%s\n' "$key" "$value" >> "$tmp"
  mv "$tmp" .env
}

PUID=${PUID:-$(id -u)}
PGID=${PGID:-$(id -g)}
TZ=${TZ:-Europe/Moscow}
LAN_IP=${LAN_IP:-$(lan_ip)}
LAN_IP=${LAN_IP:-127.0.0.1}
WEB_PORT=${WEB_PORT:-8080}
PROWLARR_PORT=${PROWLARR_PORT:-9696}
RADARR_PORT=${RADARR_PORT:-7878}
SONARR_PORT=${SONARR_PORT:-8989}
QBITTORRENT_PORT=${QBITTORRENT_PORT:-8081}
JELLYFIN_PORT=${JELLYFIN_PORT:-8096}
JELLYSEERR_PORT=${JELLYSEERR_PORT:-5055}

PG_PASS=$(rand_hex 24)
WEB_PASS=$(rand_hex 12)
SETUP_TOKEN=$(rand_hex 24)
WEBHOOK_TOKEN=$(rand_hex 24)
SECRETS_KEY=$(rand_fernet)

wait_health() {
  i=0
  while [ "$i" -lt 60 ]; do
    # shellcheck disable=SC2086
    cid=$($COMPOSE $COMPOSE_ARGS ps -q api 2>/dev/null || true)
    if [ -n "$cid" ]; then
      state=$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' "$cid" 2>/dev/null || true)
      if [ "$state" = "healthy" ] || [ "$state" = "running" ]; then
        echo "CinePick отвечает (api: $state)."
        return 0
      fi
    fi
    i=$((i + 1))
    sleep 2
  done
  echo "CinePick не поднялся за 2 минуты — проверьте: docker compose logs api" >&2
  return 1
}

backup_db() {
  ts=$(date +%Y%m%d-%H%M%S)
  mkdir -p backups
  out="backups/cinepick-$ts.dump"
  # shellcheck disable=SC2086
  if $COMPOSE $COMPOSE_ARGS exec -T db sh -c \
    'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' > "$out" && [ -s "$out" ]; then
    find backups -name 'cinepick-*.dump' -mtime +14 -delete
    echo "Бэкап: $out ($(wc -c < "$out") байт). Копии старше 14 дней удалены."
  else
    rm -f "$out"
    echo "Бэкап не удался: контейнер db не запущен или pg_dump вернул ошибку." >&2
    return 1
  fi
}

if [ "$MODE" = "backup" ]; then
  backup_db
  exit $?
fi

if [ "$MODE" = "uninstall" ]; then
  # shellcheck disable=SC2086
  COMPOSE_ALL="$COMPOSE $COMPOSE_ARGS --profile companions --profile extras --profile worker --profile jellyseerr"
  if [ "$PURGE" -eq 1 ]; then
    if [ "${CONFIRM_PURGE:-}" != "yes" ]; then
      printf 'Удалить базу, медиатеку и настройки без возможности отката? Введите yes: '
      read -r answer || answer=""
      [ "$answer" = "yes" ] || { echo "Отменено."; exit 1; }
    fi
    $COMPOSE_ALL down -v --remove-orphans
    echo "Контейнеры, тома и данные удалены."
  else
    $COMPOSE_ALL down --remove-orphans
    echo "Контейнеры остановлены. Данные в ./data и томе cinepick-pg сохранены."
  fi
  exit 0
fi

if [ "$MODE" != "update" ] && [ -f .env ] && [ "$FORCE" -ne 1 ]; then
  echo ".env уже существует — запускаю обновление (как ./install.sh --update)."
  MODE="update"
fi

if [ "$MODE" = "update" ]; then
  if [ ! -f .env ]; then
    echo ".env не найден — выполните установку без --update." >&2
    exit 1
  fi
  echo "Пересобираю и перезапускаю CinePick…"
  # shellcheck disable=SC2086
  $COMPOSE $COMPOSE_ARGS --profile companions --profile extras --profile worker up -d --build
  wait_health
  echo "Обновление завершено."
  exit 0
fi

cp .env.example .env
set_env COMPOSE_PROJECT_NAME "${COMPOSE_PROJECT_NAME:-cinepick}"
set_env APP_NAME CinePick
set_env ENV production
set_env HOST 0.0.0.0
set_env PORT 8000
set_env CORS_ORIGINS "http://${LAN_IP}:${WEB_PORT},http://localhost:${WEB_PORT}"
set_env POSTGRES_DB cinepick
set_env POSTGRES_USER cinepick
set_env POSTGRES_PASSWORD "$PG_PASS"
set_env MOCK_MODE auto
set_env WEB_AUTH_USER cinepick
set_env WEB_AUTH_PASSWORD "$WEB_PASS"
set_env WEB_ALLOW_ANONYMOUS false
set_env SETUP_TOKEN "$SETUP_TOKEN"
set_env SECRETS_KEY "$SECRETS_KEY"
set_env WEBHOOK_TOKEN "$WEBHOOK_TOKEN"
set_env PUID "$PUID"
set_env PGID "$PGID"
set_env TZ "$TZ"
set_env WEB_PORT "$WEB_PORT"
set_env PROWLARR_PORT "$PROWLARR_PORT"
set_env RADARR_PORT "$RADARR_PORT"
set_env SONARR_PORT "$SONARR_PORT"
set_env QBITTORRENT_PORT "$QBITTORRENT_PORT"
set_env JELLYFIN_PORT "$JELLYFIN_PORT"
set_env JELLYSEERR_PORT "$JELLYSEERR_PORT"
set_env PROWLARR_URL "http://prowlarr:9696"
set_env RADARR_URL "http://radarr:7878"
set_env SONARR_URL "http://sonarr:8989"
set_env JELLYFIN_URL "http://jellyfin:8096"
set_env JELLYFIN_EXTERNAL_URL "http://${LAN_IP}:${JELLYFIN_PORT}"
set_env JELLYSEERR_URL "http://jellyseerr:5055"
set_env QBITTORRENT_URL "http://qbittorrent:8080"
set_env QBITTORRENT_USERNAME admin
set_env TORZNAB_INDEXERS "[]"
set_env ENABLE_WORKER true

mkdir -p data media/movies media/tv downloads data/jellyfin/config data/jellyfin/cache

echo "Запускаем CinePick и companion-сервисы…"
# shellcheck disable=SC2086
$COMPOSE $COMPOSE_ARGS --profile companions --profile extras --profile worker up -d --build

wait_key() {
  service=$1
  i=0
  while [ "$i" -lt 45 ]; do
    # shellcheck disable=SC2086
    key=$($COMPOSE $COMPOSE_ARGS exec -T "$service" sh -c \
      "sed -n 's:.*<ApiKey>\\(.*\\)</ApiKey>.*:\\1:p' /config/config.xml" 2>/dev/null | tr -d '\r' | head -n1)
    if [ -n "$key" ]; then
      printf '%s' "$key"
      return 0
    fi
    i=$((i + 1))
    sleep 2
  done
  return 1
}

QBIT_PASS=adminadmin
i=0
while [ "$i" -lt 30 ]; do
  # shellcheck disable=SC2086
  found=$($COMPOSE $COMPOSE_ARGS logs qbittorrent 2>&1 | \
    sed -n 's/.*temporary password is provided for this session: //p' | tail -n1 | tr -d '\r')
  if [ -n "$found" ]; then
    QBIT_PASS=$found
    break
  fi
  i=$((i + 1))
  sleep 2
done
set_env QBITTORRENT_PASSWORD "$QBIT_PASS"

for pair in prowlarr:PROWLARR_API_KEY radarr:RADARR_API_KEY sonarr:SONARR_API_KEY; do
  service=${pair%%:*}
  var=${pair##*:}
  key=$(wait_key "$service" || true)
  if [ -n "$key" ]; then
    set_env "$var" "$key"
    echo "  $service: API-ключ получен"
  else
    echo "  $service: ключ ещё не готов — введите его в мастере настройки"
  fi
done

# api/worker прочитали .env при создании контейнера. После записи ключей
# и пароля qBittorrent их нужно пересоздать, иначе мастер увидит старые значения.
$COMPOSE $COMPOSE_ARGS up -d --force-recreate api worker >/dev/null
wait_health || true

echo
echo "Готово."
echo "  CinePick:     http://${LAN_IP}:${WEB_PORT}"
echo "  Логин:        cinepick"
echo "  Пароль:       ${WEB_PASS}"
echo "  SETUP_TOKEN:  ${SETUP_TOKEN}"
echo "  Prowlarr:     http://${LAN_IP}:${PROWLARR_PORT}"
echo "  Radarr:       http://${LAN_IP}:${RADARR_PORT}"
echo "  Sonarr:       http://${LAN_IP}:${SONARR_PORT}"
echo "  qBittorrent:  http://${LAN_IP}:${QBITTORRENT_PORT} (admin / ${QBIT_PASS})"
echo "  Jellyfin:     http://${LAN_IP}:${JELLYFIN_PORT} (создайте администратора)"
echo
echo "Дальше откройте CinePick и пройдите мастер первого запуска."
echo "Секреты лежат только в .env и data/, в git они не попадают."
