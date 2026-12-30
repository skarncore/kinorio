"""Автоматическая загрузка фильма из пака (трилогия/коллекция).

Radarr работает по модели «один фильм — один релиз» и коллекции не берёт.
CinePick добирает такие фильмы сам: добавляет торрент в qBittorrent на
паузе, оставляет только файл нужного фильма, а после загрузки отдаёт его
Radarr через Manual Import — дальше работает обычный конвейер (качество,
переименование, история, статус «скачан»).
"""

from __future__ import annotations

import logging
import re
import time
from datetime import timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import torznab_config
from ..cache import cache, make_key
from ..config import get_settings
from ..db import session_scope
from ..http import get_http
from ..models import MediaRequest, PackDownload, SeriesFollow, Title
from ..quality import parse_release_title, quality_resolution
from ..utils import utcnow
from . import notify, torznab
from .downloads import human_bytes, human_seconds
from .jellyfin import jellyfin
from .qbittorrent import PAUSED_STATES, qbittorrent
from .queue_import import _guessed_quality_replacement, _quality_name
from .radarr import radarr
from .sonarr import sonarr

log = logging.getLogger(__name__)

PACK_CATEGORY = "cinepick-pack"
# 4K-трилогии — 100+ ГБ, ремюксы — 300+; такие паки не тянем.
MAX_PACK_BYTES = 120 * 1024**3
# Сборник сериала — это все сезоны сразу; 500 ГБ, как лимит качества в Sonarr
MAX_SERIES_PACK_BYTES = 500 * 1024**3
# Даём Radarr шанс найти одиночный релиз, прежде чем лезть в паки.
CONSIDER_AFTER = 90
# Пустой поиск и неудачную загрузку повторяем не чаще раза в сутки.
RETRY_AFTER = 6 * 3600
FAILED_RETRY_AFTER = 24 * 3600
MAX_IMPORT_ATTEMPTS = 3
# Сколько тайтлов проверяем за один проход consider_due. Каждая проверка —
# 1–3 поиска в Prowlarr, а rtproxy ищет последовательно: пачка из 20
# тайтлов ставила очередь на 4–10 минут, и Prowlarr не дожидался.
MAX_CONSIDER_PER_PASS = 6
_consider_cursor = 0
# Трекер вернул не .torrent (дневной лимит, рейтинг): индексатор ставим на
# паузу на 6 часов, чтобы следующий поиск шёл через другие.
INDEXER_BLOCK_TTL = 6 * 3600
BLOCKED_RETRY_AFTER = 6 * 3600
TORRENT_MAX_BYTES = 8 * 1024 * 1024
TORRENT_NOTICE_RE = re.compile(
    r"(недоступен торрент-файл|количество торрент-файлов в сутки|"
    r"доступное Вам количество|ограничено из-за низкого рейтинга|not a torrent)",
    re.IGNORECASE,
)
# После последней команды ManualImport ждём переноса файла, а не рубим сразу.
IMPORT_WAIT = 10 * 60
ACTIVE = ("downloading", "importing")
COMPLETE_STATES = {
    "uploading",
    "stalledUP",
    "pausedUP",
    "queuedUP",
    "forcedUP",
    "checkingUP",
}
VIDEO_EXTENSIONS = (".mkv", ".mp4", ".m4v", ".avi", ".ts", ".m2ts", ".mov", ".webm")
PACK_MARKERS = (
    "trilogy",
    "collection",
    "quadrilogy",
    "pentalogy",
    "anthology",
    "box set",
    "boxset",
    "коллекци",
    "трилоги",
    "антологи",
    "сборник",
)
_STOP_WORDS = {
    "the",
    "of",
    "and",
    "for",
    "with",
    "part",
    "chapter",
    "movie",
    "film",
    "extended",
    "edition",
    "remastered",
}


def _words(text: str) -> list[str]:
    return [word for word in re.split(r"[^0-9a-zа-я]+", (text or "").lower()) if word]


def is_pack(name: str) -> bool:
    """Пак из нескольких фильмов: трилогия, коллекция, бокс-сет."""
    lowered = " ".join(_words(name))
    return any(marker in lowered for marker in PACK_MARKERS)


def _is_video(name: str) -> bool:
    lowered = str(name or "").lower()
    return lowered.endswith(VIDEO_EXTENSIONS)


def _indexer_rank(item: dict[str, Any]) -> int:
    """Приоритет индексатора из конфига; меньше — выше."""
    return torznab_config.rank_for(item)


# Мусорные маркеры в именах файлов внутри торрента: название пака бывает
# чистым, а внутри лежит экранка.
_PACK_JUNK = re.compile(
    r"(?<![a-z0-9])(ts|tc|cam|camrip|telesync|hdcam|hdts|dvdscr|scr|screener)(?![a-z0-9])",
    re.IGNORECASE,
)
# Минимальный битрейт видео по профилю, кбит/с. Ниже — почти наверняка SD,
# пересобранный в 1080p-контейнер.
_MIN_KBPS = {"4k": 8000, "2160p": 8000, "1080p": 2000, "720p": 1000}


def _pack_file_reject(
    files: list[dict[str, Any]],
    picked_path: str,
    quality: str,
    runtime: int | None,
) -> str | None:
    """Причина отклонить скачанный пак или None, если файл годный."""
    for item in files:
        name = str(item.get("name") or "")
        if _is_video(name) and _PACK_JUNK.search(name):
            return f"мусорный маркер в имени файла: {name}"
    if not _is_video(picked_path):
        return f"выбранный файл не видео: {picked_path}"
    min_kbps = _MIN_KBPS.get(str(quality or "1080p").lower())
    if runtime and runtime > 0 and min_kbps:
        size = next(
            (int(item.get("size") or 0) for item in files
             if str(item.get("name") or "") == picked_path),
            0,
        )
        if size > 0:
            kbps = size * 8 / (runtime * 60) / 1000
            if kbps < min_kbps:
                return (f"битрейт {kbps:.0f} кбит/с ниже профиля "
                        f"{quality} ({min_kbps} кбит/с)")
    return None


def _quality_matches(name: str, quality: str) -> bool:
    info = parse_release_title(name)
    # Пак-путь добавляет торрент в qBittorrent напрямую, без Radarr, поэтому
    # мусор отсеиваем сами: CAM/TS, XviD/DivX и всё ниже 720p.
    if info.cam or (info.codec or "").lower() in ("xvid", "divx"):
        return False
    resolution = info.resolution
    if resolution is not None and resolution < 720:
        return False
    if quality == "4k":
        return resolution == 2160
    if quality == "720p":
        return resolution in (720, None)
    return resolution in (1080, None)


def _normalized_name(value: str) -> str:
    text = str(value or "").lower().replace("ё", "е")
    text = re.sub(r"[^0-9a-zа-я]+", " ", text)
    return " ".join(text.split())


def _name_variants(value: str) -> list[str]:
    """Полное имя и его части до «:», «|» и тире.

    Релизы часто обрезают подзаголовок: «The Lord of the Rings: The Rings
    of Power» приходит как «The Lord of the Rings (2022) S01-S02».
    """
    variants: list[str] = []
    for raw in (str(value or ""), *re.split(r"[:|–—]", str(value or ""))):
        normalized = _normalized_name(raw)
        if len(normalized) >= 3 and normalized not in variants:
            variants.append(normalized)
    return variants


_RELEASE_TITLE_MARKER_RE = re.compile(
    r"\[|\(|"
    r"(?<![0-9A-Za-zА-Яа-яЁё])[Ss]\d{1,2}(?:\s*[-–—]\s*[Ss]?\d{1,2})?"
    r"(?:\s*[EЕ]\d{1,3}(?:\s*[-–—]\s*[EЕ]?\d{1,3})?)?(?![0-9A-Za-zА-Яа-яЁё])|"
    r"(?<![0-9A-Za-zА-Яа-яЁё])(?:сезон|серии|серия)\s*[:.-]?\s*\d+|"
    r"(?<![0-9A-Za-zА-Яа-яЁё])(?:WEB[-\s]?DL|WEB[-\s]?Rip|BDRip|BDRemux|"
    r"Blu[-\s]?Ray|HDRip|HDTVRip|HDTV|DVDRip|SATRip|TVRip|CAMRip|"
    r"1080p|2160p|720p|480p|4K|UHD|HDR|DUB|MVO|DVO|AVO|"
    r"дубляж|лицензия|одноголос\w*|многоголос\w*|двухголос\w*)(?![0-9A-Za-zА-Яа-яЁё])|"
    r"(?<![0-9])(?:19|20)\d{2}(?![0-9])",
    re.IGNORECASE,
)


def _release_title_parts(release: str) -> list[str]:
    """Части названия релиза без сезона, года, качества и озвучки."""
    parts: list[str] = []
    for chunk in re.split(r"\s*[/|]\s*", str(release or "")):
        cut = len(chunk)
        pos = 0
        while True:
            match = _RELEASE_TITLE_MARKER_RE.search(chunk, pos)
            if match is None:
                break
            token = match.group(0)
            # «1923 S01E01»: год в самом начале — часть названия, а не год выхода.
            if token.isdigit() and not re.search(r"[A-Za-zА-Яа-яЁё]", chunk[: match.start()]):
                pos = match.end()
                continue
            cut = match.start()
            break
        normalized = _normalized_name(chunk[:cut])
        if normalized and normalized not in parts:
            parts.append(normalized)
    return parts


