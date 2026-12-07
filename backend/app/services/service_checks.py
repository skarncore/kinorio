"""Фоновая проверка сервисов, от которых зависит скачивание.

Два известных слабых места:

- qBittorrent после долгого простоя может ответить 403 на протухший SID;
- Sonarr в истории отдаёт только episodeId, и уведомления дочитывают серию
  через `/api/v3/episode/{id}` — если эндпоинт сломан, номер серии пропадёт.

Проверка ходит раз в 30 минут, пишет предупреждения в лог и складывает
результат в кэш для `/api/system/checks`.
"""

from __future__ import annotations

import logging
import time
from typing import Any

from sqlalchemy import select

from ..cache import cache, make_key
from ..config import get_settings
from ..db import session_scope
from ..http import UpstreamError
from ..models import MediaRequest, SeriesFollow
from ..utils import utcnow
from .qbittorrent import qbittorrent
from .sonarr import sonarr

log = logging.getLogger(__name__)

CACHE_SERVICE = "system"
CACHE_KEY = make_key("system", "service-checks")
TTL = 3600


def _qbittorrent() -> dict[str, Any]:
    client = qbittorrent()
    if not client.enabled:
        return {"ok": None, "message": "не настроен"}
    started = time.monotonic()
    try:
        limits = client.limits()
    except UpstreamError as exc:
        if exc.status == 403:
            # протухший SID: сбрасываем закэшированную куку и логинимся заново
            from . import qbittorrent as module

            module._cookie = None
            module._cookie_at = 0.0
            try:
                limits = client.limits()
            except Exception as retry_exc:
                return {
                    "ok": False,
                    "message": f"403, повторный логин не помог: {retry_exc}",
                    "latency_ms": int((time.monotonic() - started) * 1000),
                }
            return {
                "ok": True,
                "message": "SID перевыпущен после 403",
                "download_limit": limits.get("download"),
                "upload_limit": limits.get("upload"),
                "latency_ms": int((time.monotonic() - started) * 1000),
            }
        return {
            "ok": False,
            "message": str(exc),
            "latency_ms": int((time.monotonic() - started) * 1000),
        }
    except Exception as exc:
        return {
            "ok": False,
            "message": str(exc),
            "latency_ms": int((time.monotonic() - started) * 1000),
        }
    return {
        "ok": True,
        "download_limit": limits.get("download"),
        "upload_limit": limits.get("upload"),
        "latency_ms": int((time.monotonic() - started) * 1000),
    }


def _sample_series_id() -> int | None:
    with session_scope() as db:
        follow = db.scalar(
            select(SeriesFollow)
            .where(SeriesFollow.sonarr_id.isnot(None))
            .limit(1)
        )
        if follow is not None and follow.sonarr_id:
            return int(follow.sonarr_id)
        request = db.scalar(
            select(MediaRequest)
            .where(
                MediaRequest.target == "sonarr",
                MediaRequest.external_id.isnot(None),
            )
            .limit(1)
        )
        if request is None:
            return None
        try:
            return int(str(request.external_id))
        except (TypeError, ValueError):
            return None


def _sonarr_episode() -> dict[str, Any]:
    client = sonarr()
    if not client.enabled:
        return {"ok": None, "message": "не настроен"}
    series_id = _sample_series_id()
    if not series_id:
        return {"ok": None, "message": "нет сериалов для проверки"}
    started = time.monotonic()
    try:
        episodes = client.episodes(series_id)
        # обычные серии информативнее спецвыпусков (S00)
        regular = [
            item
            for item in episodes
            if item.get("id") and int(item.get("seasonNumber") or 0) > 0
        ]
        episode_id = next(
            (int(item["id"]) for item in (regular or episodes) if item.get("id")),
            None,
        )
        if not episode_id:
            return {"ok": None, "message": "у сериала нет серий"}
        info = client.episode(episode_id)
        if not info:
            return {
                "ok": False,
                "message": f"/api/v3/episode/{episode_id} вернул пусто",
                "latency_ms": int((time.monotonic() - started) * 1000),
            }
        return {
            "ok": True,
            "series_id": series_id,
            "episode": f"S{int(info.get('seasonNumber') or 0):02d}"
            f"E{int(info.get('episodeNumber') or 0):02d}",
            "latency_ms": int((time.monotonic() - started) * 1000),
        }
    except Exception as exc:
        return {
            "ok": False,
            "message": str(exc),
            "latency_ms": int((time.monotonic() - started) * 1000),
        }


def run() -> dict[str, Any]:
    settings = get_settings()
    if settings.is_mock:
        return {}
    result = {
        "checked_at": utcnow().isoformat(),
        "qbittorrent": _qbittorrent(),
        "sonarr_episode": _sonarr_episode(),
    }
    for name in ("qbittorrent", "sonarr_episode"):
        check = result.get(name) or {}
        if check.get("ok") is False:
            log.warning("service check %s failed: %s", name, check.get("message"))
    cache.set(CACHE_SERVICE, CACHE_KEY, result, TTL)
    return result


def latest() -> dict[str, Any] | None:
    value = cache.get(CACHE_KEY)
    return value if isinstance(value, dict) else None


def get(force: bool = False) -> dict[str, Any]:
    if not force:
        cached = latest()
        if cached is not None:
            return cached
    return run()
