"""Сторож очереди Radarr: снимает загрузки, качество которых профиль не разрешает.

Трекеры врут в названии: «BDRip 2160p» на 1.4 ГБ (реально 480p) или 480p под
видом 1080p. Radarr верит названию и качает, а реальное качество видно в
очереди — оно берётся из имени торрента. Такие загрузки снимаем, ставим в
блоклист (чтобы Radarr не взял их снова) и запускаем подбор заново — уже
через наш pick_release, который проверяет размер и разрешение.
"""

from __future__ import annotations

import logging
import threading
from typing import Any

from sqlalchemy import select

from ..cache import cache, make_key
from ..db import session_scope
from ..models import Title
from ..quality import quality_resolution, size_contradicts_quality
from .queue_import import _allowed_qualities
from .radarr import radarr

log = logging.getLogger(__name__)

# На одну загрузку — не чаще раза в час: если после снятия Radarr снова
# возьмёт ту же раздачу, второй раз мы её уже не трогаем (и не зациклимся).
GUARD_TTL = 3600
# За проход снимаем не больше пяти: очередь не должна «схлопываться» разом.
MAX_PER_PASS = 5
ACTIVE_STATUSES = ("downloading", "queued", "paused", "delay", "stalled")


def _quality_name(record: dict[str, Any]) -> str:
    return str(((record.get("quality") or {}).get("quality") or {}).get("name") or "")


def _min_resolution(allowed: set[str]) -> int:
    values: list[int] = []
    for name in allowed:
        tail = name.rsplit("-", 1)[-1].removesuffix("p")
        if tail.isdigit():
            values.append(int(tail))
    return min(values) if values else 1080


def _runtime(tmdb_id: int) -> int:
    if not tmdb_id:
        return 0
    try:
        with session_scope() as db:
            title = db.scalar(
                select(Title).where(
                    Title.tmdb_id == int(tmdb_id), Title.media_type == "movie"
                )
            )
            return int(title.runtime or 0) if title is not None else 0
    except Exception:
        return 0


def _ru_original(tmdb_id: int) -> bool:
    try:
        with session_scope() as db:
            title = db.scalar(
                select(Title).where(
                    Title.tmdb_id == int(tmdb_id), Title.media_type == "movie"
                )
            )
            return title is not None and str(title.original_language or "").lower() == "ru"
    except Exception:
        return False


def _recover(client: Any, movie_id: int, label: str, allowed: set[str], tmdb_id: int) -> None:
    """Подобрать нормальный релиз: тот же отбор, что у авто-поиска."""
    from . import auto_search

    try:
        auto_search._grab_best(
            client,
            movie_id,
            False,
            label,
            require_russian=not _ru_original(tmdb_id),
            min_resolution=_min_resolution(allowed),
        )
    except Exception:
        log.warning("queue guard: подбор релиза не удался для %s", label, exc_info=True)


def run(*, arr: Any | None = None) -> int:
    """Снять из очереди загрузки с качеством вне профиля. Возвращает число."""
    client = arr or radarr()
    if not client.enabled:
        return 0
    try:
        queue = client.queue()
    except Exception:
        log.warning("queue guard: очередь Radarr недоступна", exc_info=True)
        return 0

    removed = 0
    for record in queue:
        if removed >= MAX_PER_PASS:
            break
        if str(record.get("status") or "").lower() not in ACTIVE_STATUSES:
            continue
        movie = record.get("movie") or {}
        movie_id = int(record.get("movieId") or movie.get("id") or 0)
        profile_id = int(movie.get("qualityProfileId") or 0)
        quality = _quality_name(record)
        if not movie_id or not profile_id or not quality:
            continue
        try:
            allowed = _allowed_qualities(client, profile_id)
        except Exception:
            log.warning("queue guard: профиль %s недоступен", profile_id, exc_info=True)
            continue
        if not allowed or quality in allowed:
            continue
        # Качество ниже профиля, но размер ему противоречит: у раздачи нет
        # тегов в имени, и Radarr назначил низкое качество крупному файлу.
        # Снимать такую загрузку нельзя — это нормальный релиз.
        tmdb_id = int(movie.get("tmdbId") or 0)
        # Пропускаем проверку на 1080p и выше: такое качество Radarr берёт из
        # тегов раздачи, а не угадывает. Угаданные 720p/480p — как раз случай,
        # когда крупный релиз без тегов получает низкое качество.
        guessed_low = 0 < quality_resolution(quality) < 1080
        misparsed = guessed_low and size_contradicts_quality(
            int(record.get("size") or 0), quality, _runtime(tmdb_id)
        )
        if misparsed:
            skip_key = make_key("queue-guard", "skip", movie_id, quality)
            if not cache.contains(skip_key):
                cache.set("queue-guard", skip_key, 1, GUARD_TTL)
                log.warning(
                    "queue guard: пропускаю %s — размер %.1f ГБ не сходится с качеством %s",
                    str(record.get("title") or "")[:80],
                    int(record.get("size") or 0) / 2**30,
                    quality,
                )
            continue
        key = make_key("queue-guard", "movie", movie_id, quality)
        if cache.contains(key):
            continue
        record_id = int(record.get("id") or 0)
        if not record_id:
            continue
        try:
            client.remove_queue(record_id, blocklist=True)
        except Exception:
            log.warning(
                "queue guard: не удалось снять загрузку %s", record.get("title"), exc_info=True
            )
            continue
        cache.set("queue-guard", key, 1, GUARD_TTL)
        removed += 1
        label = str(movie.get("title") or record.get("title") or movie_id)
        log.warning(
            "queue guard: снял %s — качество %s не в профиле (%s)",
            label,
            quality,
            str(record.get("title") or "")[:80],
        )
        threading.Thread(
            target=_recover,
            args=(client, movie_id, label, allowed, tmdb_id),
            name="queue-guard-recover",
            daemon=True,
        ).start()
    return removed