def _release_matches_title(
    release: str, title: Title, extra_titles: list[str] | tuple[str, ...] = ()
) -> bool:
    """Одна из частей названия релиза совпадает с именем сериала целиком.

    Подстрока не годится: короткое «Гордость» находилось внутри чужого
    релиза «Гордость и предубеждение». При этом укороченный подзаголовок
    («The Lord of the Rings» вместо «…: The Rings of Power») допустим.

    `extra_titles` — точные названия-варианты, например «Ландыши. Вторая
    весна» из названия сезона в TMDb: трекеры выпускают сезоны с подзаголовком.
    """
    parts = _release_title_parts(release)
    if not parts:
        return False
    needles = set(_name_variants(title.title) + _name_variants(title.original_title))
    for extra in extra_titles:
        needles.update(_name_variants(extra))
    return any(part in needles for part in parts)


def _season_aliases(
    title: Title, missing_seasons: set[int] | None
) -> list[str]:
    """Подзаголовки сезонов TMDb: «Ландыши» → «Ландыши. Вторая весна»."""
    try:
        from .tmdb import tmdb

        meta = tmdb().details(int(title.tmdb_id), "tv")
    except Exception:
        log.debug("tmdb seasons unavailable for %s", title.tmdb_id, exc_info=True)
        return []
    bases = [str(name or "").strip() for name in (title.title, title.original_title)]
    bases = [base for base in bases if base]
    aliases: list[str] = []
    for season in meta.get("seasons_info") or []:
        number = int(season.get("number") or 0)
        if number <= 0 or (missing_seasons and number not in missing_seasons):
            continue
        name = str(season.get("name") or "").strip()
        normalized_name = _normalized_name(name)
        # «Сезон 1» / «Season 1» — служебные названия, не подзаголовок
        if not name or re.fullmatch(r"(сезон|season)\s*\d+", normalized_name):
            continue
        for base in bases:
            alias = f"{base} {name}"
            if alias not in aliases:
                aliases.append(alias)
    return aliases


def candidate_from_release(
    raw: dict[str, Any], *, quality: str = "1080p", single: bool = False
) -> dict[str, Any] | None:
    """Релиз из preflight → кандидат для start().

    Ссылка на скачивание приходит от Prowlarr (downloadUrl), поэтому релиз
    можно взять с любого индексатора, а не только с приоритетного.
    """
    title = str(raw.get("title") or "")
    url = str(raw.get("download_url") or raw.get("downloadUrl") or "")
    if not title or not url or (not single and not is_pack(title)):
        return None
    if get_settings().download_exclude_3d and parse_release_title(title).is_3d:
        return None
    size = int(raw.get("size_bytes") or raw.get("size") or 0)
    if size <= 0 or size > MAX_PACK_BYTES:
        return None
    seeders = int(raw.get("seeders") or 0)
    if seeders <= 0:
        return None
    if not _quality_matches(title, quality):
        return None
    return {
        "title": title,
        "download_url": url,
        "size": size,
        "seeders": seeders,
        "indexer": str(raw.get("indexer") or ""),
    }


def candidates(
    title: Title,
    *,
    quality: str = "1080p",
    limit: int = 10,
    max_bytes: int = MAX_PACK_BYTES,
) -> list[dict[str, Any]]:
    """Паки с этим фильмом: приоритетный индексатор, затем сиды и размер."""
    indexer = torznab_config.packs_indexer()
    if indexer is None:
        return []
    rows = torznab.movie_releases(
        tmdb_id=title.tmdb_id, limit=100, indexer_id=indexer.indexer_id
    )
    result: list[dict[str, Any]] = []
    for row, _normalized in rows:
        name = str(row.get("title") or "")
        if not is_pack(name):
            continue
        if get_settings().download_exclude_3d and parse_release_title(name).is_3d:
            continue
        size = int(row.get("size") or 0)
        if size <= 0 or size > max_bytes:
            continue
        seeders = int(row.get("seeders") or 0)
        if seeders <= 0:
            continue
        if not _quality_matches(name, quality):
            continue
        result.append(
            {
                "title": name,
                "download_url": str(row.get("downloadUrl") or row.get("guid") or ""),
                "size": size,
                "seeders": seeders,
                "indexer": str(row.get("indexer") or ""),
            }
        )
    result = [item for item in result if item["download_url"]]
    # внутри индексатора — сначала живые раздачи, затем более полные
    result.sort(key=lambda item: (item["seeders"], item["size"]), reverse=True)
    result.sort(key=_indexer_rank)
    return result[:limit]


def _release_seasons(name: str) -> set[int] | None:
    """Сезоны, которые покрывает релиз; None — распознать не удалось.

    Нужно, чтобы не качать «S01-S02», когда эти сезоны уже на диске, а
    недостающие серии в третьем.
    """
    text = str(name or "")
    seasons: set[int] = set()
    for first, last in re.findall(r"[Ss](\d{1,2})\s*[-–—]\s*S?(\d{1,2})", text):
        start, end = int(first), int(last)
        if 0 < start <= end <= 50:
            seasons.update(range(start, end + 1))
    for raw in re.findall(r"[Ss](\d{1,2})\s*[EЕ]", text):
        seasons.add(int(raw))
    for raw in re.findall(r"(?:^|[^0-9A-Za-z])[Ss](\d{1,2})(?![0-9])", text):
        seasons.add(int(raw))
    for raw in re.findall(r"Сезон[:\s]*(\d{1,2})", text, re.IGNORECASE):
        seasons.add(int(raw))
    # Некоторые индексаторы метят сезон как «(ТВ-2)» / «TV-2»
    for raw in re.findall(
        r"(?:^|[^0-9A-Za-zА-Яа-я])(?:ТВ|TV)[\s.-]?(\d{1,2})(?![0-9])",
        text,
        re.IGNORECASE,
    ):
        seasons.add(int(raw))
    for first, last in re.findall(
        r"Сезоны\s*:?\s*(\d{1,2})\s*[-–—]\s*(\d{1,2})(?!\s*сери)", text, re.IGNORECASE
    ):
        start, end = int(first), int(last)
        if 0 < start <= end <= 50:
            seasons.update(range(start, end + 1))
    for raw in re.findall(r"(\d{1,2})\s*[-–—]?\s*сезон", text, re.IGNORECASE):
        seasons.add(int(raw))
    if not seasons:
        # «[ONA] [1-10 из 10]» — маркера сезона нет, нумерация с первой серии:
        # у аниме это единственный сезон
        if re.search(r"\[\s*1\s*[-–—]\s*\d{1,3}\s*из\s*\d{1,3}\s*\]", text):
            seasons.add(1)
    seasons.discard(0)
    return seasons or None


def _release_episodes(name: str) -> set[tuple[int, int]] | None:
    """Пары «сезон-эпизод», которые покрывает релиз; None — нет такой разметки."""
    text = str(name or "")
    pairs: set[tuple[int, int]] = set()
    for season, first, last in re.findall(
        r"[Ss](\d{1,2})\s*[EЕ](\d{1,3})(?:\s*[-–—]\s*[EЕ]?(\d{1,3}))?", text
    ):
        number, end = int(first), int(last or first)
        if 0 < int(season) and 0 < number <= end and end - number < 100:
            pairs.update((int(season), item) for item in range(number, end + 1))
    if pairs:
        return pairs
    # Индексатор: «Сезон: 1 / Серии: 1-2 из 8»
    found = re.search(r"Серии[:\s]*(\d{1,3})(?:\s*[-–—]\s*(\d{1,3}))?", text, re.IGNORECASE)
    seasons = _release_seasons(text)
    if found and seasons and len(seasons) == 1:
        season = next(iter(seasons))
        number, end = int(found.group(1)), int(found.group(2) or found.group(1))
        if 0 < number <= end and end - number < 100:
            pairs.update((season, item) for item in range(number, end + 1))
    if pairs:
        return pairs
    # Индексатор: «[1-13 из 13]» — серии сезона, номер сезона берём из ТВ-2/S02
    span = re.search(r"\[\s*(\d{1,3})\s*[-–—]\s*(\d{1,3})\s*из\s*\d{1,3}\s*\]", text)
    if span and seasons and len(seasons) == 1:
        season = next(iter(seasons))
        number, end = int(span.group(1)), int(span.group(2))
        if 0 < number <= end and end - number < 100:
            pairs.update((season, item) for item in range(number, end + 1))
    return pairs or None


_NON_SERIES_RE = re.compile(r"\b(?:movie|фильм|ova|special)\b", re.IGNORECASE)


def _release_year(name: str) -> int | None:
    """Год из названия релиза: «[2024]», «(2002)», «[1995 г.]»."""
    found = re.findall(r"(?<!\d)((?:19|20)\d{2})(?!\d)", str(name or ""))
    return int(found[0]) if found else None


