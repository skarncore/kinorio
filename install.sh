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

# Понимать, где оборвалась установка: при set -eu любая ошибка молча
# завершает скрипт, и снаружи это выглядит как пустой вывод после pull.
STEP="подготовка"
on_exit() {
  code=$?
  if [ "$code" -ne 0 ]; then
    echo "Установка прервана на шаге: ${STEP} (код ${code})." >&2
    echo "Исправьте причину и запустите ./install.sh снова." >&2
  fi
}
trap on_exit EXIT

STEP="проверка окружения"
echo "Шаг 1/7: проверяю Docker и Docker Compose…"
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

# Данные доступа печатаем и при успехе, и при ошибке: они уже лежат в .env,
# а без них установленный стек не открыть.
print_access() {
  echo "  CinePick:     http://${LAN_IP}:${WEB_PORT}"
  echo "  Логин:        cinepick"
  echo "  Пароль:       ${WEB_PASS}"
  echo "  SETUP_TOKEN:  ${SETUP_TOKEN}"
  echo "  Prowlarr:     http://${LAN_IP}:${PROWLARR_PORT}"
  echo "  Radarr:       http://${LAN_IP}:${RADARR_PORT}"
  echo "  Sonarr:       http://${LAN_IP}:${SONARR_PORT}"
  echo "  qBittorrent:  http://${LAN_IP}:${QBITTORRENT_PORT} (admin / ${QBIT_PASS})"
  echo "  Jellyfin:     http://${LAN_IP}:${JELLYFIN_PORT} (создайте администратора)"
}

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
    default_if=$(route -n get default 2>/dev/null | awk '/interface:/{print $2; exit}')
    if [ -n "$default_if" ]; then
      ipconfig getifaddr "$default_if" 2>/dev/null && return
    fi
    ipconfig getifaddr en0 2>/dev/null || ipconfig getifaddr en1 2>/dev/null
    return
  fi
  echo "127.0.0.1"
}

# Свободен ли TCP-порт на всех интерфейсах: bind(0.0.0.0) — та же проверка,
# с которой Docker потом пытается опубликовать порт.
port_free() {
  if command -v python3 >/dev/null 2>&1; then
    python3 - "$1" <<'PY'
import socket
import sys

sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
try:
    sock.bind(("0.0.0.0", int(sys.argv[1])))
except OSError:
    sys.exit(1)
finally:
    sock.close()
PY
    return
  fi
  if command -v nc >/dev/null 2>&1; then
    ! nc -z 127.0.0.1 "$1" >/dev/null 2>&1
    return
  fi
  return 0
}

used_port() {
  case " ${USED_PORTS:-} " in
    *" $1 "*) return 0 ;;
    *) return 1 ;;
  esac
}

# Выбирает свободный порт. Явно заданный (WEB_PORT=...) не подменяет:
# если он занят — установка останавливается с понятной подсказкой.
choose_port() {
  name=$1
  env_name=$2
  port=$3
  explicit=$4
  start=$port
  while used_port "$port" || ! port_free "$port"; do
    if [ "$explicit" = "1" ]; then
      echo "Порт $port для $name занят. Освободите его или задайте другой:" >&2
      echo "  $env_name=<свободный порт> ./install.sh" >&2
      exit 1
    fi
    port=$((port + 1))
    if [ "$port" -gt $((start + 100)) ]; then
      echo "Не удалось найти свободный порт для $name (проверяли $start…$port)." >&2
      echo "Задайте его вручную: $env_name=<порт> ./install.sh" >&2
      exit 1
    fi
  done
  if [ "$port" != "$start" ]; then
    echo "Порт $start для $name занят — использую $port." >&2
  fi
  USED_PORTS="${USED_PORTS:-} $port"
  CHOSEN_PORT=$port
}

set_env() {
  key=$1
  value=$2
  tmp=".env.tmp"
  grep -v "^${key}=" .env > "$tmp" || true
  printf '%s=%s\n' "$key" "$value" >> "$tmp"
  mv "$tmp" .env
}

