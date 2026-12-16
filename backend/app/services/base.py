from __future__ import annotations

import threading
import time
from typing import Any, Callable
from urllib.parse import quote

from ..cache import cache
from ..circuit import get_breaker
from ..config import get_settings
from ..http import UpstreamError


_memo: dict[str, tuple[float, Any]] = {}
_memo_locks: dict[str, threading.Lock] = {}
_memo_guard = threading.Lock()


def download_id_key(download_id: str) -> str:
    """Хеш торрента в том виде, в каком его ищет история Radarr/Sonarr.

    `DownloadRecord` хранит хеш в нижнем регистре, arr — в верхнем, а
    фильтр истории чувствителен к регистру.
    """
    wanted = str(download_id or "").strip()
    if len(wanted) == 40 and all(c in "0123456789abcdefABCDEF" for c in wanted):
        wanted = wanted.upper()
    return wanted


def indexer_from_history(data: Any) -> str | None:
    """Имя индексатора из записи истории arr (`data.indexer`)."""
    records = data.get("records") if isinstance(data, dict) else None
    for record in records or []:
        if not isinstance(record, dict):
            continue
        info = record.get("data")
        if not isinstance(info, dict):
            continue
        name = str(info.get("indexer") or "").strip()
        if name:
            return name
    return None


def memoized(key: str, ttl: float, loader: Callable[[], Any]) -> Any:
    """Короткий TTL-кэш в памяти процесса для частых опросов arr.

    В отличие от `cache` не пишет в SQLite: используется для очередей,
    списка сериалов и истории импортов, которые опрашиваются каждые
    несколько секунд, пока открыта страница «Загрузки».
    """
    now = time.monotonic()
    hit = _memo.get(key)
    if hit is not None and hit[0] > now:
        return hit[1]

    with _memo_guard:
        lock = _memo_locks.setdefault(key, threading.Lock())
    with lock:
        now = time.monotonic()
        hit = _memo.get(key)
        if hit is not None and hit[0] > now:
            return hit[1]
        value = loader()
        _memo[key] = (now + ttl, value)
        return value


def reset_memo() -> None:
    """Сброс перед тестами и после изменений в arr."""
    with _memo_guard:
        _memo.clear()
        _memo_locks.clear()


def cached_call(
    service: str,
    key: str,
    ttl: int,
    loader: Callable[[], Any],
    *,
    ttl_for: Callable[[Any], int] | None = None,
) -> Any:
    return cache.get_or_load(service, key, ttl, loader, ttl_for=ttl_for)


def guarded(service: str, fn: Callable[[], Any]) -> Any:
    return get_breaker(service).call(fn)


def image_url(path: str | None, size: str = "w500") -> str | None:
    """Картинка TMDb через наш прокси: CDN часто недоступен из домашней сети."""
    if not path:
        return None
    settings = get_settings()
    if path.startswith("http"):
        return path
    source = f"{settings.tmdb_image_base}/{size}{path}"
    return f"/api/images?url={quote(source, safe='')}"


# Карточки в сетках показываются шириной 230–300 px: w342 хватает с запасом,
# w500 остаётся для страницы тайтла. Один и тот же постер в двух размерах.
SMALL_POSTER_SIZE = "w342"


def poster_url(
    tmdb_id: int, poster_path: str | None, size: str = "w500"
) -> str | None:
    settings = get_settings()
    if settings.is_mock:
        return f"/api/mock/poster/{tmdb_id}.svg"
    return image_url(poster_path, size)


def poster_url_small(tmdb_id: int, poster_path: str | None) -> str | None:
    return poster_url(tmdb_id, poster_path, SMALL_POSTER_SIZE)


def is_upstream_unavailable(exc: Exception) -> bool:
    if isinstance(exc, UpstreamError):
        return True
    return False