def _looks_like_series(name: str) -> bool:
    """Релиз похож на сериал, а не на фильм/OVA с тем же названием.

    «Призрак в доспехах» — это и сериал 2026-го, и фильм 1995-го, и OVA
    «Arise»: без метки сезона/серий такой релиз брать нельзя.
    """
    text = str(name or "")
    if _NON_SERIES_RE.search(text):
        return False
    if _release_seasons(text) or _release_episodes(text):
        return True
    return bool(re.search(r"\[\s*tv\s*\]", text, re.IGNORECASE))


def series_candidates(
    title: Title,
    quality: str = "1080p",
    limit: int = 5,
    *,
    missing_seasons: set[int] | None = None,
    missing_episodes: dict[int, set[int]] | None = None,
) -> list[dict[str, Any]]:
    """Сборники сериала: мультисезон или сезон, с русской озвучкой и сидами.

    `missing_seasons` — сезоны, где есть серии без файлов: сборники, которые
    их не покрывают, не нужны (так «S01-S02» не качается, когда на диске
    уже есть оба сезона, а не хватает только S03).

    `missing_episodes` — недостающие серии по сезонам: если у релиза есть
    разметка эпизодов, она должна пересекаться с ними, иначе это дубль уже
    скачанного (пак «S01E01-02», когда не хватает только S01E03).
    """
    from .prowlarr import prowlarr as prowlarr_client

    # Индексаторы ищут по названию на языке релиза. Для «Поднятия уровня в
    # одиночку» русский запрос давал 0, оригинал у сериала японский
    # («俺だけレベルアップな件») — тоже 0, а английское название из переводов
    # TMDb («Solo Leveling») находит релизы. Год не передаём: сборник
    # второго сезона выходит не в год премьеры и с фильтром отсекался.
    client = prowlarr_client()
    variants: list[str] = []

    def add_variant(value: Any) -> None:
        text = str(value or "").strip()
        if not text or text in variants:
            return
        # запросы, где буквы есть, но ни латиницы, ни кириллицы (кандзи/кана),
        # индексаторам бесполезны; «12 12 12» и «1917» — валидные запросы
        if re.search(r"[^\W\d_]", text) and not re.search(r"[A-Za-zА-Яа-яЁё]", text):
            return
        variants.append(text)

    add_variant(title.title)
    add_variant(title.original_title)
    try:
        from .tmdb import tmdb

        add_variant(tmdb().english_title(int(title.tmdb_id), "tv"))
    except Exception:
        log.debug("english title unavailable for %s", title.tmdb_id, exc_info=True)

    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for query in variants:
        for row in client.releases(query, None, media_type="tv"):
            key = str(row.get("guid") or row.get("downloadUrl") or row.get("title") or "")
            if key and key in seen:
                continue
            seen.add(key)
            rows.append(row)
    result: list[dict[str, Any]] = []
    season_aliases = _season_aliases(title, missing_seasons)
    for row in rows:
        name = str(row.get("title") or "")
        if not _release_matches_title(name, title, season_aliases):
            continue
        if not _looks_like_series(name):
            continue
        # «Призрак в доспехах» 2002-го — другой сериал с тем же названием
        release_year = _release_year(name)
        if title.year and release_year and release_year < int(title.year) - 1:
            continue
        if missing_seasons:
            seasons = _release_seasons(name)
            episodes = _release_episodes(name)
            covered = {season for season, _ in episodes} if episodes else seasons
            if covered is not None and not (covered & missing_seasons):
                continue
            if episodes and missing_episodes:
                wanted = {
                    (season, episode)
                    for season in covered or ()
                    for episode in missing_episodes.get(season, ())
                }
                if not (episodes & wanted):
                    continue
        info = parse_release_title(name)
        require_russian = str(title.original_language or "").lower() != "ru"
        if require_russian and info.audio_language != "ru":
            continue
        # русский оригинал: маркера озвучки в названии нет, но явно чужой
        # релиз (Eng и т. п.) всё равно не берём
        if not require_russian and info.audio_language == "other":
            continue
        if info.cam or (info.codec or "").lower() in ("xvid", "divx"):
            continue
        if not _quality_matches(name, quality):
            continue
        size = int(row.get("size") or 0)
        if size <= 0 or size > MAX_SERIES_PACK_BYTES:
            continue
        seeders = int(row.get("seeders") or 0)
        if seeders <= 0:
            continue
        url = str(row.get("downloadUrl") or row.get("guid") or "")
        if not url:
            continue
        result.append(
            {
                "title": name,
                "download_url": url,
                "size": size,
                "seeders": seeders,
                "indexer": str(row.get("indexer") or ""),
                # Раздачи без тега разрешения (например, «Sweetpea S02E01-E06
                # [MVO]») часто оказываются SDTV .avi; при наличии явного
                # 1080p предпочитаем его.
                "_explicit_quality": info.resolution is not None,
            }
        )
    result.sort(
        key=lambda item: (
            bool(item.get("_explicit_quality")),
            item["seeders"],
            item["size"],
        ),
        reverse=True,
    )
    return result[:limit]


_UNSAFE_FOLDER_RE = re.compile(r'[\\/:*?"<>|]+')


def library_folder(title: Title) -> str:
    """Папка сериала в медиатеке для прямого пути без Sonarr.

    qBittorrent видит тот же /media, что и Sonarr, поэтому скачанное можно
    сразу положить в папку библиотеки — Jellyfin подхватит её сканом.
    """
    settings = get_settings()
    root = str(getattr(settings, "sonarr_root_folder", "") or "/media/TV").rstrip("/")
    name = str(title.title or title.original_title or f"tmdb-{title.tmdb_id}")
    name = _UNSAFE_FOLDER_RE.sub(" ", name).strip(" .") or f"tmdb-{title.tmdb_id}"
    if title.year:
        name = f"{name} ({int(title.year)})"
    return f"{root}/{name}"


def start_series(
    db: Session,
    request: MediaRequest | None,
    title: Title,
    options: list[dict[str, Any]],
    *,
    client: Any | None = None,
    direct_path: str | None = None,
) -> bool:
    """Скачать сборник сериала.

    Sonarr мультисезонные релизы не берёт, поэтому качаем сами, а файлы
    потом импортируем в Sonarr через ManualImport (см. _import_series).
    direct_path — для сериалов, которых нет в TVDB/Sonarr: файлы сразу
    сохраняются в папку медиатеки и подхватываются Jellyfin.
    """
    client = client or qbittorrent()
    kind = "series_direct" if direct_path else "series"
    # Удалённый вручную дубль не должен возвращаться на каждом опросе: у него
    # может быть больше сидов, и он снова выигрывает у меньшего сборника.
    recent_cancelled = {
        row.torrent_name
        for row in db.scalars(
            select(PackDownload).where(
                PackDownload.tmdb_id == title.tmdb_id,
                PackDownload.status == "cancelled",
                PackDownload.updated_at >= utcnow() - timedelta(days=7),
            )
        )
    }
    blocked: dict[str, str] = {}
    for option in options:
        if str(option.get("title") or "")[:300] in recent_cancelled:
            log.info("series pack skipped (cancelled earlier): %s", option.get("title"))
            continue
        torrent = _begin_torrent(client, option, blocked, save_path=direct_path)
        if torrent is None:
            continue
        torrent_hash = str(torrent.get("hash") or "").lower()
        files = client.files(torrent_hash)
        video = [
            int(item["index"])
            for item in files
            if int(item.get("index") or 0) >= 0
            and _is_video(str(item.get("name") or ""))
            and not _PACK_JUNK.search(str(item.get("name") or ""))
        ]
        if not video:
            client.remove(torrent_hash, delete_files=True)
            continue
        client.set_file_priorities(torrent_hash, video)
        client.start(torrent_hash)
        db.add(
            PackDownload(
                request_id=request.id if request is not None else None,
                title_id=title.id,
                tmdb_id=title.tmdb_id,
                torrent_hash=torrent_hash,
                torrent_name=option["title"][:300],
                indexer=str(option.get("indexer") or "")[:100],
                kind=kind,
                file_index=0,
                file_path=direct_path or "",
                status="downloading",
            )
        )
        db.commit()
        log.info("series pack started: %s → %s", title.title, option["title"])
        return True
    if blocked:
        _mark(
            db,
            request,
            title,
            status="blocked",
            error=_blocked_message(blocked),
            kind=kind,
        )
        _notify_blocked(db, title, blocked)
    return False


