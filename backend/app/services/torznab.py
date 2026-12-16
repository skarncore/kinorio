"""Torznab-прокси для трекеров с «неудобными» названиями.

Sonarr разбирает название раздачи, а не параметры запроса. Один индексатор пишет
сезон и серии по-русски («Сезон: 2 / Серии: 1-8 из 8»), а другой ставит
маркер после двуязычного заголовка — Sonarr такие названия не понимает.

Прокси забирает результаты из Prowlarr, чинит кодировку и переписывает
название в понятный Sonarr вид:

    «… / The Lord of the Rings: The Rings of Power / S02E01-E08 …»

Ссылки на скачивание остаются прежними (Prowlarr), поэтому загрузка идёт
через обычный индексер.
"""

from __future__ import annotations

import re
from datetime import datetime
from email.utils import format_datetime, parsedate_to_datetime
from typing import Any
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape

from ..cache import make_key
from ..config import get_settings
from ..http import get_http
from .base import cached_call
from .prowlarr import _fix_encoding

TV_CATEGORY = 5000
MOVIE_CATEGORY = 2000

# «Сезон: 2», «Сезон 1», «2 сезон», «Season 2»
SEASON_MARK = re.compile(
    r"(?i)(?:Сезон|Season)\s*:?\s*(\d{1,2})|(\d{1,2})\s*(?:сезон|season)"
)
# «Серии: 1-8 из 8», «Серия 8 из 8», «1-8 серии из 8»
EPISODE_RANGE = re.compile(
    r"(?i)(?:Серии|Серия|Эпизоды?|Episodes?)?\s*:?\s*(\d{1,3})"
    r"\s*(?:[-–]\s*(\d{1,3}))?\s*"
    r"(?:Серии|Серия|Эпизоды?|Episodes?)?\s*(?:из|of)\s*(\d{1,3})"
)
# «Сезоны 1-5», «1-5 сезон», «[S01-05]» — мультисезонный сборник
MULTI_SEASON = re.compile(
    r"(?i)(?:Сезоны|Seasons)\s*:?\s*(\d{1,2})\s*[-–]\s*(\d{1,2})"
    r"|(\d{1,2})\s*[-–]\s*(\d{1,2})\s*(?:сезон|season)"
    r"|\[?S(\d{1,2})\s*[-–]\s*S?(\d{1,2})\]?"
)
# «[S02]» или «S02» без номера серии
PACK_MARKER = re.compile(r"(?i)\bS(\d{1,2})\b(?!\s*[-–]?\s*E\d)")
CYRILLIC = re.compile(r"[А-Яа-яЁё]")
SEASON_ONLY = re.compile(r"S\d{1,2}")
LATIN_WORD = re.compile(r"[A-Za-z]{3}")
SPLIT = re.compile(r"\s+/\s+")
TRAILING_YEAR = re.compile(r"\s*[\(\[]?\b(?:19|20)\d{2}\b[\)\]]?\s*$")
MOVIE_MARK = re.compile(r"(?i)\[movie\]|\bфильм\b")
EPISODE_MARKER = re.compile(
    r"(?i)(?<![A-Za-z0-9])S\d{1,2}(?![A-Za-z0-9])|\bSeason\s*\d|Сезон|Серии"
)

MOVIE_CAPS = """<?xml version="1.0" encoding="UTF-8"?>
<caps>
  <server version="1.0" title="CinePick"/>
  <limits default="100" max="200"/>
  <searching>
    <search available="yes" supportedParams="q"/>
    <tv-search available="no" supportedParams="q,season,ep"/>
    <movie-search available="yes" supportedParams="q,imdbid,tmdbid"/>
    <audio-search available="no" supportedParams="q"/>
    <book-search available="no" supportedParams="q"/>
  </searching>
  <categories>
    <category id="2000" name="Movies"/>
  </categories>
</caps>"""

MOVIE_Q_ONLY_CAPS = """<?xml version="1.0" encoding="UTF-8"?>
<caps>
  <server version="1.0" title="CinePick"/>
  <limits default="100" max="200"/>
  <searching>
    <search available="yes" supportedParams="q"/>
    <tv-search available="no" supportedParams="q,season,ep"/>
    <movie-search available="yes" supportedParams="q"/>
    <audio-search available="no" supportedParams="q"/>
    <book-search available="no" supportedParams="q"/>
  </searching>
  <categories>
    <category id="2000" name="Movies"/>
  </categories>
</caps>"""

