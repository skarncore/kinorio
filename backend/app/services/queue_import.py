"""Импорт завершённых загрузок Radarr, которые он не смог разобрать.

Radarr сопоставляет файл с фильмом по имени: транслит («DzhentlmenyBDRip2160p»)
и русские названия он не понимает и держит загрузку в очереди с сообщением
«Unable to parse file». Но movieId, качество и путь уже есть в записи
очереди — этого достаточно, чтобы отдать файл в ManualImport без разбора.
"""

from __future__ import annotations

import logging
import re
import time
from pathlib import PurePosixPath
from typing import Any

from ..cache import cache, make_key
from ..config import get_settings
from ..db import session_scope
from ..quality import (
    release_year_mismatch,
    resolution_from_size,
    size_contradicts_quality,
)
from . import notify
from .radarr import radarr

log = logging.getLogger(__name__)

PARSE_ERROR = "unable to parse file"
# Пока Radarr копирует/перемещает файл (десятки ГБ), запись остаётся в
# очереди: повторно ту же команду не отправляем.
RETRY_AFTER = 30 * 60
# Об одном и том же «файл ниже профиля» предупреждаем не чаще раза в 6 часов.
GUARD_NOTICE_TTL = 6 * 3600
_recent: dict[str, float] = {}


def _messages(record: dict[str, Any]) -> list[str]:
    result: list[str] = []
    for item in record.get("statusMessages") or []:
        if isinstance(item, dict):
            result.extend(str(message) for message in item.get("messages") or [])
        else:
            result.append(str(item))
    return result


VIDEO_EXT = re.compile(r"\.(mkv|mp4|m2ts|mts|ts|avi|mov|m4v|mpg|mpeg|vob|iso)$", re.I)


def _files(client: Any, record: dict[str, Any]) -> list[dict[str, Any]]:
    path = str(record.get("outputPath") or "").strip()
    movie_id = int(record.get("movieId") or 0)
    if not path or not movie_id:
        return []
    base = {
        "path": path,
        "movieId": movie_id,
        "quality": record.get("quality"),
        "languages": [{"id": 0, "name": "Unknown"}],
        "releaseGroup": "",
        "downloadId": str(record.get("downloadId") or ""),
        "indexerFlags": 0,
        "size": int(record.get("size") or 0),
    }
    if VIDEO_EXT.search(path):
        return [base]
    # Blu-ray/DVD-структура (BDMV/STREAM/*.m2ts, VIDEO_TS/*.vob): Radarr в
    # ManualImport ждёт файл, а не папку — иначе импорт молча не проходит.
    try:
        candidates = client.manual_import_candidates(path, movie_id)
    except Exception:
        log.warning("manual import candidates failed for %s", path, exc_info=True)
        return []
    videos = [
        item
        for item in candidates
        if VIDEO_EXT.search(str(item.get("path") or ""))
        and int(item.get("size") or 0) > 0
    ]
    if not videos:
        return []
    best = max(videos, key=lambda item: int(item.get("size") or 0))
    return [
        {
            **base,
            "path": best["path"],
            "quality": best.get("quality") or base["quality"],
            "languages": best.get("languages") or base["languages"],
            "releaseGroup": str(best.get("releaseGroup") or ""),
            "size": int(best.get("size") or base["size"]),
        }
    ]


def _quality_name(quality: Any) -> str:
    return str(((quality or {}).get("quality") or {}).get("name") or "")


def _allowed_qualities(client: Any, profile_id: int) -> set[str]:
    """Качества, разрешённые профилем (с раскрытием групп вроде «WEB 2160p»)."""
    profile = client.quality_profile(int(profile_id)) or {}
    allowed: set[str] = set()
    for item in profile.get("items") or []:
        if not item.get("allowed"):
            continue
        name = (item.get("quality") or {}).get("name")
        if name:
            allowed.add(str(name))
            continue
        for sub in item.get("items") or []:
            if not sub.get("allowed"):
                continue
            sub_name = (sub.get("quality") or {}).get("name")
            if sub_name:
                allowed.add(str(sub_name))
    return allowed


