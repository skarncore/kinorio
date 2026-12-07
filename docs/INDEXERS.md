# Torznab-прокси: конфигурация индексаторов

CinePick отдаёт для Radarr и Sonarr Torznab-прокси. Slug, id Prowlarr,
media, профиль нормализации и заголовок RSS задаются в env — в коде нет
имён конкретных трекеров.

## `TORZNAB_INDEXERS`

JSON-список. По умолчанию `[]`: прокси выключены, `/torznab/<slug>/api`
отвечает 404. Без явной настройки скрытых индексаторов нет.

```env
TORZNAB_INDEXERS='[
  {
    "slug": "tv",
    "indexer_id": 1,
    "media": "tv",
    "profile": "tv_ru",
    "channel_title": "CinePick · TV"
  },
  {
    "slug": "movies",
    "indexer_id": 1,
    "media": "movie",
    "profile": "movie_title",
    "channel_title": "CinePick · Movies",
    "priority": 10
  }
]'
TORZNAB_WATCH_SLUG=tv
```

| Поле | Обязательное | Смысл |
|---|---|---|
| `slug` | да | Сегмент URL: `/torznab/<slug>/api`; `[a-z0-9-]`, 1–32 символа |
| `indexer_id` | да | Числовой id индексатора в Prowlarr |
| `media` | да | `tv` или `movie` |
| `profile` | да | Как нормализовать названия (см. ниже) |
| `caps` | нет | `tv`, `movie`, `movie_q_only`; по умолчанию из `profile` |
| `channel_title` | нет | Заголовок RSS, по умолчанию `CinePick` |
| `priority` | нет | Приоритет в паках: меньше — выше, по умолчанию 100 |
| `prowlarr_name` | нет | Имя индексатора в Prowlarr для сопоставления паков |
| `watch` | нет | Следить за доступностью и расписанием |

## Профили нормализации

| `profile` | Для чего |
|---|---|
| `tv_ru` | Сериалы, где сезон/серии написаны по-русски («Сезон: 2 / Серии: 1-8 из 8») |
| `tv_bilingual` | Сериалы с двуязычным названием: «Русское / English [S01]…» |
| `movie_title` | Фильмы по названию: варианты названия, коллекции, аниме-категория |
| `movie_q_only` | Фильмы только по `q`, без `imdbid`/`tmdbid` |

`tv_ru` — это формат названий, а не язык контента: под него подходят и
сериалы, и мультсериалы, и аниме-сериалы. Фильмы используют `movie_*`.

## Мониторинг и расписание

`TORZNAB_WATCH_SLUG` выбирает slug для мониторинга доступности. Если пусто,
берётся первый индексатор с `watch: true`. Расписание включения хранится в
runtime-настройках (`indexer_schedule_enabled`, `indexer_hours_start`,
`indexer_hours_end`) и управляется из интерфейса.

## Паки

Для поиска паков используется индексатор с профилем `movie_title` и
наименьшим `priority`. Строки Prowlarr сопоставляются по `indexerId`, а если
его нет — по `prowlarr_name`.

## Миграция со старых переменных

Раньше id индексаторов были зашиты в коде. Теперь их нужно явно описать в
`TORZNAB_INDEXERS`. Slug'и можно оставить прежними — тогда URL в
Radarr/Sonarr менять не нужно.