def _consider_series(
    db: Session,
    title: Title,
    *,
    client: Any,
    request: MediaRequest | None = None,
) -> bool:
    """Пак-путь для сериалов: только когда Sonarr не качает и есть серии без файлов."""
    if title.media_type != "tv":
        return False
    if not client.enabled:
        return False
    if request is not None:
        latest = _latest(db, request.id)
    else:
        latest = db.scalar(
            select(PackDownload)
            .where(PackDownload.title_id == title.id, PackDownload.kind == "series")
            .order_by(PackDownload.created_at.desc())
            .limit(1)
        )
    if latest is not None:
        if latest.status in ACTIVE or latest.status in ("imported", "manual"):
            return False
        age = (utcnow() - latest.updated_at).total_seconds()
        if latest.status == "empty" and age < RETRY_AFTER:
            return False
        if latest.status == "failed" and age < FAILED_RETRY_AFTER:
            return False
        if latest.status == "blocked" and age < BLOCKED_RETRY_AFTER:
            return False
    son = sonarr()
    if not son.enabled:
        return False
    series_id = son.find_by_tmdb(title.tmdb_id)
    if not series_id:
        return False
    try:
        episodes = son.episodes(series_id)
    except Exception:
        log.warning("sonarr episodes failed for %s", title.title, exc_info=True)
        return False
    missing = [
        item for item in episodes if item.get("monitored") and not item.get("hasFile")
    ]
    if not missing:
        return False
    missing_seasons = {
        int(item.get("seasonNumber") or 0)
        for item in missing
        if int(item.get("seasonNumber") or 0) > 0
    }
    missing_episodes: dict[int, set[int]] = {}
    for item in missing:
        season = int(item.get("seasonNumber") or 0)
        number = int(item.get("episodeNumber") or 0)
        if season > 0 and number > 0:
            missing_episodes.setdefault(season, set()).add(number)
    try:
        queue = son.queue()
    except Exception:
        queue = []
    if any(int(item.get("seriesId") or 0) == series_id for item in queue):
        # Sonarr уже качает поселзонные релизы — второй путь не нужен
        return False
    quality = (request.quality if request is not None else None) or "1080p"
    try:
        options = series_candidates(
            title,
            quality=quality,
            missing_seasons=missing_seasons,
            missing_episodes=missing_episodes,
        )
    except Exception:
        log.warning("series pack search failed for %s", title.title, exc_info=True)
        return False
    if not options:
        db.add(
            PackDownload(
                request_id=request.id if request is not None else None,
                title_id=title.id,
                tmdb_id=title.tmdb_id,
                torrent_hash="",
                kind="series",
                status="empty",
            )
        )
        db.commit()
        return False
    return start_series(
        db, request, title, options, client=client
    )


def _significant_words(text: str) -> list[str]:
    words = [word for word in _words(text) if len(word) >= 3 and word not in _STOP_WORDS]
    return list(dict.fromkeys(word for word in words if word.isascii()))


def _title_groups(title: Title) -> list[list[str]]:
    """Названия для сверки с файлом: полное и часть после двоеточия.

    В трилогии файлы часто называют без общего префикса —
    «The.Fellowship.of.the.Ring.2001», поэтому части после «:» тоже годятся.
    """
    groups: list[list[str]] = []
    for name in (title.original_title, title.title):
        text = str(name or "")
        if not text:
            continue
        parts = [text]
        for separator in (":", " - "):
            if separator in text:
                parts.append(text.split(separator, 1)[1])
        for index, part in enumerate(parts):
            words = _significant_words(part)
            if not words:
                continue
            # одно слово имеет смысл только в полном названии
            if index > 0 and len(words) < 2:
                continue
            groups.append(words)
    return groups


def pick_file(
    files: list[dict[str, Any]], title: Title, *, single: bool = False
) -> tuple[int, str] | None:
    """Файл нужного фильма: название + год, иначе релиз не годится.

    В трилогии рядом лежат «Fellowship…2001», «Two.Towers…2002» и
    «Return.of.the.King…2003». Совпадение должно покрывать большую часть
    названия, а год обязан быть в имени файла — иначе пак пропускаем.

    Для одиночного релиза имя файла может быть без года и без полного
    названия: если видеофайл ровно один, берём его; если несколько —
    сначала пробуем сопоставить название, иначе самый большой.
    """
    videos = [
        item for item in files if _is_video(str(item.get("name") or ""))
    ]
    if not videos:
        return None
    if single and len(videos) == 1:
        item = videos[0]
        return int(item.get("index") or 0), str(item.get("name") or "")

    groups = _title_groups(title)
    year = str(title.year or "")
    best: tuple[tuple[float, int], int, str] | None = None
    if groups:
        for item in videos:
            name = str(item.get("name") or "")
            file_words = set(_words(name))
            if year and year not in file_words:
                continue
            ratio = max(
                sum(1 for word in words if word in file_words) / len(words)
                for words in groups
            )
            if ratio < 0.7:
                continue
            score = (ratio, int(item.get("size") or 0))
            if best is None or score > best[0]:
                best = (score, int(item.get("index") or 0), name)
    if best is not None:
        return best[1], best[2]
    if single:
        item = max(videos, key=lambda row: int(row.get("size") or 0))
        return int(item.get("index") or 0), str(item.get("name") or "")
    return None


def _wait_torrent(
    client: Any,
    before: set[str],
    name: str,
    *,
    torrent_hash: str | None = None,
    timeout: float = 30.0,
) -> dict[str, Any] | None:
    """Дождаться появления добавленного торрента в qBittorrent.

    qBittorrent 5.x возвращает хеш в `added_torrent_ids`, и проверять надо
    именно его: имя внутри .torrent («Breaking Bad_ [tahiy]») не совпадает с
    названием раздачи, из-за чего пак считался недобавленным, хотя торрент
    уже стоял в очереди. Поиск по имени оставлен резервом для старых версий.
    """
    key = str(torrent_hash or "").strip().lower()
    if key:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            torrent = client.torrents().get(key)
            if torrent is not None:
                return torrent
            time.sleep(1)
        return None
    wanted = " ".join(_words(name))
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        torrents = client.torrents()
        fresh = [
            torrent for torrent_hash, torrent in torrents.items() if torrent_hash not in before
        ]
        for torrent in fresh:
            if " ".join(_words(str(torrent.get("name") or ""))) == wanted:
                return torrent
        # fresh[0] возвращать нельзя: рядом мог появиться чужой торрент
        # (Radarr добавил свой), и пак «усыновлял» его.
        time.sleep(1)
    # метаданные могли прийти позже — ищем по названию среди всех торрентов
    for torrent in client.torrents().values():
        if " ".join(_words(str(torrent.get("name") or ""))) == wanted:
            return torrent
    return None


def _block_key(indexer: str) -> str:
    return make_key("packs", "indexer-block", str(indexer).casefold())


def _indexer_block(indexer: str) -> str | None:
    """Причина, по которой индексатор на паузе, или None."""
    if not indexer:
        return None
    value = cache.get(_block_key(indexer))
    return value if isinstance(value, str) and value else None


def _block_indexer(indexer: str, reason: str) -> None:
    if not indexer:
        return
    cache.set("packs", _block_key(indexer), reason[:200], INDEXER_BLOCK_TTL)
    log.warning(
        "indexer paused for %s h: %s — %s",
        INDEXER_BLOCK_TTL // 3600,
        indexer,
        reason[:200],
    )


def _torrent_notice(body: bytes) -> str | None:
    text = body.decode("utf-8", "ignore")
    found = TORRENT_NOTICE_RE.search(text)
    return found.group(0)[:160] if found else None


def _fetch_torrent(option: dict[str, Any]) -> tuple[bytes | None, str | None]:
    """Скачать .torrent самим: (содержимое, причина отказа).

    Ссылку отдаём qBittorrent только если проверить не смогли: магнит или
    сетевую ошибку — он скачает сам. Иначе видим ответ трекера сами и не
    тратим дневной лимит дважды (проверка + скачивание qBittorrent'ом).
    """
    url = str(option.get("download_url") or "")
    if not url.startswith("http"):
        return None, None
    status, body = get_http().probe(
        "prowlarr", url, timeout=20, max_bytes=TORRENT_MAX_BYTES
    )
    if status == 0:
        return None, None
    if body[:1] == b"d" and b"8:announce" in body[:8192]:
        return body, None
    notice = _torrent_notice(body)
    if notice:
        return None, notice
    # Не торрент, но и явного текста трекера нет (страница логина, редирект):
    # не блокируем индексатор, пусть пробует qBittorrent — иначе ложные
    # отказы на ровном месте.
    log.debug("torrent link is not a torrent (%s): %s", status, url)
    return None, None


def _existing_torrent(client: Any, name: str) -> dict[str, Any] | None:
    """Уже добавленный торрент с тем же названием (появился позже таймаута)."""
    wanted = " ".join(_words(name))
    if not wanted:
        return None
    try:
        torrents = client.torrents()
    except Exception:
        return None
    for torrent in torrents.values():
        if " ".join(_words(str(torrent.get("name") or ""))) == wanted:
            return torrent
    return None


def _begin_torrent(
    client: Any,
    option: dict[str, Any],
    blocked: dict[str, str],
    *,
    save_path: str | None = None,
) -> dict[str, Any] | None:
    """Добавить торрент выбранного релиза — существующий или новый."""
    indexer = str(option.get("indexer") or "")
    reason = _indexer_block(indexer)
    if reason:
        blocked[indexer] = reason
        log.info("pack skipped (indexer paused): %s — %s", indexer, reason)
        return None
    existing = _existing_torrent(client, str(option.get("title") or ""))
    if existing is not None:
        log.info("pack torrent already in client: %s", option.get("title"))
        return existing
    content, problem = _fetch_torrent(option)
    if problem:
        _block_indexer(indexer, problem)
        blocked[indexer] = problem
        log.warning("pack download link rejected: %s — %s", indexer, problem)
        return None
    before = set(client.torrents())
    extra = {"save_path": save_path} if save_path else {}
    try:
        if content:
            added_hash = client.add_bytes(
                content,
                f"{str(option.get('title') or 'release')[:80]}.torrent",
                paused=True,
                category=PACK_CATEGORY,
                **extra,
            )
        else:
            added_hash = client.add(
                option["download_url"],
                paused=True,
                category=PACK_CATEGORY,
                **extra,
            )
    except Exception:
        log.warning(
            "pack add failed: %s | %s",
            option.get("title"),
            option.get("download_url"),
            exc_info=True,
        )
        return None
    torrent = _wait_torrent(
        client, before, str(option.get("title") or ""), torrent_hash=added_hash
    )
    if torrent is None:
        log.warning("pack torrent did not appear: %s", option.get("title"))
        # торрент добавлен, но не нашёлся по имени: если оставить его в
        # клиенте, следующий захват Radarr упрётся в дубликат (409)
        if added_hash:
            try:
                client.remove(added_hash, delete_files=True)
            except Exception:
                log.warning("pack torrent cleanup failed", exc_info=True)
    return torrent


