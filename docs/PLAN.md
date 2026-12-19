# CinePick — план MVP

Рабочее название проекта — **CinePick** (репозиторий: `kinorio`).

Главный сценарий: **критерии → топ-3 → трейлер-реел → финалист →
включить / запросить**.

## Границы

- Только официальные API: TMDb, Jellyfin, Prowlarr, Radarr, Sonarr,
  Jellyseerr. Никакого скрапинга, обхода DRM и торрент-поиска.
- Трейлеры — YouTube IFrame Player; официальные в приоритете, неофициальные
  русские ролики допускаются и помечаются. Без скачивания и проксирования.
- Нет плеера в веб-клиенте, торрент-клиента, голосования, фильтра по
  длительности, «где легально посмотреть». На Android TV воспроизведение
  идёт через нативный модуль Media3, UI остаётся веб (D-071).
- Секреты только в `.env`; в git — `.env.example` с плейсхолдерами.

## Фазы

1. **Каркас**: конфиг, БД (PostgreSQL; SQLite — тесты), модели, миграции через `create_all`,
   Docker, health, метрики, feature flags.
2. **Данные**: клиенты TMDb/Jellyfin, TTL-кэш, single-flight, поиск,
   генерация кандидатов.
3. **Выбор**: фильтры, скоринг, разнообразие, топ-3, причины.
4. **Preflight**: Prowlarr, quality matching, бюджет, circuit breaker,
   статус «проверка недоступна».
5. **Frontend**: шапка с глобальным поиском, критерии, карточки.
6. **Трейлер-реел**: один iframe, fallback, ошибки, финалист.
7. **Запросы**: Jellyseerr → Radarr/Sonarr, идемпотентность, статусы.
8. **Тесты/доки**: unit + integration, mock-режим, README.
9. **P1/P2**: только интерфейсы, таблицы и флаги (не реализуем).

## Архитектура

- Backend: Python 3.12, FastAPI, SQLAlchemy 2, PostgreSQL 17 в
  docker-compose (SQLite — тесты; `JSON`-поля, строковые UUID).
- Frontend: React + TypeScript + Vite, адаптив под ТВ/пульт.
- Worker: APScheduler, опциональный профиль compose (обновление статусов).
- Кэш и single-flight — PostgreSQL `api_cache` (в тестах SQLite) + in-process lock registry.
- Circuit breaker — на уровне сервиса, per upstream.
- Mock-режим включается автоматически, если не заданы ключи
  (`MOCK_MODE=auto`), и покрывает все сценарии без сети.

## Дерево проекта

