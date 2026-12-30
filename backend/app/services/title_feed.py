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
from . import library, previews

log = logging.getLogger(__name__)

SERVICE = "home"
# Карточка живёт долго: статические данные (описание, состав, коллекция,
# рекомендации) меняются редко, а живое состояние — медиатека, заявка,
# загрузка — пересчитывается на каждом чтении (_apply_live). Раньше свежесть
# была 2 минуты, и каждое открытие запускало пересборку через прокси TMDb.
FRESH_TTL = 24 * 3600
# Тайтл лежит в медиатеке — держим статическую часть неделю, пока её не
# сбросит действие, вебхук или удаление из медиатеки.
LIBRARY_TTL = 7 * 86400
# Протухшая копия: отдаётся мгновенно, пока в фоне собирается новая.
STALE_TTL = 30 * 86400
VERSION_TTL = 30 * 86400

_title_locks: dict[tuple[int, str], threading.Lock] = {}
_locks_guard = threading.Lock()
_inflight: set[tuple] = set()
_lock = threading.Lock()
# Одновременных сборок в фоне не больше четырёх: TMDb идёт через прокси,
# десяток параллельных запросов только удлиняет каждый из них.
_refresh_slots = threading.Semaphore(4)


def _title_lock(tmdb_id: int, media_type: str) -> threading.Lock:
    """Свой лок на тайтл: сборка одного фильма не держит остальные."""
    key = (int(tmdb_id), str(media_type))
    with _locks_guard:
        lock = _title_locks.get(key)
        if lock is None:
            lock = threading.Lock()
            _title_locks[key] = lock
        return lock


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
    ttl = LIBRARY_TTL if payload.get("in_library") else FRESH_TTL
    cache.set(SERVICE, _key("title", tmdb_id, media_type, profile), payload, ttl)
    cache.set(
        SERVICE, _key("title-last", tmdb_id, media_type, profile), payload, STALE_TTL
    )


def refresh(
    tmdb_id: int, quality_profile: str = "1080p_ru", media_type: str = "movie"
) -> int:
    with _title_lock(tmdb_id, media_type):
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
            with _refresh_slots:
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


def warm_library(pause: float = 0.5) -> int:
    """Готовит карточки всей медиатеки, чтобы открытие было мгновенным.

    Запускается ночью из воркера: обход идёт через прокси TMDb, поэтому
    между карточками пауза, а уже собранные пропускаются. Возвращает число
    собранных карточек.
    """
    from .jellyfin import iter_library, jellyfin

    try:
        snapshot = jellyfin().library()
    except Exception:
        log.warning("library warmup: jellyfin failed", exc_info=True)
        return 0

    built = 0
    for tmdb_id, media_type, _info in iter_library(snapshot):
        if isinstance(cache.get(_key("title", int(tmdb_id), media_type, "1080p_ru")), dict):
            continue
        if isinstance(
            cache.get(_key("title-last", int(tmdb_id), media_type, "1080p_ru")), dict
        ):
            continue
        try:
            refresh(int(tmdb_id), "1080p_ru", media_type)
            built += 1
        except Exception:
            log.warning("library warmup %s/%s failed", media_type, tmdb_id)
        time.sleep(pause)
    log.info("library warmup: %s cards built", built)
    return built


def detail_cached(
    db: Session,
    tmdb_id: int,
    quality_profile: str = "1080p_ru",
    media_type: str = "movie",
) -> dict[str, Any]:
    fresh = cache.get(_key("title", tmdb_id, media_type, quality_profile))
    if isinstance(fresh, dict):
        return _apply_live(db, fresh, quality_profile, media_type)

    stale = cache.get(_key("title-last", tmdb_id, media_type, quality_profile))
    if isinstance(stale, dict):
        _refresh_async(tmdb_id, quality_profile, media_type)
        return _apply_live(db, stale, quality_profile, media_type)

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

    # Тайтл сохранён: карточка из БД отдаётся сразу, TMDb догружается в фоне
    # (страница сама перечитывает её через partial). Раньше здесь был общий
    # build-лок и ожидание до 2 секунд — при нескольких открытиях подряд
    # запросы выстраивались в очередь на 6–9 секунд.
    _refresh_async(tmdb_id, quality_profile, media_type)
    return _quick_card(db, saved, quality_profile)