TV_CAPS = """<?xml version="1.0" encoding="UTF-8"?>
<caps>
  <server version="1.0" title="CinePick"/>
  <limits default="100" max="200"/>
  <searching>
    <search available="yes" supportedParams="q"/>
    <tv-search available="yes" supportedParams="q,season,ep,tvdbid"/>
    <movie-search available="no" supportedParams="q"/>
    <audio-search available="no" supportedParams="q"/>
    <book-search available="no" supportedParams="q"/>
  </searching>
  <categories>
    <category id="5000" name="TV"/>
  </categories>
</caps>"""


def _has_cyrillic(text: str) -> bool:
    return bool(CYRILLIC.search(text))


def _english_title(text: str, fallback: str | None) -> str | None:
    for part in SPLIT.split(text):
        candidate = part.strip()
        if candidate and not _has_cyrillic(candidate) and LATIN_WORD.search(candidate):
            return candidate
    return (fallback or "").strip() or None


def _find_marker(
    text: str,
    episode_count: int | None = None,
    requested_season: int | None = None,
) -> tuple[int, int, str, bool] | None:
    """Найти сезон/серии: (начало, конец, маркер, нужен ли слэш).

    `episode_count` — сколько серий в сезоне по TMDb. Если известно и в
    названии только «S01» без диапазона, отдаём «S01E01-E06»: иначе Sonarr
    считает grab одиночным эпизодом и при импорте пака берёт только первый
    файл, а остальные висят в очереди с «episode was not found».

    `requested_season` — сезон из запроса Sonarr: диапазон подставляется
    только для него, чтобы пак другого сезона не получил чужое число серий.
    """

    def pack(number: int) -> str:
        if (
            episode_count
            and episode_count > 1
            and (requested_season is None or requested_season == number)
        ):
            return f"S{number:02d}E01-E{episode_count:02d}"
        return f"S{number:02d}"

    multi = MULTI_SEASON.search(text)
    if multi:
        numbers = [int(group) for group in multi.groups() if group]
        if len(numbers) >= 2 and numbers[0] < numbers[1]:
            label = f"S{numbers[0]:02d}-S{numbers[1]:02d}"
            return multi.start(), multi.end(), label, False

    season_match = SEASON_MARK.search(text)
    if season_match:
        season = int(next(group for group in season_match.groups() if group))
        episodes = EPISODE_RANGE.search(text, season_match.end())
        if episodes:
            first = int(episodes.group(1))
            last = int(episodes.group(2) or episodes.group(1))
            total = int(episodes.group(3))
            if last != first and last - first + 1 > 30:
                # «5 сезон, серии 1-62» — на самом деле сборник сезонов 1-5
                label = f"S01-S{season:02d}"
                return season_match.start(), episodes.end(), label, False
            if last != first:
                label = f"S{season:02d}E{first:02d}-E{last:02d}"
                return season_match.start(), episodes.end(), label, True
            if first == total:
                # «Серии: 8 из 8» у сезон-пака — это количество, а не серия
                return season_match.start(), episodes.end(), pack(season), False
            label = f"S{season:02d}E{first:02d}"
            return season_match.start(), episodes.end(), label, True
        return season_match.start(), season_match.end(), pack(season), False

    marker = PACK_MARKER.search(text)
    if marker:
        return marker.start(), marker.end(), pack(int(marker.group(1))), False
    return None


def normalize_title(
    title: str,
    query: str | None = None,
    year: int | None = None,
    episode_count: int | None = None,
    season: int | None = None,
) -> str:
    """Переписать название в вид, который понимает Sonarr.

    Названия без кириллицы и уже нормальные (NoNaMe: «… / S2E1-8 of 8»)
    не трогаем — Sonarr их и так разбирает.

    `year` — год сериала из TMDb. Он нужен, когда название неоднозначное
    («The Body»), но год из самой раздачи брать нельзя: там часто год
    релиза, а не сериала, и Sonarr тогда не находит сериал.
    """
    text = _fix_encoding(title) or ""
    # редкие названия приходят в двойной кракозябре — чиним до трёх раз
    for _ in range(2):
        fixed = _fix_encoding(text)
        if fixed == text:
            break
        text = fixed
    if not text or not _has_cyrillic(text):
        return text

    marker = _find_marker(text, episode_count, season)
    if marker is None:
        return text

    start, end, label, use_slash = marker
    english = _english_title(text[:start].rstrip(" /[-–"), query)
    if not english:
        return text
    english = TRAILING_YEAR.sub("", english).strip() or english
    name = english
    if year and str(year) not in english:
        name = f"{english} ({year})"
    tail = text[end:].strip(" /")
    if tail.startswith("]"):
        tail = tail[1:].strip()
    separator = " / " if use_slash else " "
    return f"{name}{separator}{label} {tail}".strip()