def _blocked_message(blocked: dict[str, str]) -> str:
    return "; ".join(f"{name}: {reason}" for name, reason in blocked.items())[:300]


def _notify_blocked(db: Session, title: Title, blocked: dict[str, str]) -> None:
    """Предупредить, что трекер не отдал торрент (лимит, рейтинг)."""
    reason = _blocked_message(blocked)[:200]
    notify.send(
        db,
        user_id=get_settings().default_user_id,
        kind="download_error",
        text=f"⏳ Не удалось начать загрузку: {title.title} — {reason}"[:300],
        payload={
            "tmdb_id": title.tmdb_id,
            "media_type": "tv" if title.media_type == "tv" else "movie",
        },
    )


def start(
    db: Session,
    request: MediaRequest,
    title: Title,
    options: list[dict[str, Any]],
    *,
    client: Any | None = None,
    single: bool = False,
    kind: str = "pack",
) -> bool:
    """Добавить торрент в qBittorrent и оставить только файл фильма."""
    client = client or qbittorrent()
    blocked: dict[str, str] = {}
    for option in options:
        torrent = _begin_torrent(client, option, blocked)
        if torrent is None:
            continue
        torrent_hash = str(torrent.get("hash") or "").lower()
        files = client.files(torrent_hash)
        picked = pick_file(files, title, single=single)
        if picked is None:
            client.remove(torrent_hash, delete_files=True)
            continue
        index, path = picked
        reason = _pack_file_reject(files, path, request.quality, title.runtime)
        if reason:
            log.warning(
                "pack rejected: %s | %s | %s",
                reason,
                option.get("title"),
                path,
            )
            client.remove(torrent_hash, delete_files=True)
            continue
        client.set_file_priorities(torrent_hash, [index])
        client.start(torrent_hash)
        db.add(
            PackDownload(
                request_id=request.id,
                title_id=title.id,
                tmdb_id=title.tmdb_id,
                torrent_hash=torrent_hash,
                torrent_name=option["title"][:300],
                indexer=str(option.get("indexer") or "")[:100],
                kind=kind,
                file_index=index,
                file_path=path[:500],
                status="downloading",
            )
        )
        db.commit()
        log.info(
            "pack download started: %s → %s (%s)",
            title.title,
            path,
            option["title"],
        )
        return True

    if blocked:
        # не «файл не найден»: трекер не отдал торрент (лимит/рейтинг).
        # Повторим через 6 часов, а пока идём по другим индексаторам.
        _mark(db, request, title, status="blocked", error=_blocked_message(blocked), kind=kind)
        _notify_blocked(db, title, blocked)
        return False
    db.add(
        PackDownload(
            request_id=request.id,
            title_id=title.id,
            tmdb_id=title.tmdb_id,
            torrent_hash="",
            kind=kind,
            status="failed",
            error="файл фильма не найден",
        )
    )
    db.commit()
    return False


def _mark(
    db: Session,
    request: MediaRequest | None,
    title: Title,
    *,
    status: str,
    error: str | None = None,
    kind: str = "pack",
) -> None:
    db.add(
        PackDownload(
            request_id=request.id if request is not None else None,
            title_id=title.id,
            tmdb_id=title.tmdb_id,
            torrent_hash="",
            kind=kind,
            status=status,
            error=(error or "")[:300] or None,
        )
    )
    db.commit()


def _in_queue(arr: Any, movie_id: int) -> bool:
    try:
        records = arr.queue()
    except Exception:
        return False
    for record in records:
        if int(record.get("movieId") or 0) == int(movie_id):
            return True
        if int((record.get("movie") or {}).get("id") or 0) == int(movie_id):
            return True
    return False


def _latest(db: Session, request_id: str) -> PackDownload | None:
    return db.scalar(
        select(PackDownload)
        .where(PackDownload.request_id == request_id)
        .order_by(PackDownload.created_at.desc())
        .limit(1)
    )


def _cleanup_orphans(db: Session, client: Any) -> None:
    """Убрать торренты паков, которые не ведутся ни одной записью.

    Такой торрент появляется, если qBittorrent не успел показать его за
    время ожидания (или CinePick упал между add и сохранением) — иначе он
    качает весь пак целиком.
    """
    known = {
        row.torrent_hash
        for row in db.scalars(
            select(PackDownload).where(PackDownload.status.in_(ACTIVE + ("manual",)))
        ).all()
    }
    for torrent_hash, torrent in client.torrents().items():
        if str(torrent.get("category") or "") != PACK_CATEGORY:
            continue
        if torrent_hash in known:
            continue
        try:
            client.remove(torrent_hash, delete_files=True)
        except Exception:
            log.warning("orphan pack cleanup failed", exc_info=True)


def _consider(
    db: Session,
    request: MediaRequest,
    title: Title,
    *,
    client: Any,
    arr: Any,
    preferred: dict[str, Any] | list[dict[str, Any]] | None = None,
    force: bool = False,
    single: bool = False,
) -> bool:
    kind = "manual" if single else "pack"
    if request.target != "radarr" or title.media_type != "movie":
        return False
    latest = _latest(db, request.id)
    if latest is not None:
        if latest.status in ACTIVE:
            return False
        # force — ручная проверка/перезапуск: файл мог быть удалён как
        # ниже профиля, и старая запись «imported» не должна блокировать
        if latest.status == "imported" and not force:
            return False
        age = (utcnow() - latest.updated_at).total_seconds()
        if not force:
            if latest.status == "empty" and age < RETRY_AFTER:
                return False
            if latest.status == "failed" and age < FAILED_RETRY_AFTER:
                return False
            if latest.status == "blocked" and age < BLOCKED_RETRY_AFTER:
                return False
    try:
        info = arr.movie_info(title.tmdb_id)
    except Exception:
        log.warning("radarr movie info failed for %s", title.title)
        return False
    if not info or info.get("hasFile"):
        return False
    movie_id = int(info.get("id") or 0)
    if movie_id and _in_queue(arr, movie_id):
        # Radarr уже качает одиночный релиз — второй путь не нужен
        return False

    options: list[dict[str, Any]] = []
    if preferred is not None:
        options = list(preferred) if isinstance(preferred, list) else [preferred]
    else:
        try:
            options = candidates(title, quality=request.quality or "1080p")
        except Exception:
            log.warning("pack search failed for %s", title.title, exc_info=True)
            return False
        if not options:
            _mark(db, request, title, status="empty", error="паков не найдено", kind=kind)
            return False
    if single and movie_id:
        try:
            # Radarr не должен искать параллельно, пока CinePick проверяет файлы
            arr.set_monitored(movie_id, False)
        except Exception:
            log.warning("radarr unmonitor failed for %s", title.title, exc_info=True)
    started = False
    try:
        started = start(
            db, request, title, options, client=client, single=single, kind=kind
        )
    except Exception:
        if single and movie_id:
            try:
                arr.set_monitored(movie_id, True)
            except Exception:
                log.warning("radarr re-monitor failed for %s", title.title, exc_info=True)
        raise
    if not started and single and movie_id:
        try:
            arr.set_monitored(movie_id, True)
        except Exception:
            log.warning("radarr re-monitor failed for %s", title.title, exc_info=True)
    return started


def consider_request(
    request_id: str,
    *,
    preferred: dict[str, Any] | list[dict[str, Any]] | None = None,
    force: bool = False,
    single: bool = False,
) -> bool:
    """Точечная проверка пака/ручного релиза: из job или по хиту preflight."""
    settings = get_settings()
    if settings.is_mock:
        return False
    client = qbittorrent()
    arr = radarr()
    if not client.enabled or not arr.enabled:
        return False
    with session_scope() as db:
        request = db.get(MediaRequest, request_id)
        if request is None:
            return False
        title = db.get(Title, request.title_id)
        if title is None:
            return False
        return _consider(
            db,
            request,
            title,
            client=client,
            arr=arr,
            preferred=preferred,
            force=force,
            single=single,
        )


