from __future__ import annotations

import logging
import re
import threading
import time
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select, text as sql_text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..cache import cache, make_key
from ..config import get_settings
from ..models import DownloadRecord, Title
from ..utils import utcnow
from .jellyfin import jellyfin
from .qbittorrent import PAUSED_STATES, qbittorrent
from .radarr import radarr
from .sonarr import sonarr

log = logging.getLogger(__name__)

_FILES_CACHE_TTL = 15.0
_FILES_CACHE_LIMIT = 200
_FILES_CACHE: dict[str, tuple[float, list[dict[str, Any]]]] = {}
_FILES_CACHE_LOCK = threading.Lock()


_VIDEO_EXTENSIONS = (".mkv", ".mp4", ".m4v", ".avi", ".ts", ".mov", ".webm")

# «Show.Name.S02E08.1080p» → сезон и серия; «Show.Name.S02.1080p» → пакет
_SEASON_EPISODE_RE = re.compile(
    r"[.\s_\[-]S(\d{1,2})(?:E(\d{1,2}))?(?=[.\s_\]-]|$)", re.IGNORECASE
)
# «СЕЗОН 1 (2022)» — сезон-пак в русской раздаче
_RU_SEASON_RE = re.compile(r"(?:сезон|season)\s*(\d{1,2})", re.IGNORECASE)
# «08 - Сплавленный» — релиз назван по серии, номер впереди
_EPISODE_TITLE_RE = re.compile(r"^\s*(\d{1,3})\s*[-–—]\s*\S")


def release_key(title: str | None) -> str:
    """Имя релиза без расширения и разделителей.

    «Project.Hall.Mary.2026.IMAX.BDRemux.1080p.mkv» и
    «Project.Hall.Mary.2026.IMAX.BDRemux.1080p» дают один ключ.
    """
    text = (title or "").strip().lower()
    for extension in _VIDEO_EXTENSIONS:
        if text.endswith(extension):
            text = text[: -len(extension)]
            break
    return "".join(char for char in text if char.isalnum())


def _record_key(media_type: str | None, tmdb_id: int | None, title: str | None) -> tuple:
    return (media_type or "", int(tmdb_id or 0), release_key(title))


def human_bytes(value: float | int | None) -> str:
    size = float(value or 0)
    for unit in ("Б", "КБ", "МБ", "ГБ", "ТБ"):
        if size < 1024 or unit == "ТБ":
            return f"{size:.1f} {unit}" if unit != "Б" else f"{int(size)} Б"
        size /= 1024
    return f"{size:.1f} ТБ"


def parse_seconds(value: str | None) -> int | None:
    """Radarr/Sonarr timeleft: 'HH:MM:SS' or 'd.HH:MM:SS'."""
    if not value:
        return None
    text = str(value).strip()
    days = 0
    if "." in text:
        head, text = text.split(".", 1)
        try:
            days = int(head)
        except ValueError:
            return None
    parts = text.split(":")
    try:
        numbers = [int(part) for part in parts]
    except ValueError:
        return None
    while len(numbers) < 3:
        numbers.insert(0, 0)
    hours, minutes, seconds = numbers[-3:]
    return days * 86400 + hours * 3600 + minutes * 60 + seconds


def parse_episode(title: str | None) -> tuple[str, str, int | None, int | None] | None:
    """Разбирает имя релиза на (ключ сериала, имя, сезон, серия).

    Понимает `Show.S02E08.1080p`, `Show.S02.1080p` (пакет), русское
    `СЕЗОН 1 (2022)` и релизы по названию серии `08 - Сплавленный`.
    Сезон может быть неизвестен (None) — тогда его определит группа.
    """
    text = (title or "").strip()
    match = _SEASON_EPISODE_RE.search(text)
    if match:
        series = release_key(text[: match.start()])
        name = re.sub(r"[._]+", " ", text[: match.start()]).strip(" -_")
        season = int(match.group(1))
        episode = int(match.group(2)) if match.group(2) else None
        return series, name, season, episode
    pack = _RU_SEASON_RE.search(text)
    if pack:
        return "", text, int(pack.group(1)), None
    episode_only = _EPISODE_TITLE_RE.match(text)
    if episode_only:
        return "", text, None, int(episode_only.group(1))
    return None