def _query_title(query: str | None) -> str | None:
    """Название из запроса — только латиница или кириллица.

    Иероглифы и ромадзи подставлять нельзя: индексатор на такой запрос отдаёт
    посторонние раздачи, и они уезжают в Radarr под чужим именем. Так
    «Мастер и Маргарита» скачался как «Мальчик и птица».
    """
    text = (query or "").strip(" /")
    if not text:
        return None
    if LATIN_WORD.search(text) or _has_cyrillic(text):
        return text
    return None


def _movie_english(text: str, year_start: int, query: str | None) -> str | None:
    prefix = text[:year_start]
    candidates: list[str] = []
    for part in SPLIT.split(prefix):
        # режиссёры в скобках и теги в квадратных скобках не относятся к названию
        candidate = part.split("(")[0].split("[")[0].strip(" /-–)")
        if candidate and not _has_cyrillic(candidate) and LATIN_WORD.search(candidate):
            candidates.append(candidate)
    # если в названии несколько латинских вариантов (Tonari no Totoro /
    # My Neighbor Totoro), выбираем тот, что совпадает с названием фильма
    needle = (query or "").strip().lower()
    if needle:
        for candidate in candidates:
            if needle in candidate.lower():
                return candidate
    if candidates:
        return candidates[0]
    return _query_title(query)


def _has_latin_name(text: str) -> bool:
    """Есть ли в названии раздачи латинская часть имени (а не теги вроде BDRip)."""
    return _movie_english(text, len(text), None) is not None


YEAR = re.compile(r"\b(19|20)\d{2}\b")


def normalize_movie_title(
    title: str, query: str | None = None, year: int | None = None
) -> str:
    """Переписать название фильма в вид «English Title (Year) …» для Radarr.

    Если в самом названии года нет (индексатор часто его не пишет), берём год
    фильма из TMDb — без года Radarr такие релизы не сопоставляет.
    """
    text = _fix_encoding(title) or ""
    for _ in range(2):
        fixed = _fix_encoding(text)
        if fixed == text:
            break
        text = fixed
    if not text or not _has_cyrillic(text):
        return text
    found = YEAR.search(text)
    # Год фильма — это год из TMDb. Первое четырёхзначное число в строке
    # годится не всегда: у «Бегущий по лезвию 2049» это часть названия, и
    # Radarr разбирал «Blade Runner 2049 (2049)» как «Blade Runner» + год
    # 2049 → Unknown Movie.
    effective = str(year) if year else (found.group(0) if found else None)
    if not effective:
        return text
    # латинское имя ищем до метаданных раздачи: число в названии может
    # стоять раньше английской части и обрезать её
    bracket = text.find("[")
    cut = bracket if bracket != -1 else (found.start() if found else len(text))
    english = _movie_english(text, cut, query)
    if not english:
        return text
    if bracket != -1:
        tail = text[bracket:]
    elif found:
        tail = text[found.end():]
    else:
        position = text.find(english)
        tail = text[position + len(english):] if position >= 0 else ""
    tail = tail.strip(" ,.;")
    tail = re.sub(r"^(г\.?|года)\s*,?\s*", "", tail, flags=re.I)
    # остатки закрывающих скобок от «[Movie][1988][DUB]»
    tail = tail.lstrip("]) ").strip()
    # «Blade Runner 2049 (2017)» Radarr разбирает без «2049»: номер в
    # названии съедается как год. Без скобок («… 2049 2017») разбор верный.
    stamp = effective if re.search(r"(19|20)\d{2}$", english) else f"({effective})"
    return f"{english} {stamp} {tail}".strip()


_SEASON_TOKEN = re.compile(
    r"(?i)\[?\bS\d{1,2}(?:E\d{1,3}(?:-E?\d{1,3})?)?\b\]?"
)


