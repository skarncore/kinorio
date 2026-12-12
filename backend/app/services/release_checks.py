from __future__ import annotations

import logging
import threading
import time
from typing import Any

from ..cache import cache, make_key
from ..config import get_settings
from ..preflight import run_preflight
from ..quality import parse_release_title
from . import auto_search
from .downloads import human_bytes, human_seconds

log = logging.getLogger(__name__)

CACHE_SERVICE = "prowlarr"
DEFAULT_PROFILE = "1080p_ru"


def _key(media_type: str, tmdb_id: int) -> str:
    return make_key("prowlarr", "calendar-release", media_type, int(tmdb_id))


def cached_check(media_type: str, tmdb_id: int) -> dict[str, Any] | None:
    """Результат последней проверки релиза из кэша (без обращения к индексаторам)."""
    value = cache.get(_key(media_type, tmdb_id))
    return value if isinstance(value, dict) else None


def drop_cached_check(media_type: str, tmdb_id: int) -> None:
    """Сбросить суточный кэш проверки: следующий проход ищет заново."""
    cache.delete(_key(media_type, tmdb_id))


_inflight: set[tuple[str, int]] = set()
_inflight_lock = threading.Lock()


def ensure_check_async(
    *,
    media_type: str,
    tmdb_id: int,
    title: str,
    year: int | None,
    original_title: str | None = None,
    in_library: bool = False,
    quality_profile: str | None = None,
) -> bool:
    """Фоновая проверка при открытии карточки: одна на фильм раз в сутки.

    Кэш наполняет и ночной проход, но фильм может попасть в тренды уже
    после него — тогда бейдж «озвучка не проверена» висел бы до утра.
    """
    settings = get_settings()
    if settings.is_mock or not settings.calendar_check_enabled:
        return False
    if in_library or cached_check(media_type, tmdb_id):
        return False
    key = (str(media_type), int(tmdb_id))
    with _inflight_lock:
        if key in _inflight:
            return False
        _inflight.add(key)

    def run() -> None:
        try:
            check_title(
                media_type=media_type,
                tmdb_id=int(tmdb_id),
                title=title,
                year=year,
                original_title=original_title,
                quality_profile=quality_profile or DEFAULT_PROFILE,
                in_library=in_library,
            )
        except Exception:
            log.exception("release check failed for %s/%s", media_type, tmdb_id)
        finally:
            with _inflight_lock:
                _inflight.discard(key)

    threading.Thread(
        target=run, name=f"release-check-{media_type}-{tmdb_id}", daemon=True
    ).start()
    return True