def _profile_mismatch(
    client: Any, record: dict[str, Any], resolved: Any | None = None
) -> str | None:
    """Причина не импортировать файл: качество ниже профиля фильма."""
    quality = _quality_name(resolved if resolved is not None else record.get("quality"))
    profile_id = int(((record.get("movie") or {}).get("qualityProfileId") or 0))
    if not quality or not profile_id:
        return None
    try:
        allowed = _allowed_qualities(client, profile_id)
    except Exception:
        log.warning("quality profile %s unavailable", profile_id, exc_info=True)
        return None
    if not allowed or quality in allowed:
        return None
    return quality


def _allowed_quality_items(profile: dict[str, Any], resolution: int) -> list[dict[str, Any]]:
    """Разрешённые профилем качества указанного разрешения (с раскрытием групп)."""
    result: list[dict[str, Any]] = []
    for item in profile.get("items") or []:
        if not item.get("allowed"):
            continue
        quality = item.get("quality") or {}
        if quality.get("name"):
            result.append(quality)
            continue
        for sub in item.get("items") or []:
            if not sub.get("allowed"):
                continue
            sub_quality = sub.get("quality") or {}
            if sub_quality.get("name"):
                result.append(sub_quality)
    return [q for q in result if int(q.get("resolution") or 0) == resolution]


def _guessed_quality_replacement(
    client: Any, record: dict[str, Any], file_item: dict[str, Any], quality: str
) -> dict[str, Any] | None:
    """Подставить реальное качество, если угаданное ниже профиля.

    Radarr без тегов в имени ставит 720p крупному релизу — размер это
    опровергает. Тогда разрешение берём из размера и выбираем разрешённое
    профилем качество этой высоты (Bluray в приоритете).
    """
    movie = record.get("movie") or {}
    runtime = int(movie.get("runtime") or 0)
    size = int(file_item.get("size") or 0)
    if not size_contradicts_quality(size, quality, runtime):
        return None
    resolution = resolution_from_size(size, runtime)
    profile_id = int(movie.get("qualityProfileId") or 0)
    if not resolution or not profile_id:
        return None
    try:
        profile = client.quality_profile(profile_id) or {}
    except Exception:
        log.warning("quality profile %s unavailable", profile_id, exc_info=True)
        return None
    candidates = _allowed_quality_items(profile, resolution)
    if not candidates:
        return None
    order = ("Bluray", "Remux", "WEBDL", "WEBRip", "HDTV")
    candidates.sort(
        key=lambda q: next(
            (i for i, prefix in enumerate(order) if str(q.get("name")).startswith(prefix)),
            len(order),
        )
    )
    return {
        "quality": candidates[0],
        "revision": {"version": 1, "real": 0, "isRepack": False},
    }


def _file_year_mismatch(
    record: dict[str, Any], file_item: dict[str, Any]
) -> str | None:
    """Имя файла, если его год не сходится с годом фильма.

    Radarr ищет по имени раздачи и верит ей: под «The Fall (2008) [1080p]»
    может лежать `Fall.2006.BDRip...`. Смотрим только имя файла: в пути
    папка уже переименована Radarr и содержит правильный год.
    """
    movie = record.get("movie") or {}
    name = PurePosixPath(str(file_item.get("path") or "")).name
    if not name:
        return None
    if release_year_mismatch(
        name,
        movie.get("title"),
        movie.get("originalTitle"),
        year=movie.get("year"),
    ):
        return name
    return None


def _ask_another_release(
    client: Any,
    key: str,
    movie_id: int,
    text: str,
    *log_args: Any,
) -> None:
    """Не импортировать файл, предупредить и один раз попросить другой релиз."""
    marker = make_key("import-guard", key)
    if cache.contains(marker):
        return
    cache.set("import-guard", marker, 1, GUARD_NOTICE_TTL)
    log.warning(*log_args)
    with session_scope() as db:
        notify.send(
            db,
            user_id=get_settings().default_user_id,
            kind="download_error",
            text=text,
            payload={"movie_id": movie_id},
        )
    try:
        client.search_movie(movie_id)
    except Exception:
        log.warning("search after skipped import failed", exc_info=True)