def normalize_bilingual_title(
    title: str,
    query: str | None = None,
    year: int | None = None,
    episode_count: int | None = None,
    season: int | None = None,
) -> str:
    """«Хорошая дочь / The Good Daughter [S01] …» → «The Good Daughter [S01] …».

    Индексатор ставит русское название первым, из-за чего Sonarr видит
    Unknown Series. Берём латинскую часть и сохраняем хвост с сезоном.
    Если латинской части нет — работает обычный normalize_title.
    """
    text = _fix_encoding(title) or ""
    for _ in range(2):
        fixed = _fix_encoding(text)
        if fixed == text:
            break
        text = fixed
    if not text or not _has_cyrillic(text):
        return text

    part = _english_title(text, None)
    if not part:
        return normalize_title(
            title, query, year=year, episode_count=episode_count, season=season
        )

    # хвост от маркера сезона/серий: Sonarr должен видеть SxxEyy как есть
    marker = _SEASON_TOKEN.search(part)
    if marker:
        token = marker.group(0)
        bare = token.strip("[] ")
        if SEASON_ONLY.fullmatch(bare) and episode_count and episode_count > 1:
            season_number = int(re.search(r"\d+", bare).group())
            if season is None or season == season_number:
                expanded = f"S{season_number:02d}E01-E{episode_count:02d}"
                part = part[: marker.start()] + expanded + part[marker.end():]
                marker = _SEASON_TOKEN.search(part)
        name = part[: marker.start()].strip(" /-–")
        tail = part[marker.start():].strip()
    else:
        name = part.strip(" /-–")
        tail = ""
    if not name:
        return normalize_title(
            title, query, year=year, episode_count=episode_count, season=season
        )
    if year and str(year) not in name and str(year) not in tail:
        name = f"{name} ({year})"
    return f"{name} {tail}".strip()


def _pub_date(value: Any) -> str:
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            return format_datetime(parsed)
        except ValueError:
            pass
        try:
            parsed = parsedate_to_datetime(value)
            if parsed is not None:
                return format_datetime(parsed)
        except (TypeError, ValueError):
            pass
    return format_datetime(datetime.now().astimezone())


def _category(item: dict[str, Any], default: int = TV_CATEGORY) -> int:
    for entry in item.get("categories") or []:
        try:
            code = int(entry.get("id") or 0)
        except (TypeError, ValueError):
            continue
        if 2000 <= code < 6000:
            return MOVIE_CATEGORY if code < 3000 else TV_CATEGORY
    return default


def _item_xml(item: dict[str, Any], title: str, category: int) -> str:
    size = int(item.get("size") or 0)
    link = str(item.get("downloadUrl") or item.get("guid") or "")
    guid = str(item.get("guid") or link)
    info = str(item.get("infoUrl") or "")
    attrs = [
        ("seeders", item.get("seeders") or 0),
        ("peers", item.get("leechers") or 0),
        ("category", category),
        ("size", size),
    ]
    if item.get("tvdb_id"):
        attrs.append(("tvdbid", int(item["tvdb_id"])))
    attr_xml = "".join(
        f'<torznab:attr name="{name}" value="{escape(str(value))}"/>'
        for name, value in attrs
    )
    return (
        "<item>"
        f"<title>{escape(title)}</title>"
        f'<guid isPermaLink="false">{escape(guid)}</guid>'
        f"<link>{escape(link)}</link>"
        f"<comments>{escape(info)}</comments>"
        f"<pubDate>{_pub_date(item.get('publishDate'))}</pubDate>"
        f"<size>{size}</size>"
        f"<category>{category}</category>"
        f'<enclosure url="{escape(link)}" length="{size}" type="application/x-bittorrent"/>'
        f"{attr_xml}"
        "</item>"
    )


def feed(
    items: list[tuple[dict[str, Any], str]],
    *,
    query: str = "",
    default_category: int = TV_CATEGORY,
    channel_title: str = "CinePick",
) -> str:
    """Собрать Torznab RSS из пар (запись Prowlarr, нормализованное имя)."""
    body = "".join(
        _item_xml(item, title, _category(item, default_category))
        for item, title in items
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom" '
        'xmlns:torznab="http://torznab.com/schemas/2015/feed">'
        "<channel>"
        f"<title>{escape(channel_title)}</title>"
        f"<description>{escape(query)}</description>"
        f"{body}"
        "</channel></rss>"
    )


def search_releases(
    *,
    query: str = "",
    season: int | None = None,
    episode: int | None = None,
    tvdb_id: int | None = None,
    limit: int = 100,
    offset: int = 0,
    indexer_id: int | None = None,
) -> list[dict[str, Any]]:
    """Поиск в Prowlarr по одному индексатору из конфига."""
    settings = get_settings()
    if settings.is_mock or not settings.prowlarr_url or not indexer_id:
        return []
    params: dict[str, Any] = {
        "query": query,
        "type": "tvsearch" if season or episode else "search",
        "indexerIds": [int(indexer_id)],
        "limit": max(1, min(int(limit or 100), 200)),
        "offset": max(0, int(offset or 0)),
    }
    if season:
        params["seasonNumber"] = int(season)
    if episode:
        params["episodeNumber"] = int(episode)
    if tvdb_id:
        params["tvdbId"] = int(tvdb_id)
    try:
        data = get_http().get_json(
            "prowlarr",
            f"{settings.prowlarr_url.rstrip('/')}/api/v1/search",
            params=params,
            headers={"X-Api-Key": settings.prowlarr_api_key},
            timeout=90,
        )
    except Exception:
        return []
    return data if isinstance(data, list) else []