def consider_due() -> int:
    """Проверить заявки без одиночного релиза и начать загрузку из пака.

    За проход смотрим не больше MAX_CONSIDER_PER_PASS тайтлов и идём по
    кругу: поиск в Prowlarr уходит в rtproxy, который обрабатывает запросы
    последовательно (13–30 с), поэтому большая пачка ставила очередь длиннее,
    чем Prowlarr готов ждать.
    """
    global _consider_cursor
    settings = get_settings()
    if settings.is_mock:
        return 0
    client = qbittorrent()
    arr = radarr()
    if not client.enabled:
        return 0
    started = 0
    now = utcnow()
    with session_scope() as db:
        _cleanup_orphans(db, client)
        targets: list[tuple[str, Any]] = []
        if arr.enabled:
            for request in db.scalars(
                select(MediaRequest).where(
                    MediaRequest.target == "radarr",
                    MediaRequest.status.in_(("requested", "searching")),
                    MediaRequest.created_at <= now - timedelta(seconds=CONSIDER_AFTER),
                )
            ).all():
                targets.append(("movie", request))
        for request in db.scalars(
            select(MediaRequest).where(
                MediaRequest.target == "sonarr",
                MediaRequest.status.in_(("requested", "searching")),
                MediaRequest.created_at <= now - timedelta(seconds=CONSIDER_AFTER),
            )
        ).all():
            targets.append(("series", request))
        for follow in db.scalars(
            select(SeriesFollow).where(
                SeriesFollow.follow.is_(True),
                SeriesFollow.sonarr_id.isnot(None),
            )
        ).all():
            targets.append(("follow", follow))
        if not targets:
            return 0
        start = _consider_cursor % len(targets)
        considered = 0
        for kind, item in targets[start:] + targets[:start]:
            if considered >= MAX_CONSIDER_PER_PASS:
                break
            considered += 1
            if kind == "movie":
                title = db.get(Title, item.title_id)
                if title is None:
                    continue
                if _consider(db, item, title, client=client, arr=arr):
                    started += 1
            elif kind == "series":
                title = db.get(Title, item.title_id)
                if title is None:
                    continue
                if _consider_series(db, title, client=client, request=item):
                    started += 1
            else:
                title = db.scalar(
                    select(Title).where(
                        Title.tmdb_id == item.tmdb_id, Title.media_type == "tv"
                    )
                )
                if title is None:
                    continue
                if _consider_series(db, title, client=client):
                    started += 1
        _consider_cursor = (start + considered) % len(targets)
    if started:
        log.info("pack downloads started: %s", started)
    return started


def _folder(torrent: dict[str, Any], client: Any) -> str:
    content = str(torrent.get("content_path") or "").rstrip("/")
    save_path = str(torrent.get("save_path") or "").rstrip("/")
    if _is_video(content):
        return content.rsplit("/", 1)[0]
    return content or save_path


def _restore_monitoring(arr: Any, row: PackDownload) -> None:
    if row.kind != "manual" or arr is None:
        return
    try:
        info = arr.movie_info(row.tmdb_id)
        movie_id = int((info or {}).get("id") or 0)
        if movie_id:
            arr.set_monitored(movie_id, True)
    except Exception:
        log.warning("radarr re-monitor failed for %s", row.tmdb_id, exc_info=True)


def _fail(
    db: Session,
    row: PackDownload,
    message: str,
    *,
    client: Any | None = None,
    remove: bool = False,
    arr: Any | None = None,
    keep_files: bool = False,
) -> int:
    # keep_files — раздача уже скачана, но импорт не удался: файлы не трогаем,
    # статус manual, чтобы разобрать руками. Такие строки не опрашиваются
    # в poll и не чистятся как осиротевшие.
    row.status = "manual" if keep_files else "failed"
    row.error = message[:300]
    row.updated_at = utcnow()
    db.commit()
    log.warning("pack download failed: %s — %s", row.torrent_name, message)
    if remove and client is not None and row.torrent_hash:
        try:
            client.remove(row.torrent_hash, delete_files=True)
        except Exception:
            log.warning("pack torrent cleanup failed", exc_info=True)
    if row.kind == "manual":
        _restore_monitoring(arr, row)
    title = db.get(Title, row.title_id)
    if title is not None:
        if keep_files:
            text = f"⚠️ Скачано, но не импортировано: {title.title} — нужен ручной импорт"
        else:
            prefix = "взять фильм из пака" if row.kind == "pack" else "проверить релиз"
            text = f"⚠️ Не удалось {prefix}: {title.title}"
        notify.send(
            db,
            user_id=get_settings().default_user_id,
            kind="download_error",
            text=text,
            payload={
                "tmdb_id": row.tmdb_id,
                "media_type": "tv" if row.kind == "series" else "movie",
            },
        )
    return 1


def _done(db: Session, row: PackDownload, client: Any, arr: Any | None = None) -> int:
    row.status = "imported"
    row.error = None
    row.updated_at = utcnow()
    db.commit()
    if row.kind == "manual":
        _restore_monitoring(arr, row)
    if row.torrent_hash:
        try:
            client.remove(row.torrent_hash, delete_files=True)
        except Exception:
            log.warning("pack torrent cleanup failed", exc_info=True)
    cache.invalidate_service("radarr")
    if row.request_id:
        cache.delete(make_key("status", "request", row.request_id))
    try:
        jellyfin().refresh_library()
        cache.invalidate_service("jellyfin")
    except Exception:
        log.warning("jellyfin refresh failed after pack import", exc_info=True)
    title = db.get(Title, row.title_id)
    name = title.title if title is not None else row.torrent_name
    text = f"✅ Добавлено в медиатеку: {name}"
    if row.file_path:
        file_name = str(row.file_path).replace("\\", "/").rsplit("/", 1)[-1]
        text = f"{text}\n{file_name}"
    notify.send(
        db,
        user_id=get_settings().default_user_id,
        kind="download_done",
        text=text,
        payload={"tmdb_id": row.tmdb_id, "media_type": "movie"},
    )
    return 1


def _unknown_languages(languages: Any) -> bool:
    """Пусто или только Language.Unknown — то, что не жалко заменить."""
    items = [language for language in languages or [] if isinstance(language, dict)]
    return not items or all(
        str(language.get("name") or "").strip().lower() == "unknown"
        for language in items
    )