```
kinorio/
├── README.md
├── .env.example
├── .gitignore
├── docker-compose.yml
├── docs/
│   ├── PLAN.md
│   ├── OVERVIEW.md
│   └── INDEXERS.md
├── backend/
│   ├── Dockerfile
│   ├── pyproject.toml
│   ├── requirements.txt
│   ├── app/
│   │   ├── __init__.py
│   │   ├── main.py              # app factory, lifespan, static
│   │   ├── config.py            # pydantic-settings, TTL, флаги
│   │   ├── db.py                # engine, session, init_db
│   │   ├── models.py            # все таблицы (P0 + P1/P2 заделы)
│   │   ├── schemas.py           # Pydantic DTO
│   │   ├── metrics.py           # счётчики + Prometheus-текст
│   │   ├── cache.py             # TTL-кэш, negative cache, single-flight
│   │   ├── circuit.py           # circuit breaker, Retry-After
│   │   ├── http.py              # httpx, retry, backoff, метрики
│   │   ├── quality.py           # разбор релиза, профили качества
│   │   ├── scoring.py           # веса, компоненты, причины
│   │   ├── status.py            # статусы/действия карточки
│   │   ├── preflight.py         # бюджет, параллельность, jitter
│   │   ├── feature_flags.py     # P1/P2 флаги (по умолчанию off)
│   │   ├── worker.py            # APScheduler, опциональный профиль
│   │   ├── utils.py             # uuid/utcnow
│   │   ├── services/
│   │   │   ├── __init__.py
│   │   │   ├── base.py          # cached_call, guarded, poster_url
│   │   │   ├── tmdb.py
│   │   │   ├── jellyfin.py
│   │   │   ├── prowlarr.py
│   │   │   ├── radarr.py
│   │   │   ├── sonarr.py
│   │   │   ├── jellyseerr.py
│   │   │   ├── library.py       # кэш библиотеки/истории/поиск
│   │   │   ├── sessions.py      # генерация, топ-3, «ещё три»
│   │   │   └── requests.py      # заявки, идемпотентность, статусы
│   │   ├── mocks/
│   │   │   ├── __init__.py
│   │   │   └── fixtures.py      # фильмы, релизы, библиотека, видео
│   │   └── routers/
│   │       ├── __init__.py
│   │       ├── system.py        # /health, /config, /metrics, mock poster
│   │       ├── search.py        # GET /api/search, /api/trailers
│   │       ├── sessions.py      # /api/sessions...
│   │       ├── requests.py      # /api/requests
│   │       ├── watchlist.py     # P1: CRUD за флагом
│   │       ├── history.py       # /api/history, /api/ratings
│   │       ├── analytics.py     # P2: summary
│   │       ├── library.py       # P2: issues
│   │       └── webhooks.py      # jellyfin/arr
│   └── tests/
│       ├── conftest.py
│       ├── test_cache.py
│       ├── test_circuit.py
│       ├── test_quality.py
│       ├── test_scoring.py
│       ├── test_status.py
│       ├── test_preflight.py
│       ├── test_search_api.py
│       ├── test_sessions_api.py
│       └── test_system_api.py
└── frontend/
    ├── Dockerfile
    ├── package.json
    ├── tsconfig.json
    ├── vite.config.ts
    ├── index.html
    ├── nginx.conf
    ├── public/
    │   └── manifest.webmanifest
    └── src/
        ├── main.tsx
        ├── App.tsx
        ├── api.ts
        ├── types.ts
        ├── requests.ts        # трекинг заявок + применение статуса
        ├── styles.css
        ├── config.tsx
        ├── reelReducer.ts      # чистый автомат плеера (тесты)
        ├── reelReducer.test.ts
        ├── components/
        │   ├── Header.tsx
        │   ├── SearchPanel.tsx
        │   ├── SeedPicker.tsx
        │   ├── MovieCard.tsx
        │   ├── StatusBadge.tsx
        │   ├── TrailerModal.tsx
        │   └── TrailerReel.tsx
        └── pages/
            ├── HomePage.tsx
            ├── Top3Page.tsx
            ├── ReelPage.tsx
            ├── FinalistPage.tsx
            └── HistoryPage.tsx
```

## Модель данных (P0 + заделы)

P0: `users`, `titles`, `sessions`, `session_candidates`, `trailers`,
`requests`, `events`, `api_cache`, `settings`.

Заделы (созданы, но не используются в MVP): `watchlist`, `ratings`,
`notifications`.

## API MVP

`GET /api/search`, `POST /api/sessions`, `GET /api/sessions/{id}`,
`POST /api/sessions/{id}/generate`, `GET /api/sessions/{id}/candidates`,
`POST /api/sessions/{id}/select`, `POST /api/sessions/{id}/more` (флаг),
`POST /api/requests`, `GET /api/requests/{id}`,
`GET /api/history`, `POST /api/ratings` (флаг),
`GET /api/watchlist` / `POST` / `DELETE` (флаг),
`GET /api/analytics/summary` (флаг), `GET /api/library/issues` (флаг),
`POST /api/webhooks/jellyfin|arr`, `GET /api/health`, `GET /api/config`,
`GET /api/metrics`.

## Ключевые инварианты

- Глобальный поиск не зависит от сессии и всегда доступен.
- Prowlarr не вызывается на рендер карточки; только preflight.
- Бюджет — 6 некэшированных поисков на генерацию (настраивается).
- Неизвестность не превращается в «нет релиза».
- Заявка идемпотентна по `(title, active status)`.
- Кэш TTL, single-flight и breaker — общие для всех сервисов.

## Проверка

- `pytest` — scoring, status, quality, cache, circuit, preflight budget,
  search/sessions/requests API на mock-данных.
- `npm test` — автомат трейлер-реела.
- `docker compose up --build` → `GET /api/health` → UI на `:8080`.
