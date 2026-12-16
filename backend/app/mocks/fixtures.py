"""Deterministic fixtures for MOCK_MODE.

No network calls, no real credentials, no third-party media. Poster URLs point
to a locally generated SVG placeholder served by the backend.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

# Программа и «сейчас» считаются по Москве: полночь в UTC и в MSK не
# совпадает, иначе mock-EPG отстаёт на день с 21:00 UTC.
MSK = ZoneInfo("Europe/Moscow")

CURRENT_YEAR = 2026

GENRES: list[dict[str, Any]] = [
    {"id": 28, "name": "Боевик"},
    {"id": 12, "name": "Приключения"},
    {"id": 16, "name": "Мультфильм"},
    {"id": 18, "name": "Драма"},
    {"id": 35, "name": "Комедия"},
    {"id": 53, "name": "Триллер"},
    {"id": 80, "name": "Криминал"},
    {"id": 36, "name": "История"},
    {"id": 878, "name": "Фантастика"},
    {"id": 9648, "name": "Детектив"},
]

MOVIES: list[dict[str, Any]] = [
    {
        "tmdb_id": 693134,
        "media_type": "movie",
        "title": "Дюна: Часть вторая",
        "original_title": "Dune: Part Two",
        "year": 2024,
        "overview": "Пол Атрейдес объединяется с фрименами, чтобы отомстить за семью.",
        "genres": [878, 12, 18],
        "runtime": 166,
        "release_date": "2024-02-27",
        "digital_release_date": "2024-04-16",
        "vote_average": 8.5,
        "vote_count": 5000,
        "popularity": 980.0,
        "collection": {"id": 726871, "name": "Дюна"},
        "videos": [
            {"key": "mock-dune2-trailer-ru", "type": "Trailer", "language": "ru", "official": True},
            {"key": "mock-dune2-teaser-ru", "type": "Teaser", "language": "ru", "official": True},
        ],
        "library": {"item_id": "jf-693134", "height": 1080, "hdr": False, "played": False},
        "releases": [],
    },
    {
        "tmdb_id": 438631,
        "media_type": "movie",
        "title": "Дюна",
        "original_title": "Dune",
        "year": 2021,
        "overview": "Наследник древнего дома прибывает на пустынную планету Арракис.",
        "genres": [878, 12, 18],
        "runtime": 155,
        "release_date": "2021-09-15",
        "digital_release_date": "2021-10-21",
        "vote_average": 8.0,
        "vote_count": 5000,
        "popularity": 640.0,
        "collection": {"id": 726871, "name": "Дюна"},
        "videos": [
            {"key": "mock-dune1-teaser-ru", "type": "Teaser", "language": "ru", "official": True},
        ],
        "library": {"item_id": "jf-438631", "height": 1080, "hdr": False, "played": False},
        "releases": [],
    },
    {
        "tmdb_id": 329865,
        "media_type": "movie",
        "title": "Прибытие",
        "original_title": "Arrival",
        "year": 2016,
        "overview": "Лингвист пытается понять язык инопланетных гостей.",
        "genres": [878, 18, 53],
        "runtime": 116,
        "release_date": "2016-11-10",
        "digital_release_date": "2017-01-24",
        "vote_average": 7.9,
        "vote_count": 5000,
        "popularity": 410.0,
        "collection": None,
        "videos": [
            {"key": "mock-arrival-trailer-ru", "type": "Trailer", "language": "ru", "official": True},
        ],
        "library": {"item_id": "jf-329865", "height": 1080, "hdr": False, "played": True},
        "releases": [],
    },
    {
        "tmdb_id": 157336,
        "media_type": "movie",
        "title": "Интерстеллар",
        "original_title": "Interstellar",
        "year": 2014,
        "overview": "Экспедиция ищет новый дом для человечества за червоточиной.",
        "genres": [878, 18, 12],
        "runtime": 169,
        "release_date": "2014-11-05",
        "digital_release_date": "2015-03-31",
        "vote_average": 8.4,
        "vote_count": 5000,
        "popularity": 700.0,
        "collection": None,
        "videos": [
            {"key": "mock-interstellar-trailer-ru", "type": "Trailer", "language": "ru", "official": True},
        ],
        "library": {"item_id": "jf-157336", "height": 720, "hdr": False, "played": False},
        "releases": [
            {
                "title": "Interstellar.2014.1080p.BluRay.DUB.Rus.mkv",
                "size": 12_884_901_888,
                "seeders": 42,
                "indexer": "Mock Tracker",
                "downloadUrl": "https://example.invalid/interstellar",
            }
        ],
    },
    {
        "tmdb_id": 335984,
        "media_type": "movie",
        "title": "Бегущий по лезвию 2049",
        "original_title": "Blade Runner 2049",
        "year": 2017,
        "overview": "Копи-офицер раскрывает давно скрытую тайну.",
        "genres": [878, 18, 53],
        "runtime": 164,
        "release_date": "2017-10-04",
        "digital_release_date": "2018-01-16",
        "vote_average": 8.0,
        "vote_count": 5000,
        "popularity": 520.0,
        "collection": {"id": 422837, "name": "Бегущий по лезвию"},
        "videos": [
            {"key": "mock-br2049-teaser-en", "type": "Teaser", "language": "en", "official": True},
        ],
        "library": {"item_id": "jf-335984", "height": 2160, "hdr": True, "played": False},
        "releases": [],
    },
    {
        "tmdb_id": 593,
        "media_type": "movie",
        "title": "Солярис",
        "original_title": "Солярис",
        "year": 1972,
        "overview": "Психолог отправляется на станцию у загадочной планеты.",
        "genres": [878, 18],
        "runtime": 167,
        "release_date": "1972-03-20",
        "digital_release_date": "2002-01-01",
        "vote_average": 8.0,
        "vote_count": 5000,
        "popularity": 120.0,
        "collection": None,
        "videos": [],
        "library": {"item_id": "jf-593", "height": 1080, "hdr": False, "played": False},
        "releases": [],
    },
    {
        "tmdb_id": 49047,
        "media_type": "movie",
        "title": "Гравитация",
        "original_title": "Gravity",
        "year": 2013,
        "overview": "Астронавты остаются одни после катастрофы на орбите.",
        "genres": [878, 53, 18],
        "runtime": 91,
        "release_date": "2013-10-03",
        "digital_release_date": "2014-01-14",
        "vote_average": 7.7,
        "vote_count": 5000,
        "popularity": 300.0,
        "collection": None,
        "videos": [
            {"key": "mock-gravity-trailer-ru", "type": "Trailer", "language": "ru", "official": True},
        ],
        "library": {"item_id": "jf-49047", "height": 1080, "hdr": False, "played": True},
        "releases": [],
    },
    {
        "tmdb_id": 545611,
        "media_type": "movie",
        "title": "Всё везде и сразу",
        "original_title": "Everything Everywhere All at Once",
        "year": 2022,
        "overview": "Семейная драма превращается в путешествие по мультивселенной.",
        "genres": [878, 35, 28],
        "runtime": 139,
        "release_date": "2022-03-24",
        "digital_release_date": "2022-05-17",
        "vote_average": 7.8,
        "vote_count": 5000,
        "popularity": 460.0,
        "collection": None,
        "videos": [
            {"key": "mock-eeaao-trailer-ru", "type": "Trailer", "language": "ru", "official": True},
        ],
        "library": None,
        "releases": [
            {
                "title": "Everything.Everywhere.All.at.Once.2022.1080p.WEB-DL.MVO.mkv",
                "size": 8_589_934_592,
                "seeders": 18,
                "indexer": "Mock Tracker",
                "downloadUrl": "https://example.invalid/eeaao",
            }
        ],
    },
    {
        "tmdb_id": 872585,
        "media_type": "movie",
        "title": "Оппенгеймер",
        "original_title": "Oppenheimer",
        "year": 2023,
        "overview": "История создателя атомной бомбы.",
        "genres": [18, 36],
        "runtime": 181,
        "release_date": "2023-07-19",
        "digital_release_date": "2023-11-21",
        "vote_average": 8.2,
        "vote_count": 5000,
        "popularity": 820.0,
        "collection": None,
        "videos": [
            {"key": "mock-oppenheimer-trailer-ru", "type": "Trailer", "language": "ru", "official": True},
            {"key": "mock-oppenheimer-teaser-en", "type": "Teaser", "language": "en", "official": True},
        ],
        "library": None,
        "releases": [
            {
                "title": "Oppenheimer.2023.1080p.WEB-DL.DUB.Rus.mkv",
                "size": 15_032_385_536,
                "seeders": 64,
                "indexer": "Mock Tracker",
                "downloadUrl": "https://example.invalid/oppenheimer-1080",
            },
            {
                "title": "Oppenheimer.2023.2160p.UHD.BluRay.HDR.DUB.Rus.mkv",
                "size": 54_000_000_000,
                "seeders": 12,
                "indexer": "Mock Tracker",
                "downloadUrl": "https://example.invalid/oppenheimer-2160",
            },
        ],
    },
    {
        "tmdb_id": 346698,
        "media_type": "movie",
        "title": "Барби",
        "original_title": "Barbie",
        "year": 2023,
        "overview": "Барби покидает розовый мир и отправляется в реальность.",
        "genres": [35, 12, 14],
        "runtime": 114,
        "release_date": "2023-07-19",
        "digital_release_date": "2023-09-05",
        "vote_average": 7.0,
        "vote_count": 5000,
        "popularity": 760.0,
        "collection": None,
        "videos": [
            {"key": "mock-barbie-trailer-ru", "type": "Trailer", "language": "ru", "official": True},
        ],
        "library": None,
        "releases": [
            {
                "title": "Barbie.2023.1080p.WEB-DL.ENG.mkv",
                "size": 9_126_805_504,
                "seeders": 30,
                "indexer": "Mock Tracker",
                "downloadUrl": "https://example.invalid/barbie",
            }
        ],
    },
    {
        "tmdb_id": 299534,
        "media_type": "movie",
        "title": "Мстители: Финал",
        "original_title": "Avengers: Endgame",
        "year": 2019,
        "overview": "Мстители делают последнюю попытку вернуть всё на место.",
        "genres": [28, 12, 878],
        "runtime": 181,
        "release_date": "2019-04-24",
        "digital_release_date": "2019-07-30",
        "vote_average": 8.3,
        "vote_count": 5000,
        "popularity": 650.0,
        "collection": {"id": 86311, "name": "Мстители"},
        "videos": [
            {"key": "mock-endgame-trailer-ru", "type": "Trailer", "language": "ru", "official": True},
        ],
        "library": None,
        "releases": [],
    },
    {
        "tmdb_id": 324857,
        "media_type": "movie",
        "title": "Человек-паук: Через вселенные",
        "original_title": "Spider-Man: Into the Spider-Verse",
        "year": 2018,
        "overview": "Майлз Моралес обнаруживает других Человеков-пауков.",
        "genres": [16, 28, 12, 878],
        "runtime": 117,
        "release_date": "2018-12-06",
        "digital_release_date": "2019-03-19",
        "vote_average": 8.4,
        "vote_count": 5000,
        "popularity": 580.0,
        "collection": {"id": 528296, "name": "Человек-паук: Через вселенные"},
        "videos": [
            {"key": "mock-spiderverse-trailer-ru", "type": "Trailer", "language": "ru", "official": True},
        ],
        "library": None,
        "releases": [
            {
                "title": "Spider-Man.Into.the.Spider-Verse.2018.1080p.BluRay.RUS.mkv",
                "size": 7_516_192_768,
                "seeders": 25,
                "indexer": "Mock Tracker",
                "downloadUrl": "https://example.invalid/spiderverse",
            }
        ],
    },
    {
        "tmdb_id": 603,
        "media_type": "movie",
        "title": "Матрица",
        "original_title": "The Matrix",
        "year": 1999,
        "overview": "Хакер узнаёт, что реальность — симуляция.",
        "genres": [878, 28],
        "runtime": 136,
        "release_date": "1999-03-30",
        "digital_release_date": "1999-09-21",
        "vote_average": 8.2,
        "vote_count": 5000,
        "popularity": 500.0,
        "collection": {"id": 2344, "name": "Матрица"},
        "videos": [
            {"key": "mock-matrix-trailer-ru", "type": "Trailer", "language": "ru", "official": True},
        ],
        "library": {"item_id": "jf-603", "height": 1080, "hdr": False, "played": False},
        "releases": [],
    },
    {
        "tmdb_id": 27205,
        "media_type": "movie",
        "title": "Начало",
        "original_title": "Inception",
        "year": 2010,
        "overview": "Вор проникает в сны, чтобы украсть идею.",
        "genres": [878, 28, 53],
        "runtime": 148,
        "release_date": "2010-07-15",
        "digital_release_date": "2010-12-07",
        "vote_average": 8.4,
        "vote_count": 5000,
        "popularity": 720.0,
        "collection": None,
        "videos": [
            {"key": "mock-inception-trailer-ru", "type": "Trailer", "language": "ru", "official": True},
        ],
        "library": None,
        "releases": [
            {
                "title": "Inception.2010.1080p.WEB-DL.MVO.mkv",
                "size": 10_737_418_240,
                "seeders": 55,
                "indexer": "Mock Tracker",
                "downloadUrl": "https://example.invalid/inception",
            }
        ],
    },
    {
        "tmdb_id": 414906,
        "media_type": "movie",
        "title": "Бэтмен",
        "original_title": "The Batman",
        "year": 2022,
        "overview": "Бэтмен расследует серию загадочных убийств в Готэме.",
        "genres": [28, 80, 9648],
        "runtime": 176,
        "release_date": "2022-03-01",
        "digital_release_date": "2022-04-19",
        "vote_average": 7.7,
        "vote_count": 5000,
        "popularity": 500.0,
        "collection": None,
        "videos": [
            {"key": "mock-batman-trailer-ru", "type": "Trailer", "language": "ru", "official": True},
        ],
        "library": None,
        "releases": [
            {
                "title": "The.Batman.2022.2160p.UHD.BluRay.HDR.DUB.Rus.mkv",
                "size": 48_000_000_000,
                "seeders": 9,
                "indexer": "Mock Tracker",
                "downloadUrl": "https://example.invalid/batman",
            }
        ],
    },
    {
        "tmdb_id": 131631,
        "media_type": "movie",
        "title": "Дюна: Мессия",
        "original_title": "Dune: Messiah",
        "year": 2027,
        "overview": "Продолжение истории Пола Атрейдеса.",
        "genres": [878, 12, 18],
        "runtime": 160,
        "release_date": "2027-03-18",
        "digital_release_date": "2027-06-01",
        "vote_average": 0.0,
        "vote_count": 5000,
        "popularity": 1200.0,
        "collection": {"id": 726871, "name": "Дюна"},
        "videos": [],
        "library": None,
        "releases": [],
    },
]

SERIES: list[dict[str, Any]] = [
    {
        "tmdb_id": 95396,
        "media_type": "tv",
        "title": "Разделение",
        "original_title": "Severance",
        "year": 2022,
        "overview": "Сотрудники корпорации разделяют рабочую и личную память.",
        "genres": [18, 9648, 878],
        "runtime": 50,
        "release_date": "2022-02-18",
        "digital_release_date": "2022-02-18",
        "vote_average": 8.4,
        "vote_count": 5000,
        "popularity": 300.0,
        "collection": None,
        "seasons": [
            {"season_number": 1, "name": "Сезон 1", "episode_count": 3, "air_date": "2022-02-18"},
            {"season_number": 2, "name": "Сезон 2", "episode_count": 2, "air_date": "2025-01-17"},
        ],
        "videos": [
            {"key": "mock-severance-trailer-ru", "type": "Trailer", "language": "ru", "official": True},
        ],
        "library": None,
        "releases": [
            {
                "title": "Severance.S01.1080p.WEB-DL.DUB.Rus.mkv",
                "size": 8_000_000_000,
                "seeders": 12,
                "indexer": "Mock Tracker",
                "downloadUrl": "https://example.invalid/severance",
            }
        ],
    },
    {
        "tmdb_id": 900201,
        "media_type": "tv",
        "title": "Медведь",
        "original_title": "The Bear",
        "year": 2022,
        "overview": "Шеф-повар возвращается в семейную закусочную.",
        "genres": [18, 35],
        "runtime": 30,
        "release_date": "2022-06-23",
        "digital_release_date": "2022-06-23",
        "vote_average": 8.6,
        "vote_count": 2100,
        "popularity": 260.0,
        "collection": None,
        "videos": [],
        "library": None,
        "releases": [],
    },
    {
        "tmdb_id": 900202,
        "media_type": "tv",
        "title": "Очень странные дела",
        "original_title": "Stranger Things",
        "year": 2016,
        "overview": "Подростки сталкиваются с тайнами городка Хоукинс.",
        "genres": [878, 9648, 18],
        "runtime": 50,
        "release_date": "2016-07-15",
        "digital_release_date": "2016-07-15",
        "vote_average": 8.6,
        "vote_count": 9000,
        "popularity": 380.0,
        "collection": None,
        "videos": [],
        "library": None,
        "releases": [],
    },
    {
        "tmdb_id": 900203,
        "media_type": "tv",
        "title": "Андор",
        "original_title": "Andor",
        "year": 2022,
        "overview": "История шпиона Альянса до событий «Изгоя-один».",
        "genres": [878, 18, 12],
        "runtime": 45,
        "release_date": "2022-09-21",
        "digital_release_date": "2022-09-21",
        "vote_average": 8.4,
        "vote_count": 1800,
        "popularity": 240.0,
        "collection": None,
        "videos": [],
        "library": None,
        "releases": [],
    },
]

# Ожидаемые новинки: только для календаря релизов и страниц тайтлов,
# в подбор и поиск не попадают, чтобы не ломать выдачу.
UPCOMING: list[dict[str, Any]] = [
    {
        "tmdb_id": 900001,
        "media_type": "movie",
        "title": "Мстители: Судный день",
        "original_title": "Avengers: Doomsday",
        "year": 2026,
        "overview": "Команда героев собирается против новой угрозы.",
        "genres": [878, 12, 28],
        "runtime": 150,
        "release_date": "2026-12-17",
        "digital_release_date": None,
        "vote_average": 0.0,
        "vote_count": 40,
        "popularity": 1450.0,
        "collection": None,
        "videos": [],
        "library": None,
        "releases": [],
    },
    {
        "tmdb_id": 900002,
        "media_type": "movie",
        "title": "Аватар: Огонь и пепел",
        "original_title": "Avatar: Fire and Ash",
        "year": 2026,
        "overview": "Новая глава истории Пандоры.",
        "genres": [878, 12, 14],
        "runtime": 190,
        "release_date": "2026-12-19",
        "digital_release_date": None,
        "vote_average": 0.0,
        "vote_count": 25,
        "popularity": 1300.0,
        "collection": None,
        "videos": [],
        "library": None,
        "releases": [],
    },
    {
        "tmdb_id": 900101,
        "media_type": "tv",
        "title": "Разделение",
        "original_title": "Severance",
        "year": 2027,
        "overview": "Третий сезон: сотрудники Lumon идут дальше.",
        "genres": [18, 9648, 878],
        "runtime": 50,
        "release_date": "2027-01-09",
        "digital_release_date": None,
        "vote_average": 0.0,
        "vote_count": 20,
        "popularity": 620.0,
        "collection": None,
        "videos": [],
        "library": None,
        "releases": [],
    },
    {
        "tmdb_id": 900102,
        "media_type": "tv",
        "title": "Дом Дракона",
        "original_title": "House of the Dragon",
        "year": 2027,
        "overview": "Новый сезон борьбы за Железный трон.",
        "genres": [18, 10765, 36],
        "runtime": 60,
        "release_date": "2027-02-14",
        "digital_release_date": None,
        "vote_average": 0.0,
        "vote_count": 18,
        "popularity": 720.0,
        "collection": None,
        "videos": [],
        "library": None,
        "releases": [],
    },
    {
        "tmdb_id": 900103,
        "media_type": "tv",
        "title": "Ведьмак",
        "original_title": "The Witcher",
        "year": 2026,
        "overview": "Пятый сезон саги о Геральте.",
        "genres": [10765, 18, 12],
        "runtime": 55,
        "release_date": "2026-12-24",
        "digital_release_date": None,
        "vote_average": 0.0,
        "vote_count": 15,
        "popularity": 540.0,
        "collection": None,
        "videos": [],
        "library": None,
        "releases": [],
    },
]

ALL_TITLES = MOVIES + SERIES


def _today() -> date:
    return datetime.now(MSK).date()


def is_released(movie: dict[str, Any]) -> bool:
    for key in ("digital_release_date", "release_date"):
        value = movie.get(key)
        if value:
            try:
                return date.fromisoformat(value) <= _today()
            except ValueError:
                pass
    return (movie.get("year") or 0) <= _today().year


def release_status(movie: dict[str, Any]) -> str:
    return "released" if is_released(movie) else "upcoming"


def find(tmdb_id: int) -> dict[str, Any] | None:
    for item in ALL_TITLES + UPCOMING:
        if int(item["tmdb_id"]) == int(tmdb_id):
            return item
    return None


def search(query: str, limit: int = 20) -> list[dict[str, Any]]:
    q = query.strip().lower()
    if len(q) < 2:
        return []
    matches = [
        item
        for item in ALL_TITLES
        if q in item["title"].lower() or q in (item.get("original_title") or "").lower()
    ]
    matches.sort(key=lambda item: (-(item.get("popularity") or 0), item["title"]))
    return matches[:limit]


def discover(genre_ids: list[int], limit: int = 40) -> list[dict[str, Any]]:
    wanted = set(genre_ids)
    matches = [item for item in MOVIES if wanted & set(item["genres"])]
    matches.sort(key=lambda item: (-(item.get("popularity") or 0), -(item.get("vote_average") or 0)))
    return matches[:limit]


def similar(tmdb_id: int, limit: int = 20) -> list[dict[str, Any]]:
    seed = find(tmdb_id)
    if not seed:
        return []
    seed_genres = set(seed["genres"])
    scored: list[tuple[float, dict[str, Any]]] = []
    for item in ALL_TITLES:
        if int(item["tmdb_id"]) == int(tmdb_id):
            continue
        overlap = len(seed_genres & set(item["genres"]))
        if overlap == 0:
            continue
        # deterministic pseudo-similarity, 0.45..0.95
        similarity = min(0.95, 0.45 + 0.15 * overlap + (0.001 * (item["tmdb_id"] % 50)))
        scored.append((similarity, item))
    scored.sort(key=lambda pair: (-pair[0], -(pair[1].get("vote_average") or 0)))
    return [item | {"similarity": similarity} for similarity, item in scored[:limit]]


def trending(limit: int = 5, media_type: str = "movie") -> list[dict[str, Any]]:
    pool = SERIES if media_type == "tv" else MOVIES
    released = [item for item in pool if release_status(item) == "released"]
    released.sort(key=lambda item: (-(item.get("popularity") or 0), item["title"]))
    return released[:limit]


def upcoming(
    media_type: str = "movie", limit: int = 12, days: int = 180, lookback_days: int = 7
) -> list[dict[str, Any]]:
    """Премьеры в окне: `lookback_days` назад и `days` вперёд."""
    start = _today() - timedelta(days=lookback_days)
    horizon = _today() + timedelta(days=days)
    pool = [
        item
        for item in ALL_TITLES + UPCOMING
        if (item.get("media_type") or "movie") == media_type
        and item.get("release_date")
    ]
    pool = [
        item
        for item in pool
        if start <= date.fromisoformat(item["release_date"]) <= horizon
    ]
    pool.sort(key=lambda item: (item["release_date"], -(item.get("popularity") or 0)))
    return pool[:limit]


CAST: dict[int, list[dict[str, Any]]] = {
    693134: [
        {"id": 1190668, "name": "Тимоти Шаламе", "character": "Пол Атрейдес", "profile_path": None},
        {"id": 505710, "name": "Зендея", "character": "Чани", "profile_path": None},
        {"id": 1023139, "name": "Ребекка Фергюсон", "character": "Леди Джессика", "profile_path": None},
        {"id": 1373737, "name": "Остин Батлер", "character": "Фейд-Раута", "profile_path": None},
    ],
    872585: [
        {"id": 2037, "name": "Киллиан Мёрфи", "character": "Роберт Оппенгеймер", "profile_path": None},
        {"id": 5081, "name": "Эмили Блант", "character": "Кэтрин Оппенгеймер", "profile_path": None},
        {"id": 3223, "name": "Роберт Дауни-мл.", "character": "Льюис Штраусс", "profile_path": None},
        {"id": 1892, "name": "Мэтт Дэймон", "character": "Лесли Гроувс", "profile_path": None},
    ],
    157336: [
        {"id": 10297, "name": "Мэттью Макконахи", "character": "Купер", "profile_path": None},
        {"id": 1813, "name": "Энн Хэтэуэй", "character": "Брэнд", "profile_path": None},
        {"id": 3895, "name": "Джессика Честейн", "character": "Мёрф", "profile_path": None},
    ],
}


SEASON_EPISODES: dict[tuple[int, int], list[dict[str, Any]]] = {
    (95396, 1): [
        {"episode_number": 1, "name": "Good News About Hell", "air_date": "2022-02-18"},
        {"episode_number": 2, "name": "Half Loop", "air_date": "2022-02-25"},
        {"episode_number": 3, "name": "In Perpetuity", "air_date": "2022-03-04"},
    ],
    (95396, 2): [
        {"episode_number": 1, "name": "Hello, Ms. Cobel", "air_date": "2025-01-17"},
        {"episode_number": 2, "name": "Goodbye, Mrs. Selvig", "air_date": "2025-01-24"},
    ],
}


def season_episodes(tmdb_id: int, season_number: int) -> list[dict[str, Any]]:
    return list(SEASON_EPISODES.get((int(tmdb_id), int(season_number)), []))


def cast_for(tmdb_id: int) -> list[dict[str, Any]]:
    return list(CAST.get(int(tmdb_id), []))


DIRECTORS: dict[int, list[dict[str, Any]]] = {
    693134: [{"id": 137427, "name": "Дени Вильнёв", "profile_path": None}],
    438631: [{"id": 137427, "name": "Дени Вильнёв", "profile_path": None}],
    872585: [{"id": 525, "name": "Кристофер Нолан", "profile_path": None}],
    157336: [{"id": 525, "name": "Кристофер Нолан", "profile_path": None}],
    603: [
        {"id": 605, "name": "Лана Вачовски", "profile_path": None},
        {"id": 606, "name": "Лилли Вачовски", "profile_path": None},
    ],
}

PRODUCERS: dict[int, list[dict[str, Any]]] = {
    693134: [
        {"id": 10951, "name": "Мэри Пэрент", "profile_path": None},
        {"id": 10952, "name": "Кейл Бойтер", "profile_path": None},
    ],
    438631: [
        {"id": 10951, "name": "Мэри Пэрент", "profile_path": None},
        {"id": 10952, "name": "Кейл Бойтер", "profile_path": None},
    ],
    872585: [
        {"id": 10953, "name": "Эмма Томас", "profile_path": None},
        {"id": 10954, "name": "Чарльз Ровен", "profile_path": None},
    ],
    157336: [
        {"id": 10953, "name": "Эмма Томас", "profile_path": None},
        {"id": 525, "name": "Кристофер Нолан", "profile_path": None},
    ],
}


def crew_for(tmdb_id: int) -> dict[str, list[dict[str, Any]]]:
    key = int(tmdb_id)
    return {
        "directors": list(DIRECTORS.get(key, [])),
        "producers": list(PRODUCERS.get(key, [])),
    }


def find_person(person_id: int) -> dict[str, Any] | None:
    for members in CAST.values():
        for member in members:
            if member["id"] == person_id:
                return member
    for group in (DIRECTORS, PRODUCERS):
        for members in group.values():
            for member in members:
                if member["id"] == person_id:
                    return member
    return None


def person_credits(person_id: int) -> list[dict[str, Any]]:
    items = []
    for movie in MOVIES:
        tmdb_id = int(movie["tmdb_id"])
        roles = []
        if any(member["id"] == person_id for member in CAST.get(tmdb_id, [])):
            roles.append("актёр")
        if any(member["id"] == person_id for member in DIRECTORS.get(tmdb_id, [])):
            roles.append("режиссёр")
        if any(member["id"] == person_id for member in PRODUCERS.get(tmdb_id, [])):
            roles.append("продюсер")
        if roles:
            items.append({"movie": movie, "roles": roles})
    return items


def collection(collection_id: int) -> dict[str, Any]:
    parts = [
        item for item in MOVIES if (item.get("collection") or {}).get("id") == int(collection_id)
    ]
    name = next(
        (
            item["collection"]["name"]
            for item in parts
            if item.get("collection") and item["collection"].get("name")
        ),
        f"Коллекция {collection_id}",
    )
    return {"id": int(collection_id), "name": name, "parts": parts}


def library_items() -> list[dict[str, Any]]:
    items = []
    for item in ALL_TITLES:
        lib = item.get("library")
        if not lib:
            continue
        items.append(
            {
                "Id": lib["item_id"],
                "Name": item["title"],
                "OriginalTitle": item.get("original_title"),
                "ProductionYear": item.get("year"),
                "Type": "Movie" if item["media_type"] == "movie" else "Series",
                "ProviderIds": {"Tmdb": str(item["tmdb_id"])},
                "MediaSources": [
                    {
                        "Height": lib.get("height"),
                        "VideoRange": "HDR" if lib.get("hdr") else "SDR",
                    }
                ],
                "UserData": {"Played": bool(lib.get("played"))},
                "ImageTags": {},
            }
        )
    return items


def watched_tmdb_ids() -> set[int]:
    return {
        int(item["tmdb_id"])
        for item in ALL_TITLES
        if item.get("library", {}) and item.get("library", {}).get("played")
    }


IPTV_CHANNELS: list[dict[str, Any]] = [
    {
        "id": "1tv",
        "name": "Первый канал",
        "group": "Новости",
        "logo": None,
        "url": "https://test-streams.mux.dev/x36xhzz/x36xhzz.m3u8",
    },
    {
        "id": "russia1",
        "name": "Россия 1",
        "group": "Новости",
        "logo": None,
        "url": "https://test-streams.mux.dev/x36xhzz/x36xhzz.m3u8",
    },
    {
        "id": "ntv",
        "name": "НТВ",
        "group": "Кино",
        "logo": None,
        "url": "https://test-streams.mux.dev/x36xhzz/x36xhzz.m3u8",
    },
    {
        "id": "culture",
        "name": "Россия К",
        "group": "Познавательные",
        "logo": None,
        "url": "https://test-streams.mux.dev/x36xhzz/x36xhzz.m3u8",
    },
]


def iptv_playlist() -> str:
    lines = ["#EXTM3U"]
    for channel in IPTV_CHANNELS:
        lines.append(
            '#EXTINF:-1 tvg-id="{id}" group-title="{group}",{name}'.format(
                id=channel["id"],
                group=channel["group"],
                name=channel["name"],
            )
        )
        lines.append(channel["url"])
    return "\n".join(lines)


def iptv_catalog_playlist() -> str:
    return "\n".join(
        [
            "#EXTM3U",
            '#EXTINF:-1 tvg-id="matchtv" group-title="Спорт",Матч ТВ',
            "https://test-streams.mux.dev/x36xhzz/x36xhzz.m3u8",
            '#EXTINF:-1 tvg-id="m24" group-title="Новости",Москва 24',
            "https://test-streams.mux.dev/x36xhzz/x36xhzz.m3u8",
            '#EXTINF:-1 tvg-id="geo" group-title="Movies",Geo Test (576p) [Geo-blocked]',
            "https://test-streams.mux.dev/x36xhzz/x36xhzz.m3u8",
        ]
    )


def iptv_epg_xmltv() -> str:
    """Программа на сегодня с шагом в час — «сейчас» всегда существует."""
    today = _today()
    slots = [
        ("00:00", "Ночной эфир"),
        ("03:00", "Ночной сериал"),
        ("06:00", "Утро"),
        ("09:00", "Новости"),
        ("10:00", "Художественный фильм"),
        ("12:00", "Дневной сериал"),
        ("14:00", "Документальный фильм"),
        ("16:00", "Ток-шоу"),
        ("18:00", "Вечерние новости"),
        ("19:00", "Премьера"),
        ("21:00", "Кинопоказ"),
        ("23:00", "Ночной эфир"),
    ]
    parts = ['<?xml version="1.0" encoding="UTF-8"?>', '<tv>']
    for channel in IPTV_CHANNELS:
        parts.append(
            f'<channel id="{channel["id"]}"><display-name>{channel["name"]}</display-name></channel>'
        )
    for channel in IPTV_CHANNELS:
        for index, (start, title) in enumerate(slots):
            end = slots[index + 1][0] if index + 1 < len(slots) else "23:59"
            start_ts = today.strftime("%Y%m%d") + start.replace(":", "") + "00 +0300"
            end_ts = today.strftime("%Y%m%d") + end.replace(":", "") + "00 +0300"
            parts.append(
                f'<programme start="{start_ts}" stop="{end_ts}" channel="{channel["id"]}">'
                f"<title>{title}</title>"
                f"<desc>{channel['name']}: {title}</desc>"
                f"<category>{channel['group']}</category>"
                "</programme>"
            )
    parts.append("</tv>")
    return "\n".join(parts)