def _movie_queries(tmdb_id: int | None, imdb_id: str | None) -> list[str]:
    """Варианты названия для поиска: локализованное, оригинальное, английское.

    Индексатор хранит часть названий в битой кодировке: русский запрос не
    находит «Мой сосед Тоторо», а «My Neighbor Totoro» — находит.
    """
    queries: list[str] = []
    if tmdb_id:
        try:
            from .tmdb import tmdb

            client = tmdb()
            info = client.details(int(tmdb_id), "movie")
            for key in ("title", "original_title"):
                value = str(info.get(key) or "").strip()
                if value and value not in queries:
                    queries.append(value)
            english = client.english_title(int(tmdb_id), "movie")
            if english and english not in queries:
                queries.append(english)
        except Exception:
            pass
    if not queries and imdb_id:
        try:
            from .tmdb import tmdb

            data = tmdb().find_by_external(imdb_id, "imdb_id")
            for item in data.get("movie_results") or []:
                value = str(item.get("original_title") or item.get("title") or "")
                if value and value not in queries:
                    queries.append(value)
        except Exception:
            pass
    return queries


def _movie_query(tmdb_id: int | None, imdb_id: str | None) -> str:
    """Название фильма для поиска: Radarr присылает только id."""
    if tmdb_id:
        try:
            from .tmdb import tmdb

            info = tmdb().details(int(tmdb_id), "movie")
            return str(info.get("original_title") or info.get("title") or "")
        except Exception:
            pass
    if imdb_id:
        try:
            from .tmdb import tmdb

            data = tmdb().find_by_external(imdb_id, "imdb_id")
            for item in data.get("movie_results") or []:
                title = item.get("original_title") or item.get("title")
                if title:
                    return str(title)
        except Exception:
            pass
    return ""



_COLLECTION_SUFFIX = re.compile(
    r"\s*[\(\[]?(Collection|Коллекция)[\)\]]?\.?$", re.IGNORECASE
)


def _collection_query(tmdb_id: int | None) -> str:
    """Название коллекции TMDb — запасной запрос, если фильма нет по одному."""
    if not tmdb_id:
        return ""
    try:
        from .tmdb import tmdb

        info = tmdb().details(int(tmdb_id), "movie")
        collection_id = info.get("collection_id")
        if collection_id:
            english = tmdb().collection_name(int(collection_id))
            if english:
                return english
        return str(info.get("collection_name") or "").strip()
    except Exception:
        return ""


def collection_variants(name: str) -> list[str]:
    """Варианты запроса по коллекции: «Collection» / без него / «Trilogy».

    Индексатор хранит трилогии как «… Trilogy», поэтому одного названия
    коллекции из TMDb («… Collection») недостаточно.
    """
    if not name.strip():
        return []
    variants: list[str] = []
    if re.search(r"collection", name, flags=re.IGNORECASE):
        variants.append(re.sub(r"collection", "trilogy", name, flags=re.IGNORECASE))
    stripped = _COLLECTION_SUFFIX.sub("", name).strip()
    if stripped:
        variants.append(stripped)
    variants.append(name.strip())
    # без повторов, сохраняя порядок
    return list(dict.fromkeys(variants))


def _prowlarr_search(
    query: str, *, limit: int, offset: int, indexer_id: int | None = None
) -> list[dict[str, Any]]:
    settings = get_settings()
    if not indexer_id:
        return []
    params: dict[str, Any] = {
        "query": query,
        "type": "search",
        "indexerIds": [int(indexer_id)],
        "limit": max(1, min(int(limit or 100), 200)),
        "offset": max(0, int(offset or 0)),
    }
    try:
        data = get_http().get_json(
            "prowlarr",
            f"{settings.prowlarr_url.rstrip('/')}/api/v1/search",
            params=params,
            headers={"X-Api-Key": settings.prowlarr_api_key},
            timeout=90,
        )
    except Exception:
        return []
    return data if isinstance(data, list) else []


