"""Готовые ленты главной: собираются в фоне, страница только читает кэш.

На NAS с HDD каждый заход на главную раньше пересобирал тренды: до тридцати
проверок, столько же записей в `titles` и десятки чтений SQLite. Здесь
готовая лента собирается один раз (воркером или первым заходом) и лежит в
`api_cache`; запрос делает одно чтение.

Свежая копия живёт 30 минут, последняя удачная — неделю. Если свежая
протухла, отдаём последнюю и запускаем обновление в фоне, чтобы страница
не ждала TMDb.
"""

from __future__ import annotations

import logging
import threading
from typing import Any

from sqlalchemy.orm import Session

from ..cache import cache, make_key
from ..db import SessionLocal
from . import library

log = logging.getLogger(__name__)

SERVICE = "home"
FRESH_TTL = 30 * 60
STALE_TTL = 7 * 86400
# главная запрашивает 21 карточку каждого типа
DEFAULT_LIMIT = 21

_inflight: set[tuple[str, int, int]] = set()
_lock = threading.Lock()
# сборка карточек пишет в `titles` — два параллельных прохода дают гонку
_build_lock = threading.Lock()


def _key(kind: str, media_type: str, limit: int, offset: int) -> str:
    return make_key(SERVICE, kind + "-v2", media_type, int(limit), int(offset))


def _build(db: Session, media_type: str, limit: int, offset: int) -> list[dict[str, Any]]:
    cards = library.trending(db, limit, offset, media_type=media_type)
    return [card.model_dump() for card in cards]


def _store(media_type: str, limit: int, offset: int, payload: list[dict[str, Any]]) -> None:
    cache.set(SERVICE, _key("trending", media_type, limit, offset), payload, FRESH_TTL)
    cache.set(
        SERVICE, _key("trending-last", media_type, limit, offset), payload, STALE_TTL
    )


def refresh(media_type: str = "movie", limit: int = DEFAULT_LIMIT, offset: int = 0) -> int:
    """Пересобирает ленту и обновляет кэш. Возвращает число карточек."""
    with _build_lock:
        with SessionLocal() as db:
            payload = _build(db, media_type, limit, offset)
        _store(media_type, limit, offset, payload)
    return len(payload)


def warm() -> None:
    """Фоновая сборка обеих лент — вызывается воркером и на старте."""
    for media_type in ("movie", "tv"):
        try:
            count = refresh(media_type, DEFAULT_LIMIT, 0)
            log.info("home feed %s refreshed: %s cards", media_type, count)
        except Exception:
            log.warning("home feed %s refresh failed", media_type, exc_info=True)


def _refresh_async(media_type: str, limit: int, offset: int) -> None:
    key = (media_type, int(limit), int(offset))
    with _lock:
        if key in _inflight:
            return
        _inflight.add(key)

    def run() -> None:
        try:
            refresh(media_type, limit, offset)
        except Exception:
            log.warning("home feed refresh failed", exc_info=True)
        finally:
            with _lock:
                _inflight.discard(key)

    threading.Thread(target=run, name="home-feed", daemon=True).start()


def trending_cached(
    db: Session,
    limit: int = 5,
    offset: int = 0,
    media_type: str = "movie",
) -> list[dict[str, Any]]:
    """Лента трендов из кэша; TMDb и запись в БД — только при холодном старте."""
    fresh = cache.get(_key("trending", media_type, limit, offset))
    if isinstance(fresh, list):
        return fresh

    stale = cache.get(_key("trending-last", media_type, limit, offset))
    if isinstance(stale, list):
        # страница не ждёт TMDb: отдаём прошлую версию, обновляем в фоне
        _refresh_async(media_type, limit, offset)
        return stale

    # совсем пусто (первый запуск) — собираем синхронно, дальше только кэш
    with _build_lock:
        # пока ждали блокировку, ленту мог собрать воркер
        fresh = cache.get(_key("trending", media_type, limit, offset))
        if isinstance(fresh, list):
            return fresh
        payload = _build(db, media_type, limit, offset)
        _store(media_type, limit, offset, payload)
        return payload
