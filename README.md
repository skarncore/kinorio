# CinePick

[![CI](https://github.com/skarncore/kinorio/actions/workflows/ci.yml/badge.svg)](https://github.com/skarncore/kinorio/actions/workflows/ci.yml)

**Три трейлера — один выбор.** Self-hosted помощник для домашнего
медиасервера: критерии → топ-3 → трейлер-реел → финалист → включить в
Jellyfin или запросить загрузку.

Репозиторий: `kinorio`. Рабочее название сервиса — CinePick.

## Версии

SemVer `MAJOR.MINOR.PATCH`, независимо для двух приложений:

| Приложение | Источник | Сейчас |
| --- | --- | --- |
| Server/Web | `VERSION` | `1.15.1` |
| Android TV | `android/cinepick-tv/version` | `1.0.104` |

Server/Web: `VERSION` читают backend (`/api/health`, OpenAPI) и
`frontend/package.json`. В Docker файл копируется в образ
(`COPY VERSION`), контекст сборки api/worker — корень репозитория;
переопределить версию можно переменной `CINEPICK_VERSION`. Android:
`version` читает `build.sh`, `PATCH` поднимается на каждой сборке,
`versionCode` — число коммитов.

Сборка APK: `android/cinepick-tv/build.sh`. Модуль собирается Gradle
(AGP + Media3), сам Gradle в репозитории не хранится — скрипт качает
дистрибутив в `.tooling/` и проверяет SHA-256. Нужны JDK 17, SDK
android-35 и сеть для зависимостей. Подробнее — D-071.

## Что это

CinePick не заменяет Jellyfin, Radarr, Sonarr, Prowlarr или Jellyseerr.
Он помогает выбрать фильм на вечер и доводит выбор до действия:

- ищет по медиатеке Jellyfin и по каталогу TMDb;
- собирает три фильма под настроение (жанр или «похоже на…»);
- поддерживает типы контента: фильмы, сериалы, мультфильмы, аниме —
  по отдельности или комбинацией;
- проверяет, есть ли фильм в библиотеке и есть ли релиз под профиль качества;
- показывает три трейлера в YouTube IFrame Player (приоритет — русские);
- на странице фильма показывает актёров, другие части коллекции и похожие фильмы;
- отдаёт deep-link в Jellyfin или создаёт заявку через Jellyseerr →
  Radarr/Sonarr.

## Границы

- Только официальные API: TMDb, Jellyfin, Prowlarr, Radarr, Sonarr,
  Jellyseerr. Никакого скрапинга, обхода DRM, прямого торрент-поиска.
- Релизы ищутся только через Prowlarr (и только для контента, на который
  у пользователя есть права).
- Нет собственного плеера, торрент-клиента, голосования, фильтра по
  длительности и раздела «где легально посмотреть».
- Трейлеры — YouTube IFrame Player. Приоритет: русский трейлер → любой
  трейлер → тизер; неофициальные русские ролики допускаются и помечаются
  в UI. Ролики не скачиваются, не проксируются, реклама не убирается.
- Секреты — только в `.env`. В репозитории лежит `.env.example` с
  плейсхолдерами.

## Быстрый старт (mock-режим, без ключей)

```sh
cp .env.example .env      # можно оставить пустым: MOCK_MODE=auto → mock
docker compose up --build
```

UI: <http://localhost:8080>, health: <http://localhost:8080/api/health>.

Mock-режим включается автоматически, если не задан TMDb-ключ. В нём
доступны все сценарии: 14 фильмов, библиотека с разным качеством,
история просмотров, релизы Prowlarr, трейлеры (симулируются на клиенте),
заявки с прогрессом за ~90 секунд.

### Локальная разработка

```sh
python3 -m venv .venv && .venv/bin/pip install -r backend/requirements.txt
cd backend && ../.venv/bin/python -m uvicorn app.main:app --reload --port 8000

cd frontend && npm install && npm run dev   # http://localhost:5173, proxy /api
```

Тесты:

```sh
cd backend && ../.venv/bin/python -m pytest
cd frontend && npm test && npm run build
```

## Реальный режим

1. `cp .env.example .env`, заполните ключи TMDb, Jellyfin, Prowlarr,
   Jellyseerr/Radarr/Sonarr.
2. `MOCK_MODE=false` (или оставьте `auto` — при наличии ключа TMDb mock
   выключится сам).
3. Перезапустите `docker compose up --build`.

Jellyfin API key: панель → API Keys. Jellyseerr: Settings → API Key.
Prowlarr/Radarr/Sonarr: Settings → General → API Key.

### Шаг 1: только TMDb + Jellyfin

Можно включить реальные данные постепенно, без Prowlarr/Arr:

```sh
cp .env.example .env
# заполнить в .env:
#   TMDB_API_KEY=<ваш v3-ключ>        (или TMDB_ACCESS_TOKEN=<v4-токен>)
#   JELLYFIN_URL=http://<сервер>:8096
#   JELLYFIN_API_KEY=<ключ из панели Jellyfin>
#   JELLYFIN_USER_ID=<id>              (необязательно: возьмётся администратор)
#   JELLYFIN_EXTERNAL_URL=<url>        (необязательно, для deep-link снаружи)
#   MOCK_MODE=auto

.venv/bin/python scripts/check_upstreams.py
```

Скрипт проверяет только настроенные сервисы, не печатает секреты и
возвращает ненулевой код при ошибке. Значения-плейсхолдеры
`<CHANGE_ME_...>` считаются незаданными, поэтому недописанный `.env` не
ломает mock-режим.

В таком частичном режиме:

- поиск «Везде» работает через TMDb, «В медиатеке» — через Jellyfin;
- preflight Prowlarr недоступен → карточки получают `quality_unknown` с
  предупреждением «Проверка недоступна», а не ложное «Нет релиза»;
- создание заявки вернёт понятную ошибку 502, пока не настроен
  Jellyseerr/Radarr/Sonarr.

### Шаг 2: Prowlarr и заявки

Добавьте `PROWLARR_*`, затем `JELLYSEERR_*` (или `RADARR_*` / `SONARR_*`)
и повторите `check_upstreams.py`. После этого проверяйте реальный
preflight и создание заявок.

### Качество, перевод и источники

Чтобы Radarr/Sonarr выбирали русские релизы, в них создаётся Custom
Format «Русская озвучка» (регулярка по `DUB|DVO|MVO|RUS|Дубляж|…`) с
оценкой +100 в профиле `HD-1080p`. Приоритет индексаторов и их доступность
задаются в Prowlarr; CinePick не привязан к конкретным трекерам.

Чтобы фильм появлялся в Jellyfin сразу после импорта, в Radarr и Sonarr
добавлено уведомление **Emby / Jellyfin** (`updateLibrary`, host
`host.docker.internal`, порт `8096`).

Завершённые загрузки CinePick помнит `DOWNLOAD_HISTORY_TTL` секунд
(по умолчанию 7 дней) и показывает их в разделе «Загрузки» без кнопок.

### Если TMDb API недоступен

Сначала проверьте DNS — это частая причина «мгновенного» `Connection
refused`:

```sh
dscacheutil -q host -a name api.tmdb.org
```

Если имя отвечает `127.0.0.1` или другим loopback-адресом — на роутере
DNS-петля. Исправлять нужно DNS на роутере; CinePick не обходит это
хардкодом IP, DoH или правкой системных настроек.

Если DNS нормальный, но `api.themoviedb.org` даёт TLS reset, а
`api.tmdb.org` работает — это сетевая блокировка конкретного хоста, ключ
тут ни при чём. TMDb доступен по альтернативному хосту:

```dotenv
TMDB_BASE_URL=https://api.tmdb.org/3
```

Постеры при этом грузятся с `image.tmdb.org` и обычно доступны. Проверка:
`.venv/bin/python scripts/check_upstreams.py` → `[ok] TMDb`.

### Jellyfin 12.x

Клиент использует `Authorization: MediaBrowser Token="..."`: в Jellyfin
12.x старый заголовок `X-Emby-Token` возвращает 401.

## Деплой (Docker Compose)

```sh
cp .env.example .env      # заполните <CHANGE_ME_...>
docker compose -f docker-compose.yml build api web
docker compose -f docker-compose.yml up -d api web
docker compose -f docker-compose.yml --profile worker up -d worker
docker compose -f docker-compose.yml restart web
```

`restart web` нужен, потому что nginx резолвит `api` при старте: после
пересоздания API без этого `/api/*` отвечает 502.

Проверка:

```sh
curl -s http://localhost:8080/api/health
```

Torznab-прокси для Radarr/Sonarr настраивается через `TORZNAB_INDEXERS`
(см. `docs/INDEXERS.md`); без него прокси выключены.

### Android TV

`android/cinepick-tv/build.sh` собирает APK. Для подписи нужен
`android/cinepick-tv/debug.keystore`; создайте его стандартным `keytool`
или используйте свой keystore в `build.gradle.kts`. Готовый APK сервер
отдаёт через `/api/app/android`.

## Как устроено

```
┌──────────────┐   критерии    ┌────────────────────────────┐
│ React + Vite │ ────────────▶ │ FastAPI + SQLite + кэш     │
│ TV / mobile  │ ◀──────────── │ scoring · preflight · flags│
└──────────────┘    карточки   └───────┬──────────┬─────────┘
                                       │          │
                          TMDb / Jellyfin    Prowlarr (бюджет 6)
                                       │          │
                                  Jellyseerr / Radarr / Sonarr
```

- **Backend**: Python 3.12 (локально достаточно 3.11), FastAPI,
  SQLAlchemy 2, PostgreSQL 17 (в docker-compose; SQLite — для локальных тестов).
- **Frontend**: React 18 + TypeScript + Vite, тёмная тема, адаптив под
  ТВ/пульт.
- **Пульт**: стрелки перемещают фокус между кнопками/карточками, Enter
  активирует, фокус крупный и подсвечен.
- **Трейлеры**: в рееле и модалке есть выбор языка RU/EN и пометка
  неофициальных роликов; если русского нет — это явно написано.
- **Worker**: APScheduler, опциональный профиль compose.
- **Кэш**: таблица `api_cache` в SQLite, TTL по сервисам, single-flight
  на ключ, negative cache.
- **TMDb**: страница фильма делает один bundle-запрос
  (`append_to_response=credits,recommendations,similar,videos,release_dates`)
  вместо серии отдельных; коллекция — второй запрос. Всё кэшируется на
  7 дней. Если TMDb недоступен, страница показывает сохранённые данные с
  предупреждением, а не «фильм не найден».
- **Главная**: «Сейчас смотрят» — горизонтальная лента популярного в RU,
  по 5 карточек, догрузка при подходе к предпоследней, максимум 20.
- **Типы контента**: `movies` (игровые фильмы), `series` (игровые
  сериалы), `cartoons` (анимационные фильмы, полный и короткий метр),
  `anime` (японская анимация). Комбинации объединяются; жанр
  «Мультфильм» в форме скрыт — его заменяет тип контента.
- **Circuit breaker**: per upstream, с `Retry-After` и одной пробной
  попыткой после паузы.
- **Preflight**: не больше 6 некэшированных поисков на генерацию,
  параллельность 2, jitter, ранний выход при трёх подходящих кандидатах.
  Prowlarr не вызывается на рендер карточки или поиск.

### Поток данных

1. Клиент создаёт сессию (`POST /api/sessions`) и запускает генерацию.
2. Backend берёт кандидатов из TMDb (`discover` или `recommendations` +
   `similar`), фильтрует просмотренное/невышедшее/дубликаты.
3. Скоринг: similarity 35 %, genre 25 %, novelty 20 %, rating 10 %,
   diversity 10 % (веса в `SCORE_WEIGHTS`).
4. Preflight: Jellyfin → активные заявки → Prowlarr (бюджет, кэш,
   breaker) → статус/действие карточки.
5. Топ-3: безопасный / новинка / дикий карт, не больше одного фильма
   из франшизы.
6. Трейлер-реел: один iframe, `loadVideoById`, fallback на тизер и
   заглушку, ошибки 100/101/150 → следующий кандидат.
7. Финалист: deep-link в Jellyfin или заявка. Заявка идемпотентна по
   `(title, active status)`.

## API

| Метод | Путь | Назначение |
|---|---|---|
| GET | `/api/health` | здоровье, mock-режим, состояние upstreams |
| GET | `/api/config` | жанры, профили, флаги, веса |
| GET | `/api/search?q=&scope=all\|library&page=` | глобальный поиск с пагинацией TMDb |
| GET | `/api/trending?limit=5&offset=0&media_type=movie` | топ популярных фильмов или сериалов (TMDb, регион RU) |
| POST | `/api/library/refresh` | пересканировать библиотеку Jellyfin и сбросить кэш |
| GET | `/api/iptv/channels` | каналы IPTV: логотип, группа, «сейчас» и «далее» |
| GET | `/api/iptv/guide?date=YYYY-MM-DD` | программа передач на дату (Москва) |
| GET/PATCH | `/api/iptv/settings` | ссылки на M3U-плейлист и XMLTV |
| GET | `/api/calendar?media_type=all&days=180&limit=24` | календарь релизов за 7 дней до и `days` вперёд; ответ кешируется на `CALENDAR_TTL` |
| GET | `/api/catalog/{movies\|series\|cartoons\|anime}?offset=&limit=42` | популярное по категории из TMDb: только вышедшее и не в медиатеке, кэш 24 ч |
| — | проверка озвучки | раз в сутки по расписанию: обход календаря на 30 дней вперёд (пауза 30–45 с), результат на `CALENDAR_CHECK_TTL` |
| GET | `/api/titles/{tmdb_id}` | карточка фильма для страницы из поиска |
| GET | `/api/library/items?page=&limit=&q=&sort=` | фильмы и сериалы из медиатеки Jellyfin |
| GET | `/api/library/recent?limit=7` | последние добавленные в медиатеку |
| GET | `/api/library/poster/{item_id}` | постер Jellyfin через прокси (без ключа в браузере) |
| GET | `/api/people/{person_id}?page=&limit=` | фильмография актёра/режиссёра |
| GET | `/api/trailers/{tmdb_id}` | ленивая загрузка трейлеров |
| POST | `/api/sessions` | создать сессию |
| POST | `/api/sessions/{id}/generate` | собрать топ-3 |
| GET | `/api/sessions/{id}/candidates` | карточки |
| POST | `/api/sessions/{id}/select` | выбрать финалиста |
| POST | `/api/sessions/{id}/more` | «ещё три» (флаг) |
| POST | `/api/requests` | заявка; `quality`: `1080p` или `4k` |
| GET | `/api/requests/plan?media_type=` | качество, источники и сервис для кнопки «Запросить» |
| GET | `/api/downloads` | активные загрузки и завершённые за 7 дней |
| POST | `/api/downloads/{id}/stop`, `/start` | пауза и продолжение в qBittorrent |
| GET | `/api/requests/{id}` | статус + прогресс |
| GET | `/api/history` | история сессий с выбранным финалистом |
| POST | `/api/watchlist`, GET, DELETE | P1, за флагом |
| POST | `/api/ratings` | P1, за флагом |
| GET | `/api/analytics/summary` | P2, за флагом |
| GET | `/api/library/issues` | P2, за флагом |
| POST | `/api/webhooks/jellyfin`, `/api/webhooks/arr` | события |
| GET | `/api/metrics` | Prometheus-текст |
| GET | `/api/settings` | сервисы, маскированные ключи, пути медиатеки |
| PATCH | `/api/settings/services/{id}` | изменить адрес/ключ сервиса |
| GET | `/api/settings/indexers` | индексаторы Prowlarr, которым нужны логин и пароль |
| PATCH | `/api/settings/indexers/{id}` | логин, пароль (только запись) и вкл/выкл индексатора |
| GET | `/api/system/cache` | записи кэша по сервисам, просроченные, размер |
| POST | `/api/system/cache/purge` | удалить просроченные записи |
| POST | `/api/system/cache/invalidate?service=tmdb\|jellyfin\|prowlarr\|status\|all` | сбросить кэш сервиса |
| GET | `/api/system/breakers` | состояние circuit breaker по сервисам |
| POST | `/api/system/breakers/reset?service=` | закрыть breaker (все или один) |

Изменения из `/api/settings` сохраняются в SQLite и перекрывают значения
из `.env`; ключи в ответе всегда маскируются (`••••abcd`).

Карточка содержит `status`, `action`, `reason`, `rating`, `in_library`,
`library_quality`, `quality_matches_profile`, `release_status`,
`request_state`, `jellyfin_url` и `trailer_candidates`.

## Статусы и действия

| Условие | Статус | Действие |
|---|---|---|
| в библиотеке, качество ок | `in_library` | `play` |
| в библиотеке, ниже профиля | `library_low_quality` | `request_upgrade` |
| заявка/загрузка | `requested` / `downloading` | `watch_status` |
| релиз найден под профиль | `requestable` | `request` |
| скоро, фильтр выключен | `upcoming` | `remind` |
| качество не определить / Prowlarr недоступен | `quality_unknown` | `request` + предупреждение |
| релиза нет | `no_release` | `none` |

«Проверка недоступна» никогда не превращается в «нет релиза».

## Флаги P1/P2

Все выключены по умолчанию: `FEATURE_WATCHLIST`, `FEATURE_MORE_THREE`,
`FEATURE_NOTIFICATIONS`, `FEATURE_PROFILES`, `FEATURE_RATINGS`,
`FEATURE_CINEMA_EVENING`, `FEATURE_ANALYTICS`, `FEATURE_LIBRARY_HYGIENE`,
`FEATURE_GUESTS`, `FEATURE_HOME_ASSISTANT`, `FEATURE_DOWNLOAD_CONTROL`,
`FEATURE_PWA`.

Таблицы `watchlist`, `ratings`, `notifications` и эндпоинты-заглушки уже
созданы — P1/P2 добавляются без миграции схемы. Флаги отдаются в
`/api/config`, UI скрывает выключенные функции.

## Метрики

`api_calls_total{service,status}`, `cache_hits_total{service}`,
`preflight_duration_seconds`, `preflight_unknown_total`,
`rate_limit_hits_total`, `circuit_opens_total`,
`search_duration_seconds`. Формат — Prometheus text (`/api/metrics`).

## Ограничения MVP

- **Доступ по сети закрыт по умолчанию.** Без `WEB_AUTH_PASSWORD` API
  отвечает `401` всем, кроме loopback (`127.0.0.1`/`::1`). Чтобы открыть
  доступ в LAN, задайте пароль в «Настройки → Доступ по сети» или явно
  включите `WEB_ALLOW_ANONYMOUS=true` (не рекомендуется).
- **Вебхуки требуют секрет.** `POST /api/webhooks/arr` и
  `/api/webhooks/jellyfin` принимают `?token=…` (или заголовок
  `X-CinePick-Token`) при `WEBHOOK_TOKEN`; без настроенного секрета
  работают только с loopback. В Radarr/Sonarr/Jellyfin URL вебхука
  должен содержать этот параметр.
- **IPTV-прокси не ходит во внутренние сети.** Частные, link-local и
  metadata-адреса запрещены, редиректы проверяются на каждом шаге.
  Для локального плейлиста провайдера хост нужно явно добавить в
  `IPTV_ALLOW_HOSTS`.
- Jellyfin отдаёт разрешение/HDR, но не язык аудио. Для библиотеки
  качество сравнивается по разрешению; язык проверяется только у релизов
  Prowlarr.
- Поиск «Везде» не запускает Prowlarr для каждого результата: действие
  `request` появляется для вышедших фильмов, а полноценный preflight
  выполняется при генерации тройки.
- «Ещё три» и watchlist — P1, доступны только при включённом флаге.
- Сериалы в mock-каталоге есть, но реальный путь Sonarr требует TVDB ID,
  которого TMDb не отдаёт в текущем поиске; основной сценарий MVP —
  фильмы.
- Бюджет preflight считается на одну генерацию; «Ещё три» получает новый
  бюджет, но переиспользует кэш.
- PWA-манифест есть, service worker не включён (P1).
- Prowlarr подключается к вашим индексаторам. CinePick не содержит имён
  трекеров: Torznab-прокси настраивается через `TORZNAB_INDEXERS`
  (см. `docs/INDEXERS.md`), приоритет и доступность — в Prowlarr.

## Документация

- `docs/OVERVIEW.md` — обзор проекта: разделы, подбор, интеграции, границы.
- `docs/PLAN.md` — план, дерево, инварианты.
- `docs/INDEXERS.md` — настройка Torznab-прокси и индексаторов.

## Сторонние сервисы

CinePick работает с Jellyfin, Radarr, Sonarr, Prowlarr, Jellyseerr,
qBittorrent, TMDb и YouTube через их официальные API, не включает их код
и не является официальным клиентом этих проектов. Лицензии, условия и
товарные знаки — в [THIRD_PARTY.md](THIRD_PARTY.md).

This product uses the TMDB API but is not endorsed or certified by TMDB.

## Лицензия

MIT — см. [LICENSE](LICENSE).