def check_title(
    *,
    media_type: str,
    tmdb_id: int,
    title: str,
    year: int | None,
    original_title: str | None = None,
    quality_profile: str = DEFAULT_PROFILE,
    in_library: bool = False,
    force: bool = False,
) -> dict[str, Any] | None:
    """Один поиск по индексаторам с сохранением результата на сутки.

    force=True — обойти кэш Prowlarr и результат preflight: кнопка
    «Проверить сейчас» на странице тайтла.
    """
    try:
        alt_titles: list[str] = []
        try:
            from .tmdb import tmdb

            english = tmdb().english_title(int(tmdb_id), media_type)
            if english:
                alt_titles.append(english)
        except Exception:
            # без английского названия проверка всё равно продолжится
            log.warning("english title failed for %s/%s", media_type, tmdb_id, exc_info=True)
            alt_titles = []
        results = run_preflight(
            [
                {
                    "tmdb_id": int(tmdb_id),
                    "title": title,
                    "original_title": original_title,
                    "alt_titles": alt_titles,
                    "year": year,
                    "media_type": media_type,
                    "in_library": in_library,
                }
            ],
            quality_profile,
            budget=1,
            concurrency=1,
            jitter_ms=0,
            force=force,
        )
    except Exception:
        log.exception("release check failed for %s/%s", media_type, tmdb_id)
        return None
    outcome = results.get(int(tmdb_id))
    if outcome is None:
        return None
    info = outcome.release_info or {}
    release = outcome.release or {}
    settings = get_settings()
    size = float(release.get("size") or 0)
    limit_mbps = float(settings.download_speed_limit_mbps or 0)
    eta = int(size / (limit_mbps * 1_000_000 / 8)) if size and limit_mbps else None
    def _option(raw: dict) -> dict:
        parsed = parse_release_title(str(raw.get("title") or ""))
        item_size = float(raw.get("size") or 0)
        item_eta = (
            int(item_size / (limit_mbps * 1_000_000 / 8))
            if item_size and limit_mbps
            else None
        )
        return {
            "title": raw.get("title"),
            "indexer": raw.get("indexer"),
            "seeders": int(raw["seeders"]) if raw.get("seeders") is not None else None,
            "size_human": human_bytes(item_size) if item_size else None,
            "eta_human": human_seconds(item_eta),
            "resolution": parsed.resolution_label,
            "hdr": parsed.hdr,
            "codec": parsed.codec,
            "bit_depth": parsed.bit_depth,
            "audio_codec": parsed.audio_codec,
            "audio_channels": parsed.audio_channels,
            "audio_kind": parsed.audio_kind,
            "studio": parsed.studio,
            "subtitles": parsed.subtitles,
            "edition": parsed.edition,
            "cam": parsed.cam,
            "source": parsed.source,
            "audio_language": parsed.audio_language,
            "size_bytes": int(item_size) or None,
            "download_url": raw.get("downloadUrl"),
        }

    payload = {
        "state": outcome.state,
        "title": release.get("title"),
        "resolution": info.get("resolution_label"),
        "hdr": bool(info.get("hdr")),
        "audio_language": info.get("audio_language"),
        "source": info.get("source"),
        "indexer": release.get("indexer"),
        "seeders": int(release["seeders"]) if release.get("seeders") is not None else None,
        "size_bytes": int(size) or None,
        "size_human": human_bytes(size) if size else None,
        "eta_seconds": eta,
        "eta_human": human_seconds(eta),
        "speed_limit_mbps": settings.download_speed_limit_mbps,
        "codec": info.get("codec"),
        "bit_depth": info.get("bit_depth"),
        "audio_codec": info.get("audio_codec"),
        "audio_channels": info.get("audio_channels"),
        "audio_kind": info.get("audio_kind"),
        "studio": info.get("studio"),
        "subtitles": info.get("subtitles"),
        "edition": list(info.get("edition") or []),
        "cam": bool(info.get("cam")),
        "release_group": info.get("release_group"),
        "download_url": release.get("downloadUrl"),
        "releases": [
            _option(raw) for raw in (getattr(outcome, "all_releases", None) or [])[:20]
        ],
        "checked_at": int(time.time()),
    }
    ttl = get_settings().calendar_check_ttl
    if outcome.state == "unavailable":
        # сбой индексатора не должен «залипать» на сутки: пробуем снова
        # через 10 минут, иначе бейдж стоит «не проверена» до завтра
        ttl = min(ttl, 600)
    cache.set(CACHE_SERVICE, _key(media_type, tmdb_id), payload, ttl)

    try:
        from ..db import SessionLocal
        from . import diagnostics

        with SessionLocal() as db:
            diagnostics.record_release_outcome(
                db,
                tmdb_id=int(tmdb_id),
                media_type=media_type,
                title_name=title,
                state=outcome.state,
                warning=outcome.warning,
                profile=quality_profile,
                indexer=str(release.get("indexer") or "") or None,
                release_count=len(payload.get("releases") or []),
                dropped=getattr(outcome, "dropped", None) or [],
                indexers=getattr(outcome, "indexers", None) or [],
            )
    except Exception:
        log.warning("diagnostics: release outcome not saved", exc_info=True)

    # Проверка нашла релиз — если по тайтлу висит заявка, запускаем поиск
    # в Radarr/Sonarr. Кэш preflight при этом не трогаем.
    if outcome.state in ("ok", "quality_unknown"):
        try:
            auto_search.consider(
                media_type=media_type,
                tmdb_id=int(tmdb_id),
                release_title=str(release.get("title") or ""),
                releases=payload.get("releases") or [],
                force=force,
            )
        except Exception:
            log.exception("auto search failed for %s/%s", media_type, tmdb_id)
    return payload
