"""Кэш календаря релизов.

Сборка календаря обращается к TMDb (discover + детали) и Jellyfin, поэтому
на NAS первый запрос после истечения кэша ощутимо ждёт сеть. Здесь готовая
лента лежит в `api_cache`: свежая копия — 6 часов, последняя удачная —
неделя. Протухшую отдаём сразу и обновляем в фоне.
"""

from __future__ import annotations

import logging
import threading
from typing import Any

from ..cache import cache, make_key
from . import library

log = logging.getLogger(__name__)

SERVICE = "home"
FRESH_TTL = 6 * 3600
STALE_TTL = 7 * 86400

_build_lock = threading.Lock()
_inflight: set[tuple] = set()
_lock = threading.Lock()

# параметры, которые запрашивает страница календаря
WARM_TARGETS: tuple[tuple[str, int, int], ...] = (
    ("all", 365, 60),
    ("movie", 365, 60),
    ("tv", 365, 60),
)


def _key(kind: str, media_type: str, days: int, limit: int) -> str:
    return make_key(SERVICE, kind + "-v2", "calendar", media_type, int(days), int(limit))


def _store(
    media_type: str, days: int, limit: int, payload: list[dict[str, Any]]
) -> None:
    cache.set(SERVICE, _key("calendar", media_type, days, limit), payload, FRESH_TTL)
    cache.set(
        SERVICE, _key("calendar-last", media_type, days, limit), payload, STALE_TTL
    )


def refresh(media_type: str = "all", days: int = 180, limit: int = 24) -> int:
    with _build_lock:
        payload = library.calendar(media_type, days, limit)
        _store(media_type, days, limit, payload)
    return len(payload)


def warm() -> None:
    for media_type, days, limit in WARM_TARGETS:
        try:
            count = refresh(media_type, days, limit)
            log.info("calendar %s refreshed: %s items", media_type, count)
        except Exception:
            log.warning("calendar %s refresh failed", media_type, exc_info=True)


def _refresh_async(media_type: str, days: int, limit: int) -> None:
    key = (media_type, int(days), int(limit))
    with _lock:
        if key in _inflight:
            return
        _inflight.add(key)

    def run() -> None:
        try:
            refresh(media_type, days, limit)
        except Exception:
            log.warning("calendar refresh failed", exc_info=True)
        finally:
            with _lock:
                _inflight.discard(key)

    threading.Thread(target=run, name="calendar-feed", daemon=True).start()


def calendar_cached(
    media_type: str = "all", days: int = 180, limit: int = 24
) -> list[dict[str, Any]]:
    fresh = cache.get(_key("calendar", media_type, days, limit))
    if isinstance(fresh, list):
        return fresh

    stale = cache.get(_key("calendar-last", media_type, days, limit))
    if isinstance(stale, list):
        _refresh_async(media_type, days, limit)
        return stale

    with _build_lock:
        fresh = cache.get(_key("calendar", media_type, days, limit))
        if isinstance(fresh, list):
            return fresh
        payload = library.calendar(media_type, days, limit)
        _store(media_type, days, limit, payload)
        return payload