get_env() {
  sed -n "s/^$1=//p" .env | tail -n1 | tr -d '\r'
}

is_placeholder() {
  case "$1" in
    "" | '<CHANGE_ME'*) return 0 ;;
    *) return 1 ;;
  esac
}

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

# На обновлении .env мог остаться с <CHANGE_ME_*>: первая установка не успела
# получить ключи, а повторный запуск раньше выходил до их извлечения. Мастер
# видел пустые сервисы и не мог их подключить. Здесь ключи всегда сверяются с
# config.xml, а bootstrap-токен перевыпускается, если остался заглушкой.
sync_companion_secrets() {
  changed=0
  if is_placeholder "$(get_env SETUP_TOKEN)"; then
    token=$(rand_hex 24)
    set_env SETUP_TOKEN "$token"
    changed=1
    echo "  SETUP_TOKEN перевыпущен: $token"
  fi
  if is_placeholder "$(get_env QBITTORRENT_PASSWORD)"; then
    qbit_pass=""
    i=0
    while [ "$i" -lt 30 ]; do
      # shellcheck disable=SC2086
      found=$($COMPOSE $COMPOSE_ARGS logs qbittorrent 2>&1 | \
        sed -n 's/.*temporary password is provided for this session: //p' | tail -n1 | tr -d '\r')
      if [ -n "$found" ]; then
        qbit_pass=$found
        break
      fi
      i=$((i + 1))
      sleep 2
    done
    if [ -n "$qbit_pass" ]; then
      set_env QBITTORRENT_PASSWORD "$qbit_pass"
      changed=1
      echo "  qbittorrent: пароль получен"
    else
      echo "  qbittorrent: пароль не найден — укажите его в мастере"
    fi
  fi
  for pair in prowlarr:PROWLARR_API_KEY radarr:RADARR_API_KEY sonarr:SONARR_API_KEY; do
    service=${pair%%:*}
    var=${pair##*:}
    key=$(wait_key "$service" || true)
    if [ -n "$key" ]; then
      if [ "$(get_env "$var")" != "$key" ]; then
        set_env "$var" "$key"
        changed=1
      fi
      echo "  $service: API-ключ получен"
    else
      echo "  $service: ключ ещё не готов — введите его в мастере настройки"
    fi
  done
  [ "$changed" -eq 1 ]
}

PUID=${PUID:-$(id -u)}
PGID=${PGID:-$(id -g)}
TZ=${TZ:-Europe/Moscow}
LAN_IP=${LAN_IP:-$(lan_ip)}
LAN_IP=${LAN_IP:-127.0.0.1}
WEB_PORT_SET=0; [ -n "${WEB_PORT:-}" ] && WEB_PORT_SET=1
PROWLARR_PORT_SET=0; [ -n "${PROWLARR_PORT:-}" ] && PROWLARR_PORT_SET=1
RADARR_PORT_SET=0; [ -n "${RADARR_PORT:-}" ] && RADARR_PORT_SET=1
SONARR_PORT_SET=0; [ -n "${SONARR_PORT:-}" ] && SONARR_PORT_SET=1
QBITTORRENT_PORT_SET=0; [ -n "${QBITTORRENT_PORT:-}" ] && QBITTORRENT_PORT_SET=1
JELLYFIN_PORT_SET=0; [ -n "${JELLYFIN_PORT:-}" ] && JELLYFIN_PORT_SET=1
JELLYSEERR_PORT_SET=0; [ -n "${JELLYSEERR_PORT:-}" ] && JELLYSEERR_PORT_SET=1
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
  echo "Проверяю, что api отвечает…"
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

# Проверяем именно тот адрес и порт, который печатаем пользователю: api может
# быть healthy, а web не опубликоваться из-за занятого порта.
wait_web() {
  if ! command -v curl >/dev/null 2>&1; then
    return 0
  fi
  echo "Проверяю веб-интерфейс на порту ${WEB_PORT}…"
  i=0
  while [ "$i" -lt 30 ]; do
    if curl -fsS --max-time 5 "http://127.0.0.1:${WEB_PORT}/api/health" >/dev/null 2>&1; then
      echo "Веб-интерфейс отвечает на порту ${WEB_PORT}."
      return 0
    fi
    i=$((i + 1))
    sleep 2
  done
  echo "Веб-интерфейс не открылся на http://127.0.0.1:${WEB_PORT}." >&2
  echo "Проверьте: $COMPOSE $COMPOSE_ARGS ps web && $COMPOSE $COMPOSE_ARGS logs web" >&2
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
  STEP="резервное копирование"
  backup_db
  exit $?
fi

if [ "$MODE" = "uninstall" ]; then
  STEP="удаление"
  # shellcheck disable=SC2086
  COMPOSE_ALL="$COMPOSE $COMPOSE_ARGS --profile companions --profile extras --profile worker --profile preview --profile jellyseerr"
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
  STEP="обновление"
  if [ ! -f .env ]; then
    echo ".env не найден — выполните установку без --update." >&2
    exit 1
  fi
  echo "Пересобираю и перезапускаю CinePick…"
  # порт веб-интерфейса берём из .env: при установке он мог быть подобран,
  # если 8080 был занят. WEB_PORT_SET помнит, задан ли порт в окружении
  # явно: он важнее .env — так же считает docker compose.
  if [ "$WEB_PORT_SET" -ne 1 ]; then
    WEB_PORT=$(get_env WEB_PORT)
  fi
  WEB_PORT=${WEB_PORT:-8080}
  # shellcheck disable=SC2086
  if ! $COMPOSE $COMPOSE_ARGS --profile companions --profile extras --profile worker --profile preview up -d --build; then
    echo "Не удалось пересобрать или запустить контейнеры." >&2
    echo "Частые причины: Docker не запущен, нет места на диске, не скачался образ." >&2
    echo "Проверьте: $COMPOSE $COMPOSE_ARGS ps && $COMPOSE $COMPOSE_ARGS logs --tail=50" >&2
    exit 1
  fi
  if ! wait_health; then
    echo "Обновление не завершено: api не отвечает. Исправьте причину и запустите ./install.sh снова." >&2
    exit 1
  fi
  # Ключи и пароль qBittorrent могли остаться заглушками с первой установки:
  # мастеру нечего подключать. Сверяем их с config.xml и пересоздаём
  # api/worker, чтобы они прочитали обновлённый .env.
  if sync_companion_secrets; then
    # shellcheck disable=SC2086
    $COMPOSE $COMPOSE_ARGS up -d --force-recreate api worker >/dev/null
    wait_health || true
  fi
  wait_web || true
  echo "Обновление завершено."
  echo "  SETUP_TOKEN:  $(get_env SETUP_TOKEN)"
  exit 0
fi

# Свежая установка: подбираем свободные порты, чтобы не столкнуться с уже
# запущенными сервисами (частый случай — занятый 8080). На обновлении этого
# не делаем: порты уже наши и опубликованы.
STEP="подбор портов"
echo "Шаг 2/7: подбираю свободные порты…"
USED_PORTS=""
choose_port "CinePick" WEB_PORT "$WEB_PORT" "$WEB_PORT_SET"; WEB_PORT=$CHOSEN_PORT
choose_port "Prowlarr" PROWLARR_PORT "$PROWLARR_PORT" "$PROWLARR_PORT_SET"; PROWLARR_PORT=$CHOSEN_PORT
choose_port "Radarr" RADARR_PORT "$RADARR_PORT" "$RADARR_PORT_SET"; RADARR_PORT=$CHOSEN_PORT
choose_port "Sonarr" SONARR_PORT "$SONARR_PORT" "$SONARR_PORT_SET"; SONARR_PORT=$CHOSEN_PORT
choose_port "qBittorrent" QBITTORRENT_PORT "$QBITTORRENT_PORT" "$QBITTORRENT_PORT_SET"; QBITTORRENT_PORT=$CHOSEN_PORT
choose_port "Jellyfin" JELLYFIN_PORT "$JELLYFIN_PORT" "$JELLYFIN_PORT_SET"; JELLYFIN_PORT=$CHOSEN_PORT
choose_port "Jellyseerr" JELLYSEERR_PORT "$JELLYSEERR_PORT" "$JELLYSEERR_PORT_SET"; JELLYSEERR_PORT=$CHOSEN_PORT

STEP="проверка существующего тома PostgreSQL"
# Свежая установка генерирует новый пароль PostgreSQL. Если том с базой уже
# есть (старая установка, удалённый .env, распакованный поверх ZIP), Postgres
# внутри тома помнит старый пароль и api падает в рестарт с
# "password authentication failed". Лучше остановиться и объяснить.
OLD_VOLUMES=$(docker volume ls -q --filter name=cinepick-pg 2>/dev/null | grep -E '(^|_)cinepick-pg$' || true)
if [ -n "$OLD_VOLUMES" ]; then
  echo "Найдено существующее хранилище PostgreSQL:" >&2
  printf '%s\n' "$OLD_VOLUMES" | sed 's/^/  /' >&2
  echo "Если это повторная установка, не удаляйте .env: запустите ./install.sh без --force," >&2
  echo "тогда пароль базы останется прежним." >&2
  echo "Для чистой установки удалите том (данные в нём будут потеряны):" >&2
  echo "  docker volume rm <имя тома>" >&2
  exit 1
fi

STEP="создание .env и каталогов"
echo "Шаг 3/7: создаю .env и каталоги…"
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

STEP="запуск контейнеров"
echo "Шаг 4/7: запускаю CinePick и companion-сервисы (первая сборка может занять несколько минут)…"
# shellcheck disable=SC2086
if ! $COMPOSE $COMPOSE_ARGS --profile companions --profile extras --profile worker --profile preview up -d --build; then
  echo "Не удалось поднять контейнеры." >&2
  echo "Частые причины: Docker не запущен, нет места на диске, не скачался образ, занят порт." >&2
  echo "Проверьте: $COMPOSE $COMPOSE_ARGS ps && $COMPOSE $COMPOSE_ARGS logs --tail=50" >&2
  exit 1
fi

QBIT_PASS=adminadmin
STEP="получение пароля qBittorrent и API-ключей"
echo "Шаг 5/7: получаю пароль qBittorrent и API-ключи сервисов (до ~4 минут)…"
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
STEP="пересоздание api и worker"
echo "Шаг 6/7: перезапускаю api и worker с готовыми ключами…"
# shellcheck disable=SC2086
if ! $COMPOSE $COMPOSE_ARGS up -d --force-recreate api worker >/dev/null; then
  echo "Не удалось пересоздать api и worker." >&2
  echo "Проверьте: $COMPOSE $COMPOSE_ARGS logs --tail=50 api" >&2
  exit 1
fi
STEP="проверка api и веб-интерфейса"
echo "Шаг 7/7: проверяю api и веб-интерфейс…"
if ! wait_health; then
  echo "Установка завершена с ошибкой: api не отвечает." >&2
  echo "Если в логе выше «password authentication failed», удалите старый том PostgreSQL" >&2
  echo "или верните прежний .env и запустите установку снова." >&2
  echo "Проверьте: $COMPOSE $COMPOSE_ARGS logs --tail=50 api" >&2
  echo "Данные доступа сохранены в .env:" >&2
  print_access >&2
  exit 1
fi
wait_web || true

echo
echo "Готово."
print_access
echo
echo "Дальше откройте CinePick и пройдите мастер первого запуска."
echo "Секреты лежат только в .env и data/, в git они не попадают."