def _import_languages(chosen: dict[str, Any], info: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Языки файла для ManualImport.

    Раньше фильм/сериал задавался в GET и Radarr/Sonarr при неизвестном языке
    подставлял оригинальный язык (Radarr: AggregateLanguage берёт
    Movie.OriginalLanguage как значение по умолчанию). Теперь фильм задаётся
    только в POST, поэтому подстановку делаем сами — иначе файл
    импортируется с Language.Unknown.
    """
    languages = [
        language for language in chosen.get("languages") or [] if isinstance(language, dict)
    ]
    if _unknown_languages(languages):
        original = (info or {}).get("originalLanguage") or {}
        if original.get("id") is not None:
            return [original]
    return languages


def _import(db: Session, row: PackDownload, torrent: dict[str, Any], client: Any, arr: Any) -> int:
    info = arr.movie_info(row.tmdb_id)
    if info and info.get("hasFile"):
        return _done(db, row, client, arr=arr)
    movie_id = int((info or {}).get("id") or 0)
    if not movie_id:
        return _fail(db, row, "фильма нет в Radarr", client=client, arr=arr)
    folder = _folder(torrent, client)
    if not folder:
        return _fail(db, row, "не нашёл папку загрузки", client=client, arr=arr)
    items = arr.manual_import_candidates(folder, movie_id)
    target = str(row.file_path or "").replace("\\", "/").rsplit("/", 1)[-1]
    chosen = None
    for item in items:
        path = str(item.get("path") or "").replace("\\", "/")
        if target and path.endswith(target):
            chosen = item
            break
    if chosen is None and len(items) == 1:
        chosen = items[0]
    if chosen is None:
        row.attempts += 1
        if row.attempts >= MAX_IMPORT_ATTEMPTS:
            return _fail(db, row, "Radarr не увидел файл", client=client, remove=True, arr=arr)
        row.updated_at = utcnow()
        db.commit()
        return 0
    quality = chosen.get("quality")
    name = _quality_name(quality)
    # Radarr без тегов в имени ставит низкое качество крупному файлу. Если
    # размер это опровергает, импортируем с высотой из размера: иначе Radarr
    # сочтёт файл ниже cutoff и снова начнёт искать релиз.
    if 0 < quality_resolution(name) < 1080:
        record = {"movie": info or {}, "movieId": movie_id, "quality": quality}
        replacement = _guessed_quality_replacement(arr, record, chosen, name)
        if replacement is not None:
            quality = replacement
            log.warning(
                "pack import: %s — качество %s не сходится с размером, импортирую как %s",
                chosen.get("path"),
                name,
                str((replacement.get("quality") or {}).get("name")),
            )
    arr.manual_import(
        [
            {
                "path": chosen.get("path"),
                "movieId": movie_id,
                "quality": quality,
                "languages": _import_languages(chosen, info),
                "releaseGroup": chosen.get("releaseGroup"),
            }
        ]
    )
    row.status = "importing"
    row.attempts += 1
    row.updated_at = utcnow()
    db.commit()
    log.info("pack manual import queued: %s", row.file_path)
    return 1


def _series_id_for_row(db: Session, row: PackDownload, son: Any) -> int | None:
    """id сериала в Sonarr: по TMDb, сохранённой подписке или TVDB ID."""
    series_id = son.find_by_tmdb(row.tmdb_id)
    if series_id:
        return int(series_id)
    follow = db.scalar(
        select(SeriesFollow)
        .where(
            SeriesFollow.tmdb_id == row.tmdb_id,
            SeriesFollow.sonarr_id.isnot(None),
        )
        .limit(1)
    )
    if follow and follow.sonarr_id:
        return int(follow.sonarr_id)
    title = db.get(Title, row.title_id)
    if title is not None and title.tvdb_id:
        try:
            found = son.find_by_tvdb(int(title.tvdb_id))
        except Exception:
            found = None
        if isinstance(found, dict) and found.get("id"):
            return int(found["id"])
    return None


def _done_series_direct(db: Session, row: PackDownload, client: Any) -> int:
    row.status = "imported"
    row.error = None
    row.updated_at = utcnow()
    db.commit()
    if row.torrent_hash:
        try:
            # файлы уже лежат в папке медиатеки — удаляем только торрент
            client.remove(row.torrent_hash, delete_files=False)
        except Exception:
            log.warning("direct series torrent cleanup failed", exc_info=True)
    cache.invalidate_service("jellyfin")
    try:
        jellyfin().refresh_library()
        cache.invalidate_service("jellyfin")
    except Exception:
        log.warning("jellyfin refresh failed after direct series import", exc_info=True)
    title = db.get(Title, row.title_id)
    name = title.title if title is not None else row.torrent_name
    notify.send(
        db,
        user_id=get_settings().default_user_id,
        kind="download_done",
        text=f"✅ Добавлено в медиатеку: {name}",
        payload={"tmdb_id": row.tmdb_id, "media_type": "tv"},
    )
    return 1


def _advance_series_direct(db: Session, row: PackDownload, client: Any) -> int:
    """Сериал без Sonarr: qBittorrent качает сразу в папку медиатеки."""
    torrent = client.torrent(row.torrent_hash)
    if torrent is None:
        return _fail(db, row, "торрент пропал из qBittorrent", client=client)
    progress = float(torrent.get("progress") or 0)
    state = str(torrent.get("state") or "")
    if progress < 0.999 and state not in COMPLETE_STATES:
        return 0
    return _done_series_direct(db, row, client)


def _advance_series(db: Session, row: PackDownload, client: Any) -> int:
    """Прогресс сериального сборника: скачали → ManualImport в Sonarr."""
    son = sonarr()
    if not son.enabled:
        return 0
    series_id = _series_id_for_row(db, row, son)
    if row.status == "importing":
        if not series_id:
            return _fail(db, row, "сериала нет в Sonarr", client=client, remove=True)
        # Импорт в Sonarr идёт командой ManualImport: дожидаемся её
        # завершения, иначе первая же импортированная серия закроет пак и
        # остальные файлы будут удалены вместе с торрентом.
        command_id = int(row.file_index or 0)
        if command_id:
            try:
                command = son.command_status(command_id)
            except Exception:
                command = {}
            state = str(command.get("status") or "").lower()
            if state in ("queued", "started"):
                return 0
            if state == "completed":
                result = str(command.get("result") or "").lower()
                if result in ("", "successful"):
                    try:
                        episodes = son.episodes(series_id)
                    except Exception:
                        return 0
                    if any(item.get("hasFile") for item in episodes):
                        return _done_series(db, row, client)
            row.file_index = None
            db.commit()
        try:
            episodes = son.episodes(series_id)
        except Exception:
            return 0
        if any(item.get("hasFile") for item in episodes):
            return _done_series(db, row, client)
        if row.attempts >= MAX_IMPORT_ATTEMPTS:
            waited = (utcnow() - row.updated_at).total_seconds()
            if waited < IMPORT_WAIT:
                return 0
            return _fail(db, row, "Sonarr не импортировал файлы", client=client, keep_files=True)
        return _import_series(db, row, client, son, series_id)

    torrent = client.torrent(row.torrent_hash)
    if torrent is None:
        return _fail(db, row, "торрент пропал из qBittorrent")
    progress = float(torrent.get("progress") or 0)
    state = str(torrent.get("state") or "")
    if progress < 0.999 and state not in COMPLETE_STATES:
        return 0
    row.status = "importing"
    row.updated_at = utcnow()
    db.commit()
    return _import_series(db, row, client, son, series_id)


def _file_episode_number(name: str) -> int | None:
    """Номер серии из имени файла без SxxEyy: «Show 2 - 03 [WEB-DL].mkv» → 3."""
    stem = str(name or "").rsplit("/", 1)[-1].rsplit(".", 1)[0]
    stem = re.sub(
        r"(?i)\b(?:2160p|1080p|1080i|720p|576p|480p|4k|uhd|web-?dl|webrip|web|"
        r"bdrip|brrip|bluray|blu-ray|hdtv|dvdrip|remux|hevc|avc|x264|x265|h\.?264|"
        r"h\.?265|aac|ac3|dts|ddp?|atmos|proper|repack|rus|eng|jap|sub|dub|"
        r"\d+x[a-z]+)\b",
        " ",
        stem,
    )
    # «22 - The Declaration... - 24 Karat Kat»: номер серии — ведущий, а не
    # число из названия сегмента.
    leading = re.match(r"^\s*(\d{1,3})(?=\s|[-–—.)])", stem)
    if leading:
        number = int(leading.group(1))
        if 0 < number <= 999:
            return number
    numbers = [
        int(raw)
        for raw in re.findall(r"(?<!\d)(\d{1,3})(?!\d)", stem)
        if 0 < int(raw) <= 999
    ]
    return numbers[-1] if numbers else None


def _title_key(value: Any) -> str:
    text = str(value or "").casefold().replace("&", " and ")
    text = re.sub(r"[^\w\s]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _episode_pairs_by_titles(
    name: str, episodes: list[dict[str, Any]]
) -> set[tuple[int, int]]:
    """Серии по названиям сегментов в имени файла.

    Встречаются сборники, где файл назван не S02E25, а
    «22 - The Declaration of Independunce - Kitty Hawked - 24 Karat Kat.mkv»:
    один файл содержит несколько серий подряд. Сопоставляем названия
    сегментов с названиями серий из Sonarr.
    """
    stem = str(name or "").rsplit("/", 1)[-1].rsplit(".", 1)[0]
    segments = re.split(r"\s+[-–—]\s+", stem)
    if len(segments) < 2:
        return set()
    by_title: dict[str, list[tuple[int, int]]] = {}
    for episode in episodes:
        season = int(episode.get("seasonNumber") or 0)
        number = int(episode.get("episodeNumber") or 0)
        key = _title_key(episode.get("title"))
        if season <= 0 or number <= 0 or not key:
            continue
        by_title.setdefault(key, []).append((season, number))
    pairs: set[tuple[int, int]] = set()
    for segment in segments:
        found = by_title.get(_title_key(segment)) or []
        if len(found) == 1:
            pairs.add(found[0])
    return pairs


def _files_without_sonarr(
    row: PackDownload,
    folder: str,
    client: Any,
    son: Any,
    series_id: int,
    scanned_items: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Собрать файлы самим, если Sonarr не узнал сериал по имени папки/файла.

    Русские названия папок Sonarr не сопоставляет («Unknown Series»), и
    Manual Import отдаёт пустой список. Сезон берём из названия раздачи,
    серию — из имени файла; качество и языки подтягивает Sonarr по папке.
    """
    try:
        episodes = son.episodes(series_id)
    except Exception:
        return []
    wanted: dict[tuple[int, int], int] = {}
    for episode in episodes:
        season = int(episode.get("seasonNumber") or 0)
        number = int(episode.get("episodeNumber") or 0)
        if season <= 0 or number <= 0 or episode.get("hasFile"):
            continue
        wanted[(season, number)] = int(episode.get("id") or 0)
    if not wanted:
        return []
    try:
        names = [str(item.get("name") or "") for item in client.files(row.torrent_hash)]
    except Exception:
        return []
    if scanned_items is None:
        try:
            scanned_items = son.manual_import_candidates(folder, series_id)
        except Exception:
            scanned_items = []
    scanned = {str(item.get("path") or ""): item for item in scanned_items}
    # Sonarr отдаёт настоящие пути — берём из них, а не склеиваем вслепую:
    # content_path и имена файлов в qBittorrent сочетаются по-разному (папка
    # пака попадает то в путь, то в имя), и склейка давала «File doesn't exist».
    by_name: dict[str, str] = {}
    for item in scanned_items:
        candidate = str(item.get("path") or "")
        base = candidate.rsplit("/", 1)[-1]
        if base and base not in by_name:
            by_name[base] = candidate
    seasons = _release_seasons(row.torrent_name) or set()
    single_season = next(iter(seasons)) if len(seasons) == 1 else None
    if single_season is None and not seasons:
        # Маркера сезона нет («Ну, погоди!E1-16»): если у сериала в Sonarr
        # ровно один обычный сезон, нумерованные файлы относим к нему.
        regular = {season for season, _ in wanted if season > 0}
        if len(regular) == 1:
            single_season = next(iter(regular))
    series_info: dict[str, Any] | None = None
    files: list[dict[str, Any]] = []
    for name in names:
        if not _is_video(name):
            continue
        pairs = _release_episodes(name)
        if not pairs:
            # Файлы вида «22 - Title - Title - Title.mkv»: один файл = несколько
            # серий, сезон и номера берём по названиям сегментов.
            pairs = _episode_pairs_by_titles(name, episodes)
        if not pairs and single_season is not None:
            number = _file_episode_number(name)
            if number:
                pairs = {(single_season, number)}
        if not pairs:
            continue
        episode_ids = [wanted[pair] for pair in sorted(pairs) if pair in wanted]
        if not episode_ids:
            continue
        base = name.rsplit("/", 1)[-1]
        path = by_name.get(base) or f"{folder.rstrip('/')}/{name}"
        source = scanned.get(path) or {}
        if series_info is None and _unknown_languages(source.get("languages")):
            try:
                series_info = son.series_detail(series_id) or {}
            except Exception:
                series_info = {}
        files.append(
            {
                "path": path,
                "seriesId": series_id,
                "episodeIds": episode_ids,
                "quality": source.get("quality"),
                "languages": _import_languages(source, series_info),
                "releaseGroup": source.get("releaseGroup") or "",
            }
        )
    return files


def _import_series(db: Session, row: PackDownload, client: Any, son: Any, series_id: int | None) -> int:
    if not series_id:
        return _fail(db, row, "сериала нет в Sonarr", client=client, remove=True)
    torrent = client.torrent(row.torrent_hash) or {}
    folder = _folder(torrent, client)
    if not folder:
        return _fail(db, row, "не нашёл папку загрузки", client=client)
    try:
        items = son.manual_import_candidates(folder, int(series_id))
    except Exception:
        items = []
    files: list[dict[str, Any]] = []
    series_info: dict[str, Any] | None = None
    for item in items:
        series = item.get("series") or {}
        if int(series.get("id") or 0) != int(series_id):
            continue
        episodes = [
            int(episode.get("id") or 0)
            for episode in item.get("episodes") or []
            if episode.get("id")
        ]
        if not episodes:
            continue
        if series_info is None and _unknown_languages(item.get("languages")):
            try:
                series_info = son.series_detail(int(series_id)) or {}
            except Exception:
                series_info = {}
        files.append(
            {
                "path": item.get("path"),
                "seriesId": int(series_id),
                "episodeIds": episodes,
                "quality": item.get("quality"),
                "languages": _import_languages(item, series_info),
                "releaseGroup": item.get("releaseGroup"),
            }
        )
    # Sonarr мог узнать только часть файлов (например, один номер попал в
    # название серии, остальные — «Unknown Series»). Собираем список сами и
    # берём его, если он покрывает больше файлов.
    fallback = _files_without_sonarr(
        row, folder, client, son, int(series_id), scanned_items=items
    )
    if fallback and len(fallback) > len(files):
        files = fallback
    if not files:
        row.attempts += 1
        if row.attempts >= MAX_IMPORT_ATTEMPTS:
            return _fail(db, row, "Sonarr не увидел файлы", client=client, keep_files=True)
        row.updated_at = utcnow()
        db.commit()
        return 0
    from .sonarr_import import _quality_guard

    try:
        detail = son.series_detail(int(series_id)) or {}
    except Exception:
        detail = {}
    reason, missing = _quality_guard(
        son, {"series": detail, "seriesId": int(series_id)}, files, partial=True
    )
    if reason:
        return _fail(db, row, f"импорт отклонён: {reason}", client=client, remove=True)
    command = son.manual_import(files) or {}
    command_id = int(command.get("id") or 0) if isinstance(command, dict) else 0
    row.status = "importing"
    row.file_index = command_id
    row.attempts += 1
    row.updated_at = utcnow()
    db.commit()
    log.info("series pack manual import queued: %s файлов", len(files))
    return 1


def _done_series(db: Session, row: PackDownload, client: Any) -> int:
    row.status = "imported"
    row.error = None
    row.updated_at = utcnow()
    db.commit()
    if row.torrent_hash:
        try:
            client.remove(row.torrent_hash, delete_files=True)
        except Exception:
            log.warning("pack torrent cleanup failed", exc_info=True)
    cache.invalidate_service("sonarr")
    if row.request_id:
        cache.delete(make_key("status", "request", row.request_id))
    try:
        jellyfin().refresh_library()
        cache.invalidate_service("jellyfin")
    except Exception:
        log.warning("jellyfin refresh failed after series pack import", exc_info=True)
    title = db.get(Title, row.title_id)
    name = title.title if title is not None else row.torrent_name
    notify.send(
        db,
        user_id=get_settings().default_user_id,
        kind="download_done",
        text=f"✅ Добавлено в медиатеку: {name}",
        payload={"tmdb_id": row.tmdb_id, "media_type": "tv"},
    )
    return 1


def _advance(db: Session, row: PackDownload, client: Any, arr: Any) -> int:
    if row.request_id:
        request = db.get(MediaRequest, row.request_id)
        if request is not None and request.status == "cancelled":
            if row.torrent_hash:
                try:
                    client.remove(row.torrent_hash, delete_files=True)
                except Exception:
                    log.warning("pack torrent cleanup failed", exc_info=True)
            row.status = "cancelled"
            row.error = "заявка отменена"
            row.updated_at = utcnow()
            db.commit()
            return 1
    if row.kind == "series_direct":
        return _advance_series_direct(db, row, client)
    if row.kind == "series":
        return _advance_series(db, row, client)
    if row.status == "importing":
        info = arr.movie_info(row.tmdb_id)
        if info and info.get("hasFile"):
            return _done(db, row, client, arr=arr)
        if row.attempts >= MAX_IMPORT_ATTEMPTS:
            waited = (utcnow() - row.updated_at).total_seconds()
            if waited < IMPORT_WAIT:
                return 0
            return _fail(db, row, "Radarr не импортировал файл", client=client, remove=True, arr=arr)
        torrent = client.torrent(row.torrent_hash)
        if torrent is None:
            return _fail(db, row, "торрент пропал до импорта", arr=arr)
        return _import(db, row, torrent, client, arr)

    torrent = client.torrent(row.torrent_hash)
    if torrent is None:
        return _fail(db, row, "торрент пропал из qBittorrent", arr=arr)
    progress = float(torrent.get("progress") or 0)
    state = str(torrent.get("state") or "")
    if progress < 0.999 and state not in COMPLETE_STATES:
        return 0
    row.status = "importing"
    row.updated_at = utcnow()
    db.commit()
    return _import(db, row, torrent, client, arr)


def poll() -> int:
    """Продвинуть активные загрузки из паков до импорта в Radarr."""
    settings = get_settings()
    if settings.is_mock:
        return 0
    client = qbittorrent()
    arr = radarr()
    if not client.enabled or not arr.enabled:
        return 0
    changed = 0
    with session_scope() as db:
        rows = db.scalars(select(PackDownload).where(PackDownload.status.in_(ACTIVE))).all()
        for row in rows:
            try:
                changed += _advance(db, row, client, arr)
            except Exception:
                log.exception("pack poll failed for %s", row.id)
    return changed


def active_items(db: Session) -> list[dict[str, Any]]:
    """Активные загрузки паков в форме DownloadItem для страницы «Загрузки».

    Radarr этот торрент не ведёт, поэтому в его очереди его нет — прогресс
    берём напрямую из qBittorrent.
    """
    rows = db.scalars(
        select(PackDownload).where(PackDownload.status.in_(ACTIVE + ("manual",)))
    ).all()
    if not rows:
        return []
    client = qbittorrent()
    torrents: dict[str, dict[str, Any]] = {}
    if client.enabled:
        try:
            torrents = client.torrents()
        except Exception:
            log.warning("qBittorrent unavailable for pack list", exc_info=True)
    items: list[dict[str, Any]] = []
    for row in rows:
        title = db.get(Title, row.title_id)
        name = title.title if title is not None else row.torrent_name
        torrent = torrents.get(str(row.torrent_hash).lower()) or {}
        size = float(torrent.get("size") or 0)
        done = float(torrent.get("completed") or 0)
        left = max(0.0, size - done)
        progress = float(torrent.get("progress") or 0)
        state = str(torrent.get("state") or "")
        speed = int(torrent.get("dlspeed") or 0)
        eta = torrent.get("eta")
        eta_seconds = int(eta) if isinstance(eta, (int, float)) and 0 < eta < 7 * 86400 else None
        items.append(
            {
                "id": str(row.torrent_hash).lower(),
                "title": name,
                "media_type": (
                    "tv" if row.kind in ("series", "series_direct") else "movie"
                ),
                "tmdb_id": row.tmdb_id,
                "progress": round(max(0.0, min(1.0, progress)), 4),
                "size": size,
                "sizeleft": left,
                "size_human": human_bytes(size),
                "left_human": human_bytes(left),
                "done_human": human_bytes(done),
                "paused": state in PAUSED_STATES,
                "state": state or None,
                "source": row.indexer or None,
                "client": (
                    "qBittorrent · ручная"
                    if row.kind == "manual"
                    else "qBittorrent · вручную"
                    if row.kind == "series_direct"
                    else "qBittorrent · пак"
                ),
                "speed": speed or None,
                "speed_human": f"{human_bytes(speed)}/с" if speed else None,
                "eta_seconds": eta_seconds,
                "eta_human": human_seconds(eta_seconds),
                "status": (
                    row.status
                    if row.status in ("downloading", "importing", "manual")
                    else "importing"
                ),
                "completed_at": None,
                "season": None,
                "series_id": None,
                "episodes": [],
            }
        )
    return items