LIVE_FIELDS = (
    "in_library",
    "library_quality",
    "audio_tracks",
    "quality_matches_profile",
    "release_status",
    "request_state",
    "status",
    "action",
    "source",
    "jellyfin_url",
    "jellyfin_item_id",
)
# Эти поля зависят от снимка Jellyfin: если снимка нет, оставляем то, что
# в кэше, а не показываем «нет в медиатеке» на фильм из медиатеки.
LIBRARY_FIELDS = frozenset(
    {
        "in_library",
        "library_quality",
        "audio_tracks",
        "quality_matches_profile",
        "jellyfin_url",
        "jellyfin_item_id",
        "source",
    }
)


def _library_snapshot() -> dict[Any, Any]:
    from .jellyfin import (
        LIBRARY_CACHE_KIND,
        LIBRARY_STALE_CACHE_KIND,
        decode_library,
    )

    for kind in (
        LIBRARY_CACHE_KIND,
        LIBRARY_STALE_CACHE_KIND,
        "library",
        "library-last",
    ):
        snapshot = cache.get(make_key("jellyfin", kind))
        if isinstance(snapshot, dict):
            return decode_library(snapshot)
    return {}


def _apply_live(
    db: Session,
    payload: dict[str, Any],
    quality_profile: str,
    media_type: str,
) -> dict[str, Any]:
    """Пересчитать живое состояние карточки поверх статической копии.

    В карточке лежит и то, что меняется редко (описание, состав, коллекция),
    и то, что меняется каждую минуту: в медиатеке ли тайтл, какая заявка,
    какое действие предлагать. Статическую часть держим в кэше долго, живое
    считаем на каждом чтении — это несколько запросов к БД, единицы мс.
    """
    tmdb_id = int(payload.get("tmdb_id") or 0)
    if not tmdb_id:
        return payload
    title = db.scalar(
        select(Title).where(Title.tmdb_id == tmdb_id, Title.media_type == media_type)
    )
    if title is None:
        return payload
    snapshot = _library_snapshot()
    preflight = "ok" if payload.get("release_status") == "released" else "not_checked"
    source = str(payload.get("source") or "tmdb")
    if snapshot:
        source = (
            "library"
            if library.library_item(snapshot, tmdb_id, media_type) is not None
            else "tmdb"
        )
    try:
        card = library.build_card(
            db,
            title,
            quality_profile=quality_profile,
            library=snapshot,
            preflight=preflight,
            include_trailers=False,
            reason=str(payload.get("reason") or ""),
            source=source,
        )
    except Exception:
        log.warning("live card refresh failed for %s", tmdb_id, exc_info=True)
        return payload

    data = dict(payload)
    for field in LIVE_FIELDS:
        if field in LIBRARY_FIELDS and not snapshot and payload.get("in_library"):
            continue
        data[field] = getattr(card, field)
    if card.warning:
        data["warning"] = card.warning
    # превью появляется/исчезает асинхронно после ночной нарезки и удаления
    # из медиатеки, поэтому не кэшируем его вместе со статической карточкой
    data["preview_url"] = (
        previews.ready_url(db, tmdb_id, media_type) if card.in_library else None
    )
    return data


def _quick_card(db: Session, title: Title, quality_profile: str) -> dict[str, Any]:
    """Карточка из сохранённых данных, без TMDb.

    Может быть неполной (нет состава/рекомендаций, статус медиатеки по
    кэшу Jellyfin), зато открывается сразу; полную версию соберёт фон и
    положит в кэш для следующего открытия.
    """
    # только уже готовый снимок Jellyfin: строить библиотеку здесь нельзя,
    # иначе «быстрый» путь сам ждал бы сеть
    library_view = _library_snapshot()
    in_library = library.library_item(library_view, title.tmdb_id, title.media_type)
    card = library.build_card(
        db,
        title,
        quality_profile=quality_profile,
        library=library_view,
        preflight="not_checked",
        include_trailers=False,
        source="library" if in_library else "tmdb",
    )
    payload = card.model_dump()
    payload["partial"] = True
    payload["preview_url"] = (
        previews.ready_url(db, title.tmdb_id, title.media_type) if in_library else None
    )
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