def _is_video_file(name: str) -> bool:
    return name.lower().endswith(_VIDEO_EXTENSIONS)


def _episodes_from_files(
    item: dict[str, Any], files: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Строки серий по реальным файлам торрента.

    Сезон-пак в Sonarr — запись на каждую серию сезона, включая ещё не
    вышедшие. Файлов в торренте при этом может быть меньше, а размер пака
    нельзя отдавать каждой серии. Поэтому серии берём из списка файлов
    qBittorrent (только чтение), а не из очереди Sonarr.
    """
    fallback_season = int(item.get("season") or 0)
    episodes: list[dict[str, Any]] = []
    for entry in files:
        path = str(entry.get("name") or "")
        if not path or not _is_video_file(path):
            continue
        name = path.rsplit("/", 1)[-1]
        parsed = parse_episode(name)
        season = int(parsed[2] or 0) if parsed else 0
        number = int(parsed[3] or 0) if parsed else 0
        size = float(entry.get("size") or 0)
        progress = max(0.0, min(1.0, float(entry.get("progress") or 0)))
        episodes.append(
            {
                "season": season or fallback_season,
                "episode": number,
                "id": 0,
                "size_human": human_bytes(size),
                "progress": round(progress, 4),
                "done_human": human_bytes(size * progress),
                "status": item.get("status") or "downloading",
                "source": item.get("source"),
                "client": item.get("client"),
                "speed_human": item.get("speed_human"),
                "eta_human": item.get("eta_human"),
                "paused": bool(item.get("paused")),
                "completed_at": item.get("completed_at"),
            }
        )
    episodes.sort(key=lambda entry: (entry["episode"] == 0, entry["episode"]))
    return episodes


def _series_title(db: Session, tmdb_id: int | None, fallback: str) -> str:
    if tmdb_id:
        row = db.scalar(
            select(Title).where(
                Title.tmdb_id == int(tmdb_id), Title.media_type == "tv"
            )
        )
        if row is not None:
            return row.title
    return fallback


def _import_transition(client: Any, download_id: str) -> dict[str, Any] | None:
    """История Radarr по раздаче: новое качество и был ли заменён файл.

    Клиент может быть заглушкой в тестах или старым объектом без метода —
    тогда считаем, что перехода нет, и уведомление остаётся обычным.
    """
    method = getattr(client, "download_transition", None)
    if method is None:
        return None
    try:
        return method(download_id)
    except Exception:
        log.warning("radarr transition for %s failed", download_id, exc_info=True)
        return None


def group_completed(
    db: Session, items: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Склеивает завершённые серии одного сезона в строку с раскрытием."""
    parsed_items: list[tuple[dict[str, Any], tuple | None]] = []
    known_seasons: dict[tuple, set[int]] = {}
    for item in items:
        parsed = (
            parse_episode(item.get("title"))
            if item.get("media_type") == "tv"
            else None
        )
        parsed_items.append((item, parsed))
        if parsed and parsed[2] is not None:
            group = (int(item.get("tmdb_id") or 0), parsed[0])
            known_seasons.setdefault(group, set()).add(int(parsed[2]))

    packs: dict[tuple, dict[str, Any]] = {}
    result: list[dict[str, Any]] = []
    for item, parsed in parsed_items:
        tmdb = int(item.get("tmdb_id") or 0)
        if parsed is None or (not parsed[0] and not tmdb):
            result.append(item)
            continue
        series, name, season, episode = parsed
        if season is None:
            # серия названа без сезона («08 - Сплавленный») — берём сезон
            # из пакета того же сериала, если он там единственный
            seasons = known_seasons.get((tmdb, series)) or set()
            season = next(iter(seasons)) if len(seasons) == 1 else 0
        key = (tmdb, series, season)
        pack = packs.get(key)
        if pack is None:
            pack = {
                **item,
                "id": f"pack:{series or tmdb}:s{season}",
                "title": name,
                "season": season,
                "episodes": [],
                "size": 0.0,
                "sizeleft": 0.0,
                "completed_at": None,
            }
            packs[key] = pack
            result.append(pack)
        pack["size"] = float(pack["size"]) + float(item.get("size") or 0)
        finished = item.get("completed_at")
        if finished and (pack["completed_at"] is None or finished > pack["completed_at"]):
            pack["completed_at"] = finished
        pack["episodes"].append(
            {
                "season": season,
                "episode": episode or 0,
                "id": 0,
                "size_human": item.get("size_human") or "",
                "progress": 1.0,
                "done_human": item.get("done_human") or item.get("size_human") or "",
                "status": item.get("status") or "completed",
                "source": item.get("source"),
                "client": item.get("client"),
                "speed_human": None,
                "eta_human": None,
                "paused": False,
                "completed_at": item.get("completed_at"),
            }
        )
        for field in ("source", "client"):
            if item.get(field) and not pack.get(field):
                pack[field] = item[field]

    for pack in packs.values():
        # пакет сезона — последней строкой, дальше серии по порядку
        pack["episodes"].sort(key=lambda entry: (entry["episode"] == 0, entry["episode"]))
        pack["size_human"] = human_bytes(pack["size"])
        pack["done_human"] = pack["size_human"]
        pack["title"] = _series_title(db, pack.get("tmdb_id"), pack["title"])
        # у отдельных серий источник мог не записаться — берём из пакета
        for entry in pack["episodes"]:
            entry["source"] = entry.get("source") or pack.get("source")
            entry["client"] = entry.get("client") or pack.get("client")
    return result


def human_seconds(value: int | None) -> str | None:
    if value is None:
        return None
    if value >= 86400:
        return f"{value // 86400} д {value % 86400 // 3600} ч"
    if value >= 3600:
        return f"{value // 3600} ч {value % 3600 // 60} мин"
    if value >= 60:
        return f"{value // 60} мин"
    return f"{value} с"


def _item(
    record: dict[str, Any],
    *,
    media_type: str,
    title: str,
    tmdb_id: int | None,
) -> dict[str, Any]:
    size = float(record.get("size") or 0)
    left = float(record.get("sizeleft") or 0)
    progress = 0.0 if size <= 0 else max(0.0, min(1.0, (size - left) / size))
    eta = parse_seconds(record.get("timeleft"))
    speed = left / eta if eta and eta > 0 else None
    return {
        "id": str(record.get("downloadId") or record.get("id") or title).lower(),
        "title": title,
        "media_type": media_type,
        "tmdb_id": tmdb_id,
        "progress": round(progress, 4),
        "size": size,
        "sizeleft": left,
        "size_human": human_bytes(size),
        "left_human": human_bytes(left),
        "done_human": human_bytes(max(0.0, size - left)),
        "paused": False,
        "state": None,
        "source": record.get("indexer") or None,
        "client": record.get("downloadClient") or None,
        "speed": round(speed) if speed else None,
        "speed_human": f"{human_bytes(speed)}/с" if speed else None,
        "eta_seconds": eta,
        "eta_human": human_seconds(eta),
        "status": record.get("status") or record.get("trackedDownloadState") or "downloading",
    }


def radarr_item(record: dict[str, Any]) -> dict[str, Any]:
    movie = record.get("movie") or {}
    return _item(
        record,
        media_type="movie",
        title=str(record.get("title") or movie.get("title") or ""),
        tmdb_id=int(movie.get("tmdbId") or 0) or None,
    )


def sonarr_item(record: dict[str, Any]) -> dict[str, Any]:
    series = record.get("series") or {}
    return _item(
        record,
        media_type="tv",
        title=str(record.get("title") or series.get("title") or ""),
        tmdb_id=int(series.get("tmdbId") or 0) or None,
    )


def _episode_numbers(series_id: int) -> dict[int, int]:
    """episodeId -> номер серии (кэш: у сезон-пака серии приходят без номеров)."""
    if not series_id:
        return {}

    def load() -> dict[str, int]:
        try:
            episodes = sonarr().episodes(int(series_id))
        except Exception:
            return {}
        return {
            str(int(item["id"])): int(item.get("episodeNumber") or 0)
            for item in episodes
            if item.get("id")
        }

    try:
        data = cache.get_or_load(
            "sonarr", make_key("sonarr", "episode-map", int(series_id)), 120, load
        )
    except Exception:
        return {}
    return {
        int(key): int(value)
        for key, value in (data or {}).items()
        if str(key).isdigit()
    }


def sonarr_items(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Свернуть записи очереди Sonarr в один элемент на торрент.

    Сезон-пак Sonarr отдаёт отдельной записью на каждую серию: у них один
    downloadId, поэтому размер и скорость нельзя складывать.
    """
    groups: dict[str, list[dict[str, Any]]] = {}
    for record in records:
        key = str(record.get("downloadId") or record.get("id") or "")
        groups.setdefault(key, []).append(record)

    items: list[dict[str, Any]] = []
    for group in groups.values():
        item = sonarr_item(group[0])
        series_id = int(group[0].get("seriesId") or 0)
        numbers = _episode_numbers(series_id) if len(group) > 1 else {}
        episodes: list[dict[str, Any]] = []
        for record in group:
            episode_id = int(record.get("episodeId") or 0)
            if not episode_id:
                continue
            episodes.append(
                {
                    "season": int(record.get("seasonNumber") or 0),
                    "episode": numbers.get(episode_id, 0),
                    "id": episode_id,
                    # размер пака нельзя отдавать каждой серии: он будет
                    # подставлен из файлов торрента в _apply_client
                    "size_human": "",
                    "progress": item.get("progress") or 0,
                    "done_human": "",
                    "status": item.get("status") or "downloading",
                    "source": item.get("source"),
                    "client": item.get("client"),
                    "speed_human": item.get("speed_human"),
                    "eta_human": item.get("eta_human"),
                    "paused": bool(item.get("paused")),
                    "completed_at": None,
                }
            )
        episodes.sort(key=lambda entry: (entry["season"], entry["episode"]))
        item["episodes"] = episodes
        item["season"] = episodes[0]["season"] if episodes else None
        item["series_id"] = series_id
        items.append(item)
    return items


def _torrent_files(client: Any, torrent_hash: str) -> list[dict[str, Any]]:
    """Список файлов торрента с коротким кэшем.

    Страница «Загрузки» опрашивает /api/downloads каждые 10 секунд, а
    files() нужен только сезон-пакам. 15 секунд не дают прогрессу серий
    заметно отстать, но убирают лишние запросы к qBittorrent.
    """
    key = str(torrent_hash).lower()
    now = time.monotonic()
    with _FILES_CACHE_LOCK:
        cached = _FILES_CACHE.get(key)
        if cached and now - cached[0] < _FILES_CACHE_TTL:
            return cached[1]
    try:
        files = client.files(key)
    except Exception:
        log.warning("qBittorrent files failed for %s", key, exc_info=True)
        return []
    with _FILES_CACHE_LOCK:
        if len(_FILES_CACHE) >= _FILES_CACHE_LIMIT:
            _FILES_CACHE.clear()
        _FILES_CACHE[key] = (now, files)
    return files


def _apply_client(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Overlay qBittorrent state: real progress, speed and pause flag."""
    client = qbittorrent()
    if not client.enabled:
        return items
    try:
        torrents = client.torrents()
    except Exception:
        return items
    for item in items:
        torrent = torrents.get(str(item["id"]).lower())
        if not torrent:
            continue
        state = str(torrent.get("state") or "")
        item["state"] = state or None
        item["paused"] = state in PAUSED_STATES
        progress = torrent.get("progress")
        if isinstance(progress, (int, float)):
            item["progress"] = round(max(0.0, min(1.0, float(progress))), 4)
        completed = torrent.get("completed")
        size = torrent.get("size")
        if isinstance(size, (int, float)) and size > 0:
            item["size"] = float(size)
            item["size_human"] = human_bytes(size)
        if isinstance(completed, (int, float)):
            item["done_human"] = human_bytes(completed)
            left = float(item.get("size") or 0) - float(completed)
            item["sizeleft"] = max(0.0, left)
            item["left_human"] = human_bytes(max(0.0, left))
        speed = torrent.get("dlspeed") or 0
        item["speed"] = int(speed) if speed else None
        item["speed_human"] = f"{human_bytes(speed)}/с" if speed else None
        eta = torrent.get("eta")
        if isinstance(eta, (int, float)) and 0 < eta < 7 * 86400:
            item["eta_seconds"] = int(eta)
            item["eta_human"] = human_seconds(int(eta))
        if item["paused"]:
            item["speed"] = None
            item["speed_human"] = None
            item["eta_seconds"] = None
            item["eta_human"] = None
        # у сезон-пака серии живут в одном торренте. Берём их из файлов
        # торрента: Sonarr держит в очереди запись на каждую серию сезона,
        # включая ещё не вышедшие, а размер пака — не размер серии.
        if item.get("episodes"):
            files = _torrent_files(client, str(item["id"]))
            episodes = _episodes_from_files(item, files) if files else []
            item["episodes"] = episodes
            if episodes:
                total = sum(
                    float(entry.get("size") or 0)
                    for entry in files
                    if _is_video_file(str(entry.get("name") or ""))
                )
                if total > 0:
                    item["size"] = total
                    item["size_human"] = human_bytes(total)
    return items


def _dedupe(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Sonarr отдаёт сезон-пак отдельной записью на каждую серию.

    У них один downloadId, поэтому для истории и прогресса оставляем одну.
    """
    unique: dict[str, dict[str, Any]] = {}
    for item in items:
        unique.setdefault(str(item.get("id") or ""), item)
    return list(unique.values())


def active() -> list[dict[str, Any]]:
    items = [radarr_item(record) for record in radarr().queue()]
    items += sonarr_items(sonarr().queue())
    items = [item for item in items if item["title"]]
    items = _dedupe(_apply_client(items))
    items.sort(key=lambda item: item["progress"])
    return items


def for_movie(tmdb_id: int) -> dict[str, Any] | None:
    for record in radarr().queue():
        movie = record.get("movie") or {}
        if int(movie.get("tmdbId") or 0) == int(tmdb_id):
            return _apply_client([radarr_item(record)])[0]
    return None


def active_series_ids() -> set[int]:
    """Sonarr-id сериалов, которые сейчас качаются."""
    try:
        records = sonarr().queue()
    except Exception:
        return set()
    return {
        int(record.get("seriesId") or 0)
        for record in records
        if record.get("seriesId")
    }


def series_queue(series_id: int) -> list[dict[str, Any]]:
    """Все элементы очереди Sonarr по сериалу (для скорости и ETA)."""
    records = [
        record
        for record in sonarr().queue()
        if int(record.get("seriesId") or 0) == int(series_id)
    ]
    if not records:
        return []
    return _dedupe(_apply_client(sonarr_items(records)))


def for_series(series_id: int) -> dict[str, Any] | None:
    for record in sonarr().queue():
        if int(record.get("seriesId") or 0) == int(series_id):
            return _apply_client([sonarr_item(record)])[0]
    return None


def sync_history(db: Session, items: list[dict[str, Any]]) -> None:
    """Remember queue items and mark disappeared ones as completed."""
    # Страница «Загрузки» и worker дергают sync_history из разных процессов.
    # На SQLite сериализуем через BEGIN IMMEDIATE, на PostgreSQL — через
    # advisory-лок: второй процесс увидит уже completed и не отправит
    # повторное уведомление.
    started_immediate = False
    if not db.in_transaction():
        dialect = db.get_bind().dialect.name
        try:
            if dialect == "postgresql":
                db.execute(sql_text("SELECT pg_advisory_xact_lock(815231)"))
            else:
                db.execute(sql_text("BEGIN IMMEDIATE"))
            started_immediate = True
        except Exception:
            log.warning("downloads sync: begin failed", exc_info=True)
            return
    settings = get_settings()
    items = _dedupe(items)
    now = utcnow()
    existing = {row.id: row for row in db.scalars(select(DownloadRecord)).all()}
    active_ids = {item["id"] for item in items}
    completed = False
    alerts: list[tuple[str, str, dict[str, Any]]] = []
    # активные загрузки обновляют last_seen — их надо сохранять в любом случае
    changed = bool(items)

    for item in items:
        row = existing.get(item["id"])
        previous_status = row.status if row is not None else None
        if row is None:
            row = DownloadRecord(id=item["id"], first_seen=now)
            db.add(row)
        row.title = item.get("title") or ""
        row.media_type = item.get("media_type") or "movie"
        row.tmdb_id = item.get("tmdb_id")
        row.source = item.get("source")
        row.client = item.get("client")
        row.size = float(item.get("size") or 0)
        row.progress = float(item.get("progress") or 0)
        failed = "fail" in str(item.get("status") or "").lower() or "error" in str(
            item.get("status") or ""
        ).lower()
        row.status = "failed" if failed else ("paused" if item.get("paused") else "downloading")
        row.last_seen = now
        row.completed_at = None
        if failed and previous_status != "failed":
            alerts.append(
                (
                    "download_error",
                    f"⚠️ Ошибка загрузки: {row.title}",
                    {"tmdb_id": row.tmdb_id, "media_type": row.media_type},
                )
            )

    for row in existing.values():
        if row.id in active_ids or row.status == "completed":
            continue
        # Загрузка пропала из очереди. Завершённой считаем только ту, что
        # дошла до конца: удалённый или сорвавшийся торрент не должен
        # превращаться в «Добавлено в медиатеку».
        if row.progress < 0.99 or row.status == "failed":
            db.delete(row)
            changed = True
            continue
        # Radarr убирает запись из очереди и при импорте, и при удалении
        # (ручном, сторожем или отмене заявки). Без события импорта это не
        # «Добавлено в медиатеку», а просто удалённая загрузка.
        if row.media_type == "movie" and re.fullmatch(r"[0-9a-f]{40}", str(row.id or "")):
            imported = radarr().imported_download(row.id)
            if imported is False:
                db.delete(row)
                changed = True
                continue
        row.status = "completed"
        row.completed_at = now
        row.progress = 1.0
        row.last_seen = now
        completed = True
        # сериалы уведомляют по эпизодам через историю Sonarr
        if row.media_type == "movie" and row.title:
            name = row.title
            if row.tmdb_id:
                title = db.scalar(
                    select(Title).where(
                        Title.tmdb_id == int(row.tmdb_id),
                        Title.media_type == "movie",
                    )
                )
                if title is not None:
                    name = title.title
            transition = _import_transition(radarr(), row.id)
            previous = (transition or {}).get("previous")
            quality = (transition or {}).get("quality")
            if previous:
                # Radarr заменил уже лежавший файл: это не «добавлено».
                text = f"⬆️ Обновлено качество: {name}"
                if quality and quality != previous:
                    text += f"\n{previous} → {quality}"
            else:
                text = f"✅ Добавлено в медиатеку: {name}"
            if name != row.title:
                text += f"\n{row.title}"
            alerts.append(
                (
                    "download_done",
                    text,
                    {"tmdb_id": row.tmdb_id, "media_type": row.media_type},
                )
            )

    cutoff = now - timedelta(seconds=settings.download_history_ttl)
    removed = db.query(DownloadRecord).filter(
        DownloadRecord.last_seen < cutoff
    ).delete(synchronize_session=False)
    if changed or completed or removed or started_immediate:
        db.commit()
    if alerts:
        from . import notify

        user_id = get_settings().default_user_id
        for kind, text, payload in alerts:
            notify.send(db, user_id=user_id, kind=kind, text=text, payload=payload)
    if completed:
        jellyfin().refresh_library()
        from ..cache import cache

        cache.invalidate_service("jellyfin")


def completed(
    db: Session, limit: int = 50, skip: list[dict[str, Any]] | None = None
) -> list[dict[str, Any]]:
    """Завершённые загрузки без повторов одного и того же релиза.

    Один релиз приходит из очереди (qBittorrent/Sonarr) и из истории
    Radarr — оставляем одну запись, предпочитая ту, где известен индексатор.
    """
    rows = db.scalars(
        select(DownloadRecord)
        .where(DownloadRecord.status == "completed")
        .order_by(DownloadRecord.completed_at.desc())
        .limit(limit * 3)
    ).all()
    skipped = {
        _record_key(item.get("media_type"), item.get("tmdb_id"), item.get("title"))
        for item in (skip or [])
    }
    # сезон-пак приходит и из очереди (по хешу торрента), и из истории
    # (по серии) — второй раз его показывать не нужно
    skipped_seasons = {
        (int(item.get("tmdb_id") or 0), int(item.get("season") or 0))
        for item in (skip or [])
        if item.get("season") and int(item.get("tmdb_id") or 0) > 0
    }
    unique: dict[tuple, DownloadRecord] = {}
    for row in rows:
        key = _record_key(row.media_type, row.tmdb_id, row.title)
        if key in skipped:
            continue
        parsed = parse_episode(row.title)
        if (
            parsed
            and parsed[2]
            and (int(row.tmdb_id or 0), int(parsed[2])) in skipped_seasons
        ):
            continue
        best = unique.get(key)
        if best is None:
            unique[key] = row
        elif not best.source and row.source:
            unique[key] = row
    result = []
    for row in list(unique.values())[:limit]:
        result.append(
            {
                "id": row.id,
                "title": row.title,
                "media_type": row.media_type,
                "tmdb_id": row.tmdb_id,
                "progress": 1.0,
                "size": row.size,
                "sizeleft": 0.0,
                "size_human": human_bytes(row.size),
                "left_human": "0 Б",
                "done_human": human_bytes(row.size),
                "paused": False,
                "state": "completed",
                "source": row.source,
                "client": row.client,
                "speed": None,
                "speed_human": None,
                "eta_seconds": None,
                "eta_human": None,
                "status": "completed",
                "completed_at": row.completed_at.isoformat() if row.completed_at else None,
            }
        )
    return group_completed(db, result)


def _parse_dt(value: Any) -> datetime:
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError:
        return utcnow()


def backfill(db: Session) -> None:
    """Seed history from Radarr/Sonarr import events (last 50)."""
    existing = db.scalars(select(DownloadRecord)).all()
    known = {row.id for row in existing}
    known_keys = {
        _record_key(row.media_type, row.tmdb_id, row.title) for row in existing
    }
    rows: list[DownloadRecord] = []
    for record in radarr().imported_history():
        record_id = f"radarr-{record.get('id')}"
        if record_id in known:
            continue
        data = record.get("data") or {}
        movie = record.get("movie") or {}
        when = _parse_dt(record.get("date"))
        title = str(record.get("sourceTitle") or movie.get("title") or "")
        key = _record_key("movie", movie.get("tmdbId"), title)
        if key in known_keys:
            continue
        known_keys.add(key)
        rows.append(
            DownloadRecord(
                id=record_id,
                title=title,
                media_type="movie",
                tmdb_id=movie.get("tmdbId"),
                source=None,
                client=data.get("downloadClient"),
                size=float(data.get("size") or 0),
                progress=1.0,
                status="completed",
                first_seen=when,
                last_seen=when,
                completed_at=when,
            )
        )
    for record in sonarr().imported_history():
        record_id = f"sonarr-{record.get('id')}"
        if record_id in known:
            continue
        data = record.get("data") or {}
        series = record.get("series") or {}
        when = _parse_dt(record.get("date"))
        title = str(record.get("sourceTitle") or series.get("title") or "")
        key = _record_key("tv", series.get("tmdbId"), title)
        if key in known_keys:
            continue
        known_keys.add(key)
        rows.append(
            DownloadRecord(
                id=record_id,
                title=title,
                media_type="tv",
                tmdb_id=series.get("tmdbId"),
                source=None,
                client=data.get("downloadClient"),
                size=float(data.get("size") or 0),
                progress=1.0,
                status="completed",
                first_seen=when,
                last_seen=when,
                completed_at=when,
            )
        )
    if rows:
        db.add_all(rows)
        try:
            db.commit()
        except IntegrityError:
            # Две вкладки (или страница и worker) одновременно досыпали
            # историю: второй INSERT падал на дубле id и отдавал 500 на
            # /api/downloads. Строки уже записал соседний запрос — их
            # подхватит следующий проход.
            db.rollback()
            log.info("downloads backfill: concurrent insert skipped")