def _movie_rows(
    rows: list[dict[str, Any]],
    *,
    query: str,
    normalize: bool,
    year: int | None = None,
) -> list[tuple[dict[str, Any], str]]:
    result: list[tuple[dict[str, Any], str]] = []
    for row in rows:
        codes = []
        for category in row.get("categories") or []:
            try:
                codes.append(int(category.get("id") or 0))
            except (TypeError, ValueError):
                continue
        raw = str(row.get("title") or "")
        is_movie = any(2000 <= code < 3000 for code in codes)
        # аниме-фильмы некоторых индексаторов лежат в категории 5070, а не 2000:
        # без этого «Мой сосед Тоторо» не доходил до Radarr
        if not is_movie and 5070 in codes:
            is_movie = bool(MOVIE_MARK.search(raw)) and not EPISODE_MARKER.search(raw)
        if codes and not is_movie:
            continue
        if normalize and not _has_latin_name(raw) and not _query_title(query):
            # в самом названии нет латиницы, а запрос (ромадзи, иероглифы)
            # подставить нельзя — Radarr сопоставит строку с чужим фильмом
            continue
        title = (
            normalize_movie_title(raw, query, year=year)
            if normalize
            else (_fix_encoding(raw) or "")
        )
        if title:
            result.append((row, title))
    return result


def _row_key(row: dict[str, Any]) -> str:
    return str(row.get("guid") or row.get("infoHash") or row.get("title") or "")


def q_only_movie_releases(
    *,
    query: str = "",
    limit: int = 100,
    offset: int = 0,
    indexer_id: int | None = None,
) -> list[tuple[dict[str, Any], str]]:
    """Фильмы только по названию (q-only).

    Radarr ищет по imdbid, но часть релизов так не находится. Здесь запрос
    идёт только по названию — отдельный q-only профиль.
    """
    settings = get_settings()
    if (
        settings.is_mock
        or not settings.prowlarr_url
        or not query.strip()
        or not indexer_id
    ):
        return []
    rows = _prowlarr_search(
        query,
        limit=limit,
        offset=offset,
        indexer_id=int(indexer_id),
    )
    return _movie_rows(rows, query=query, normalize=True)


def movie_releases(
    *,
    query: str = "",
    imdb_id: str | None = None,
    tmdb_id: int | None = None,
    limit: int = 100,
    offset: int = 0,
    indexer_id: int | None = None,
) -> list[tuple[dict[str, Any], str]]:
    settings = get_settings()
    if settings.is_mock or not settings.prowlarr_url or not indexer_id:
        return []
    year: int | None = None
    if tmdb_id:
        try:
            from .tmdb import tmdb

            info = tmdb().details(int(tmdb_id), "movie")
            year = int(info.get("year") or 0) or None
        except Exception:
            year = None
    variants = [query.strip()] if query.strip() else _movie_queries(tmdb_id, imdb_id)
    variants = [item for item in variants if item.strip()]
    if not variants:
        return []
    rows: list[dict[str, Any]] = []
    result: list[tuple[dict[str, Any], str]] = []
    for variant in variants:
        rows = _prowlarr_search(
            variant, limit=limit, offset=offset, indexer_id=indexer_id
        )
        result = _movie_rows(rows, query=variant, normalize=True, year=year)
        if result:
            query = variant
            break

    # отдельных релизов фильма нет — пробуем коллекцию (трилогия/пак).
    # Без tmdb_id коллекцию не собрать, но найденное по названию отдаём:
    # раньше здесь стоял return [] и поиск только по q всегда был пустым.
    if not tmdb_id:
        return result
    seen = {_row_key(row) for row in rows}
    collected: list[tuple[dict[str, Any], str]] = []
    collected_keys: set[str] = set()
    for variant in collection_variants(_collection_query(tmdb_id)):
        extra = [
            row
            for row in _prowlarr_search(
                variant, limit=limit, offset=offset, indexer_id=indexer_id
            )
            if _row_key(row) not in seen and _row_key(row) not in collected_keys
        ]
        for row, title in _movie_rows(extra, query=variant, normalize=False):
            collected.append((row, title))
            collected_keys.add(_row_key(row))
        if len(collected) >= limit:
            break
    return collected or result


