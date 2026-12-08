# Установка CinePick

Два пути: быстрый локальный запуск в mock-режиме и полная установка с
Prowlarr/Radarr/Sonarr/qBittorrent/Jellyfin.

## Требования

- Docker Engine или Docker Desktop;
- Docker Compose (`docker compose` или `docker-compose`);
- порты по умолчанию: `8080` (CinePick), `9696` (Prowlarr), `7878` (Radarr),
  `8989` (Sonarr), `8081` (qBittorrent), `8096` (Jellyfin). Jellyseerr в
  стандартную установку не входит; при необходимости запускается отдельным
  профилем `jellyseerr`.

Установщик сам проверяет порты и при занятом порте по умолчанию берёт
следующий свободный — в выводе будет и итоговый адрес, и строка «порт
занят — использую …». Явно заданный порт не подменяется: если он занят,
установка останавливается и просит выбрать другой. Порты задаются
переменными `WEB_PORT`, `PROWLARR_PORT`, `RADARR_PORT`, `SONARR_PORT`,
`QBITTORRENT_PORT`, `JELLYFIN_PORT`, `JELLYSEERR_PORT` перед запуском
установщика.

После запуска установщик проверяет не только API, но и веб-интерфейс по
итоговому порту: если он не отвечает, в выводе будет подсказка посмотреть
`docker compose logs web`.

## Полная установка

Linux/macOS:

```sh
./install.sh
```

Windows (PowerShell):

```powershell
powershell -ExecutionPolicy Bypass -File .\install.ps1
```

Установщик:

- создаёт `.env` и генерирует пароли/ключи;
- поднимает CinePick, Prowlarr, Radarr, Sonarr, qBittorrent и Jellyfin;
- получает API-ключи Prowlarr/Radarr/Sonarr из их config.xml;
- выводит адрес CinePick, логин, пароль и `SETUP_TOKEN`.

Дальше откройте CinePick по адресу из вывода и пройдите мастер первого
запуска: TMDb → Jellyfin → Prowlarr → Radarr → Sonarr → qBittorrent →
пароль сети → готово.

Пароль сети — это HTTP Basic: браузер один раз спросит логин и пароль и
запомнит их для этого адреса. Введите данные из вывода установщика или те,
что задали на шаге «Доступ по сети» (после завершения мастера браузер
спросит их ещё раз). Пока пароль не задан, страница мастера открывается
без входа, а API закрыт.

Jellyfin при первом запуске попросит создать администратора. API-ключ
Jellyfin создаётся в Dashboard → API Keys и вводится в мастере.

qBittorrent при первом запуске генерирует временный пароль — установщик
забирает его из логов и записывает в `.env`. Смените пароль в настройках
qBittorrent и обновите `QBITTORRENT_PASSWORD`.

## Mock-режим

```sh
cp .env.example .env
docker compose up --build
```

На шаге TMDb нажмите «Продолжить в mock-режиме». Ключи не нужны.

## Обновление

```sh
git pull
./install.sh --update        # Windows: .\install.ps1 -Update
```

Если просто запустить `./install.sh` в каталоге, где уже есть `.env`,
установщик тоже перейдёт в режим обновления и не будет перезаписывать
секреты. Скрипт пересобирает `api`/`web`/`worker`, поднимает контейнеры и
ждёт, пока `api` станет `healthy`; миграции применяются при старте.

## Бэкап и восстановление

```sh
./install.sh --backup        # Windows: .\install.ps1 -Backup
```

Дамп `pg_dump -Fc` кладётся в `./backups/cinepick-<дата>.dump`; копии
старше 14 дней удаляются. Восстановление в работающий стек:

```sh
docker compose -f docker-compose.yml -f compose.install.yml \
  exec -T db sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists' \
  < backups/cinepick-20261207-213308.dump
```

## Логи для поддержки

**Настройки → Диагностика → «Скачать логи»** собирает ZIP:

- `cinepick/api.log`, `cinepick/worker.log` — файлы из `data/logs`
  (ротация 5 МБ × 3);
- `prowlarr/`, `radarr/`, `sonarr/` — журналы через API;
- `jellyfin/` — системные логи;
- `qbittorrent/` — журнал WebUI;
- `meta.json` — версия и список настроенных сервисов.

Перед упаковкой вырезаются известные секреты (API-ключи, пароли, токены,
cookie, `Authorization`/`Bearer`, `enc:v1:`), поэтому архив можно
прикладывать к обращениям. Если файлов CinePick ещё нет, архив всё равно
соберётся.

## Вебхуки Radarr/Sonarr

CinePick сам создаёт подключения Radarr и Sonarr к своему эндпоинту
`/api/webhooks/arr`:

- при завершении мастера первого запуска;
- по кнопке **Настройки → Сервисы → Подключить вебхуки**.

Токен берётся из `WEBHOOK_TOKEN` (если его нет, генерируется и сохраняется).
Для установки в одном compose используется внутренний адрес `http://web`;
если Radarr/Sonarr на другом хосте, CinePick сначала пробует адрес, по
которому открыт интерфейс. Вебхуки необязательны: без них статусы
обновляются опросом.

## Автоматический бэкап

В compose входит сервис `backup`: при старте он сразу делает дамп
`pg_dump -Fc` в `./backups`, затем повторяет раз в сутки и удаляет копии
старше 14 дней.

```sh
docker compose -f docker-compose.yml -f compose.install.yml logs -f backup
```

Настройки через `.env`:

- `BACKUP_INTERVAL` — пауза между дампами в секундах (по умолчанию `86400`);
- `BACKUP_KEEP_DAYS` — сколько дней хранить копии (по умолчанию `14`).

Сервис не зависит от планировщика NAS: достаточно, чтобы был запущен
`db`. Ручной дамп по требованию — `./install.sh --backup`.

## Удаление

```sh
./install.sh --uninstall             # остановить, данные сохранить
./install.sh --uninstall --purge     # удалить контейнеры, тома и данные
```

`--purge` спрашивает подтверждение (в неинтерактивном режиме —
`CONFIRM_PURGE=yes`). Для Windows: `-Uninstall` и `-Uninstall -Purge`.

## Секреты

- `.env`, `data/`, `media/`, `downloads/` в git не попадают;
- секреты в runtime-настройках шифруются (`SECRETS_KEY`);
- не публикуйте `.env` и не переносите его между машинами без необходимости.
