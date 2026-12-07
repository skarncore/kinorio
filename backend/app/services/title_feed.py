"""Кэш готовой карточки фильма/сериала.

Страница тайтла собирает много данных: TMDb-бандл, состав, коллекцию,
рекомендации, проверку доступности. На NAS с HDD это десятки случайных
чтений на каждое открытие. Здесь готовая карточка лежит в `api_cache`:
запрос делает одно чтение, протухшую версию отдаём сразу и обновляем в фоне.

Действие, меняющее состояние конкретного тайтла (заявка, отмена, проверка),
сбрасывает версию только этого тайтла — остальные карточки остаются в кэше.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..cache import cache, make_key
from ..db import SessionLocal
from ..models import Title
from . import library

log = logging.getLogger(__name__)

SERVICE = "home"
FRESH_TTL = 2 * 60
STALE_TTL = 86400
VERSION_TTL = 30 * 86400

# Сколько ждём сборку холодной карточки, если тайтл уже сохранён в БД.
# Дольше — отдаём карточку из БД, а TMDb догружается в фоне.
COLD_WAIT = 2.0

_build_lock = threading.Lock()
_inflight: set[tuple] = set()
_lock = threading.Lock()


def _title_version_key(tmdb_id: int, media_type: str) -> str:
    return make_key(SERVICE, "title-version", media_type, int(tmdb_id))


def _title_version(tmdb_id: int, media_type: str) -> int:
    value = cache.get(_title_version_key(tmdb_id, media_type))
    return int(value) if isinstance(value, int) else 0


def invalidate(tmdb_id: int, media_type: str = "movie") -> None:
    """Сбрасывает кэш одной карточки — заявку создали или отменили."""
    key = _title_version_key(tmdb_id, media_type)
    cache.set(SERVICE, key, _title_version(tmdb_id, media_type) + 1, VERSION_TTL)


def _key(kind: str, tmdb_id: int, media_type: str, profile: str) -> str:
    return make_key(
        SERVICE,
        kind,
        _title_version(tmdb_id, media_type),
        int(tmdb_id),
        media_type,
        profile,
    )


def _build(
    db: Session, tmdb_id: int, quality_profile: str, media_type: str
) -> dict[str, Any]:
    detail = library.title_detail(db, tmdb_id, quality_profile, media_type)
    return detail.model_dump()


def _store(
    tmdb_id: int, media_type: str, profile: str, payload: dict[str, Any]
) -> None:
    cache.set(SERVICE, _key("title", tmdb_id, media_type, profile), payload, FRESH_TTL)
    cache.set(
        SERVICE, _key("title-last", tmdb_id, media_type, profile), payload, STALE_TTL
    )


def refresh(
    tmdb_id: int, quality_profile: str = "1080p_ru", media_type: str = "movie"
) -> int:
    with _build_lock:
        with SessionLocal() as db:
            payload = _build(db, tmdb_id, quality_profile, media_type)
        _store(tmdb_id, media_type, quality_profile, payload)
    return int(payload.get("tmdb_id") or tmdb_id)


def _refresh_async(tmdb_id: int, quality_profile: str, media_type: str) -> None:
    key = (int(tmdb_id), media_type, quality_profile)
    with _lock:
        if key in _inflight:
            return
        _inflight.add(key)

    def run() -> None:
        try:
            refresh(tmdb_id, quality_profile, media_type)
        except Exception:
            log.warning("title card refresh failed", exc_info=True)
        finally:
            with _lock:
                _inflight.discard(key)

    threading.Thread(target=run, name="title-feed", daemon=True).start()


def warm_trending(limit: int = 21, pause: float = 0.4) -> None:
    """Готовит карточки первых тайтлов главной, чтобы открытие было мгновенным.

    Сборка идёт в фоне: TMDb-бандл и дочерние карточки — сетевые вызовы.
    """
    from .home_feed import trending_cached

    with SessionLocal() as db:
        for media_type in ("movie", "tv"):
            try:
                cards = trending_cached(db, 21, 0, media_type)[:limit]
            except Exception:
                log.warning("title warmup: feed %s failed", media_type, exc_info=True)
                continue
            for card in cards:
                tmdb_id = int(card.get("tmdb_id") or 0)
                if not tmdb_id:
                    continue
                # собираем только то, чего ещё нет: суточную копию не трогаем,
                # иначе воркер будет пересобирать одни и те же карточки
                if isinstance(
                    cache.get(_key("title", tmdb_id, media_type, "1080p_ru")), dict
                ) or isinstance(
                    cache.get(
                        _key("title-last", tmdb_id, media_type, "1080p_ru")
                    ),
                    dict,
                ):
                    continue
                try:
                    refresh(tmdb_id, "1080p_ru", media_type)
                except Exception:
                    log.warning("title warmup %s/%s failed", media_type, tmdb_id)
                time.sleep(pause)


def detail_cached(
    db: Session,
    tmdb_id: int,
    quality_profile: str = "1080p_ru",
    media_type: str = "movie",
) -> dict[str, Any]:
    fresh = cache.get(_key("title", tmdb_id, media_type, quality_profile))
    if isinstance(fresh, dict):
        return fresh

    stale = cache.get(_key("title-last", tmdb_id, media_type, quality_profile))
    if isinstance(stale, dict):
        _refresh_async(tmdb_id, quality_profile, media_type)
        return stale

    with _build_lock:
        fresh = cache.get(_key("title", tmdb_id, media_type, quality_profile))
        if isinstance(fresh, dict):
            return fresh
        # Тайтла ещё нет в БД — без TMDb карточку не собрать, ждём.
        saved = db.scalar(
            select(Title).where(
                Title.tmdb_id == int(tmdb_id), Title.media_type == media_type
            )
        )
        if saved is None:
            payload = _build(db, tmdb_id, quality_profile, media_type)
            _store(tmdb_id, media_type, quality_profile, payload)
            return payload

    # Тайтл уже сохранён: не держим пользователя на медленном TMDb.
    _refresh_async(tmdb_id, quality_profile, media_type)
    deadline = time.monotonic() + COLD_WAIT
    while time.monotonic() < deadline:
        payload = cache.get(_key("title", tmdb_id, media_type, quality_profile))
        if isinstance(payload, dict):
            return payload
        time.sleep(0.15)
    return _quick_card(db, saved, quality_profile)


def _quick_card(db: Session, title: Title, quality_profile: str) -> dict[str, Any]:
    """Карточка из сохранённых данных, без TMDb.

    Может быть неполной (нет состава/рекомендаций, статус медиатеки по
    кэшу Jellyfin), зато открывается сразу; полную версию соберёт фон и
    положит в кэш для следующего открытия.
    """
    # только уже готовый снимок Jellyfin: строить библиотеку здесь нельзя,
    # иначе «быстрый» путь сам ждал бы сеть
    library_view: dict[int, Any] = {}
    snapshot = cache.get(make_key("jellyfin", "library"))
    if isinstance(snapshot, dict):
        library_view = {int(key): value for key, value in snapshot.items()}
    card = library.build_card(
        db,
        title,
        quality_profile=quality_profile,
        library=library_view,
        preflight="not_checked",
        include_trailers=False,
        source="tmdb",
    )
    payload = card.model_dump()
    payload["partial"] = True
    return payload


PREFETCH_COOLDOWN = 10 * 60
_prefetch_lock = threading.Lock()
_prefetched: dict[tuple[str, int], float] = {}
_prefetch_slots = threading.Semaphore(2)


def prefetch_bundle(tmdb_id: int, media_type: str = "movie") -> bool:
    """Прогреть TMDb-бандл карточки до того, как её откроют.

    Вызывается при наведении/фокусе на результат поиска: один тяжёлый
    запрос к TMDb уходит в фон, и страница фильма открывается из кэша.
    Повторы для одного тайтла — не чаще раза в 10 минут, одновременно
    не больше двух прогревов.
    """
    key = (media_type, int(tmdb_id))
    now = time.time()
    with _prefetch_lock:
        if now - _prefetched.get(key, 0.0) < PREFETCH_COOLDOWN:
            return False
        _prefetched[key] = now

    def run() -> None:
        with _prefetch_slots:
            try:
                from .tmdb import tmdb

                tmdb().title_bundle(int(tmdb_id), media_type=media_type)
            except Exception:
                log.debug("title prefetch failed for %s/%s", media_type, tmdb_id)

    threading.Thread(target=run, name="title-prefetch", daemon=True).start()
    return True