def feed_releases(
    *,
    limit: int = 100,
    offset: int = 0,
    movie: bool = False,
    indexer_id: int | None = None,
) -> list[tuple[dict[str, Any], str]]:
    """Лента индексатора без запроса — для проверки индексатора и RSS.

    Sonarr/Radarr при проверке и RSS-синхронизации не передают `q`, а поиск
    через API Prowlarr без запроса не работает. Поэтому берём torznab-ленту
    индексатора напрямую и нормализуем названия так же, как в поиске.
    """
    settings = get_settings()
    if settings.is_mock or not settings.prowlarr_url or not indexer_id:
        return []
    params = {
        "apikey": settings.prowlarr_api_key,
        "t": "search" if movie else "tvsearch",
        "cat": MOVIE_CATEGORY if movie else TV_CATEGORY,
        "limit": max(1, min(int(limit or 100), 200)),
        "offset": max(0, int(offset or 0)),
    }
    try:
        response = get_http().request(
            "prowlarr",
            "GET",
            f"{settings.prowlarr_url.rstrip('/')}"
            f"/{int(indexer_id)}/api",
            params=params,
            timeout=90,
        )
        root = ET.fromstring(response.text)
    except Exception:
        return []

    result: list[tuple[dict[str, Any], str]] = []
    for node in root.iter("item"):
        fields: dict[str, str] = {}
        categories: list[dict[str, int]] = []
        attrs: dict[str, str] = {}
        for child in node:
            tag = child.tag.split("}")[-1]
            if tag == "category":
                text = (child.text or "").strip()
                if text.isdigit():
                    categories.append({"id": int(text)})
            elif tag == "attr":
                attrs[str(child.get("name"))] = str(child.get("value") or "")
            else:
                fields[tag] = (child.text or "").strip()
        source = fields.get("title", "")
        normalized = (
            normalize_movie_title(source) if movie else normalize_title(source)
        )
        if not normalized:
            continue
        size = fields.get("size") or "0"
        result.append(
            (
                {
                    "title": source,
                    "guid": fields.get("guid"),
                    "downloadUrl": fields.get("link"),
                    "infoUrl": fields.get("comments"),
                    "size": int(size) if size.isdigit() else 0,
                    "publishDate": fields.get("pubDate"),
                    "categories": categories,
                    "seeders": int(attrs.get("seeders") or 0),
                    "leechers": int(attrs.get("peers") or 0),
                },
                normalized,
            )
        )
    return result


_YEAR_SUFFIX = re.compile(r"[\(\[]?\b((?:19|20)\d{2})\b[\)\]]?\s*$")


def _tvdb_by_query(query: str) -> int | None:
    """TVDB id по названию из запроса Sonarr (когда он не прислал tvdbid)."""
    text = (query or "").strip()
    if not text:
        return None
    suffix = TRAILING_YEAR.search(text)
    base = text[: suffix.start()].strip(" -–") if suffix else text
    year = int(suffix.group(0).strip(" ()[]")) if suffix else None

    def load() -> int | None:
        from .tmdb import tmdb

        client = tmdb()
        try:
            results = client.search(base, 10)
        except Exception:
            return None
        candidates = [item for item in results or [] if item.get("media_type") == "tv"]
        if year:
            exact = [item for item in candidates if int(item.get("year") or 0) == year]
            if exact:
                candidates = exact
        for item in candidates:
            tmdb_id = int(item.get("tmdb_id") or 0)
            if not tmdb_id:
                continue
            try:
                ids = client.external_ids(tmdb_id, "tv")
            except Exception:
                continue
            tvdb = ids.get("tvdb_id")
            if tvdb:
                return int(tvdb)
        return None

    return cached_call(
        "torznab",
        make_key("torznab", "query-tvdb", (base or text).lower()),
        86400,
        load,
    )


def _series_year_by_tvdb(tvdb_id: int | None) -> int | None:
    """Год сериала по TVDB id — точнее поиска по названию."""
    if not tvdb_id:
        return None

    def load() -> int | None:
        from .tmdb import tmdb

        try:
            data = tmdb().find_by_external(str(tvdb_id), "tvdb_id")
        except Exception:
            return None
        for item in data.get("tv_results") or []:
            date = str(item.get("first_air_date") or "")
            if len(date) >= 4 and date[:4].isdigit():
                return int(date[:4])
        return None

    return cached_call(
        "torznab", make_key("torznab", "tvdb-year", int(tvdb_id)), 86400, load
    )


def _series_year(query: str) -> int | None:
    """Год сериала по названию из запроса Sonarr (кэш на сутки).

    Sonarr иногда присылает название вместе с годом — «The Body (2026)».
    TMDb по такой строке ничего не находит, поэтому ищем по названию без
    года, а год из запроса используем как запасной вариант: без него
    Sonarr не отличает «The Body (2026)» от одноимённых сериалов.
    """
    text = (query or "").strip()
    if not text:
        return None
    suffix = _YEAR_SUFFIX.search(text)
    base = text[: suffix.start()].strip(" -–") if suffix else text
    fallback = int(suffix.group(1)) if suffix else None

    def load() -> int | None:
        from .tmdb import tmdb

        for candidate in dict.fromkeys([base, text]):
            if not candidate:
                continue
            try:
                results = tmdb().search(candidate, 10)
            except Exception:
                continue
            for item in results or []:
                if item.get("media_type") == "tv" and item.get("year"):
                    return int(item["year"])
        return None

    if fallback:
        # год прямо из запроса Sonarr («The Body (2026)») — самый надёжный
        return fallback
    year = cached_call(
        "torznab", make_key("torznab", "year", (base or text).lower()), 86400, load
    )
    return int(year) if isinstance(year, int) else None