def import_unparsed(*, arr: Any | None = None, now: float | None = None) -> int:
    """Отдать Radarr файлы, которые он не смог разобрать.

    Возвращает число отправленных команд импорта.
    """
    client = arr or radarr()
    if not client.enabled:
        return 0
    stamp = time.monotonic() if now is None else now
    for key, sent in list(_recent.items()):
        if stamp - sent > RETRY_AFTER:
            _recent.pop(key, None)
    try:
        queue = client.queue()
    except Exception:
        log.warning("radarr queue failed", exc_info=True)
        return 0
    imported = 0
    for record in queue:
        if str(record.get("status") or "").lower() != "completed":
            continue
        if not any(PARSE_ERROR in message.lower() for message in _messages(record)):
            continue
        key = str(record.get("downloadId") or record.get("outputPath") or "")
        if not key or key in _recent:
            continue
        files = _files(client, record)
        if not files:
            continue
        wrong_year = _file_year_mismatch(record, files[0])
        if wrong_year:
            # Подмена релиза: название раздачи с нужным годом, а файл — от
            # другого фильма. В библиотеку такой файл не пускаем.
            movie = record.get("movie") or {}
            movie_id = int(files[0]["movieId"])
            _recent[key] = stamp
            _ask_another_release(
                client,
                key,
                movie_id,
                f"⚠️ Год в имени файла не совпадает: {wrong_year} "
                f"(фильм {movie.get('year')}) — ищу другой релиз",
                "unparsed import skipped: %s — год в имени не совпадает с %s",
                files[0]["path"],
                movie.get("year"),
            )
            continue
        quality = _profile_mismatch(client, record, files[0].get("quality"))
        if quality:
            replacement = _guessed_quality_replacement(client, record, files[0], quality)
            if replacement is None:
                # Файл ниже профиля (480p под 4K, «1080p»-подделка): Radarr такой
                # принял бы только через ManualImport. Не импортируем и просим
                # Radarr искать нормальный релиз — плохой файл остаётся в очереди.
                movie_id = int(files[0]["movieId"])
                _recent[key] = stamp
                log.warning(
                    "unparsed import skipped: %s — качество %s не в профиле фильма %s",
                    files[0]["path"],
                    quality,
                    movie_id,
                )
                # Запись висит в очереди «importPending» и обрабатывается каждый
                # проход: раньше поиск запускался каждый раз, и фильм бесконечно
                # качал новые релизы. Предупреждаем и ищем один раз за TTL.
                marker = make_key("import-guard", key)
                if not cache.contains(marker):
                    cache.set("import-guard", marker, 1, GUARD_NOTICE_TTL)
                    with session_scope() as db:
                        notify.send(
                            db,
                            user_id=get_settings().default_user_id,
                            kind="download_error",
                            text=f"⚠️ Файл ниже профиля: {quality} — ищу другой релиз",
                            payload={"movie_id": movie_id},
                        )
                    try:
                        client.search_movie(movie_id)
                    except Exception:
                        log.warning("search after profile mismatch failed", exc_info=True)
                continue
            # Качество угадано по имени без тегов, размер его опровергает:
            # импортируем с высотой из размера, иначе Radarr сочтёт файл
            # ниже cutoff и снова начнёт искать релиз.
            files[0]["quality"] = replacement
            log.warning(
                "unparsed import: %s — качество %s не сходится с размером, импортирую как %s",
                files[0]["path"],
                quality,
                str((replacement.get("quality") or {}).get("name")),
            )
        try:
            client.manual_import(files)
        except Exception:
            log.warning("manual import failed for %s", files[0]["path"], exc_info=True)
            continue
        _recent[key] = stamp
        imported += 1
        log.info(
            "unparsed import queued: %s → movie %s",
            files[0]["path"],
            files[0]["movieId"],
        )
    return imported