def _series_title_matches(raw: str, *names: str | None) -> bool:
    """Похоже ли название раздачи на название сериала.

    tvdbid в выдаче Sonarr решает больше, чем название: получив атрибут, он
    берёт релиз даже чужого сериала, случайно попавшего в поиск («Lucky»
    тянул «Spelskandalen» и «Xian tai you shu»). Поэтому ID вешаем только
    когда в названии раздачи есть слова запрошенного сериала.
    """
    text = re.sub(r"[^\w]+", " ", str(raw or "").lower())
    for name in names:
        if not name:
            continue
        words = [
            word
            for word in re.sub(r"[^\w]+", " ", str(name).lower()).split()
            if len(word) >= 3 and not word.isdigit()
        ]
        if not words:
            continue
        hits = sum(1 for word in words if word in text)
        if hits >= max(1, (len(words) + 1) // 2):
            return True
    return False


def _title_by_tvdb(tvdb_id: int | None) -> str:
    """Название сериала по TVDB id — Sonarr шлёт его вместо `q`."""
    if not tvdb_id:
        return ""

    def load() -> str:
        from .tmdb import tmdb

        try:
            data = tmdb().find_by_external(str(tvdb_id), "tvdb_id")
        except Exception:
            return ""
        for item in data.get("tv_results") or []:
            title = item.get("name") or item.get("original_name")
            if title:
                return str(title)
        return ""

    return cached_call(
        "torznab", make_key("torznab", "tvdb", int(tvdb_id)), 86400, load
    )


def _season_episode_count(tvdb_id: int | None, season: int | None) -> int | None:
    """Сколько серий в сезоне по TMDb (через TVDB id из запроса Sonarr)."""
    if not tvdb_id or not season:
        return None

    def load() -> int | None:
        from .tmdb import tmdb

        try:
            data = tmdb().find_by_external(str(tvdb_id), "tvdb_id")
        except Exception:
            return None
        for item in data.get("tv_results") or []:
            tmdb_id = item.get("id")
            if not tmdb_id:
                continue
            try:
                episodes = tmdb().season(int(tmdb_id), int(season))
            except Exception:
                continue
            if episodes:
                return len(episodes)
        return None

    return cached_call(
        "torznab",
        make_key("torznab", "season-count", int(tvdb_id), int(season)),
        86400,
        load,
    )


def releases(
    *,
    query: str = "",
    season: int | None = None,
    episode: int | None = None,
    tvdb_id: int | None = None,
    limit: int = 100,
    offset: int = 0,
    indexer_id: int | None = None,
    bilingual: bool = False,
) -> list[tuple[dict[str, Any], str]]:
    # Sonarr при поиске сезона шлёт tvdbid и season без q — название
    # достаём из TMDb, иначе искать нечего
    if not query.strip() and tvdb_id:
        query = _title_by_tvdb(tvdb_id)
    # без запроса Sonarr просит ленту (проверка индексатора / RSS) —
    # отдаём то, что индексатор реально публикует
    if not query.strip():
        return feed_releases(
            limit=limit, offset=offset, indexer_id=indexer_id
        )
    rows = search_releases(
        query=query,
        season=season,
        episode=episode,
        tvdb_id=tvdb_id,
        limit=limit,
        offset=offset,
        indexer_id=indexer_id,
    )
    result: list[tuple[dict[str, Any], str]] = []
    if not tvdb_id:
        tvdb_id = _tvdb_by_query(query)
    year = _series_year_by_tvdb(tvdb_id) or _series_year(query)
    tvdb_title = _title_by_tvdb(tvdb_id) if tvdb_id else ""
    episode_count = _season_episode_count(tvdb_id, season)
    for row in rows:
        raw = _fix_encoding(str(row.get("title") or "")) or ""
        title = (
            normalize_bilingual_title(
                raw, query, year=year, episode_count=episode_count, season=season
            )
            if bilingual
            else normalize_title(
                raw, query, year=year, episode_count=episode_count, season=season
            )
        )
        if title:
            # tvdbid вешаем только на сезон/серии и только если название
            # раздачи похоже на запрошенный сериал: иначе Sonarr примет по ID
            # посторонний релиз, случайно попавший в выдачу по слову
            if tvdb_id and EPISODE_MARKER.search(raw) and _series_title_matches(
                raw, query, tvdb_title
            ):
                row["tvdb_id"] = int(tvdb_id)
            result.append((row, title))
    return result
