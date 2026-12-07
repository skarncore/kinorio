"""Наблюдение за доступностью индексатора и расписание включения.

Раз в 30 минут проверяем выбранный индексатор из `TORZNAB_INDEXERS`
через официальный test-эндпоинт Prowlarr (он логинится и делает пробный
поиск), результат пишем в базу. По этим данным строится карта доступности
по часам.

Опционально индексатор включается только в заданные часы: воркер раз в
5 минут сверяет текущий час с настройками и переключает флаг `enable`
в Prowlarr.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import delete, select

from .. import torznab_config
from ..config import get_settings
from ..db import session_scope
from ..models import IndexerCheck
from ..utils import utcnow
from .prowlarr import prowlarr

log = logging.getLogger(__name__)

MSK = timezone(timedelta(hours=3))
RETENTION_DAYS = 30


def schedule_allows(hour: int, start: int, end: int) -> bool:
    """Попадает ли час в окно; end <= start означает «через полночь»."""
    start = max(0, min(23, int(start)))
    end = max(0, min(24, int(end)))
    if start == end:
        return True
    if start < end:
        return start <= hour < end
    return hour >= start or hour < end


def check_now(indexer: str | None = None) -> dict[str, Any]:
    settings = get_settings()
    config = (
        torznab_config.by_slug(indexer)
        if indexer
        else torznab_config.watch_indexer()
    )
    if config is None:
        now = utcnow()
        return {
            "indexer": indexer or "",
            "label": "",
            "ok": False,
            "checked_at": now.isoformat(),
            "message": "indexer not configured",
        }
    indexer_id = int(config.indexer_id)
    if settings.is_mock:
        ok, message = False, "mock"
    else:
        ok, message = prowlarr().test_indexer(indexer_id)

    now = utcnow()
    with session_scope() as db:
        db.add(
            IndexerCheck(
                indexer=config.slug, checked_at=now, ok=ok, message=message
            )
        )
        db.execute(
            delete(IndexerCheck).where(
                IndexerCheck.checked_at < now - timedelta(days=RETENTION_DAYS)
            )
        )
        db.commit()

    log.info(
        "indexer %s: %s %s", config.slug, "ok" if ok else "fail", message or ""
    )
    return {
        "indexer": config.slug,
        "label": config.channel_title,
        "ok": ok,
        "checked_at": now.isoformat(),
        "message": message,
    }


def _disabled_till(indexer_id: int) -> datetime | None:
    try:
        status = prowlarr().indexer_status()
    except Exception:
        return None
    for item in status:
        if int(item.get("indexerId") or 0) != int(indexer_id):
            continue
        raw = item.get("disabledTill")
        if not isinstance(raw, str):
            return None
        try:
            parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            return None
        return parsed.astimezone(timezone.utc)
    return None


def apply_schedule() -> bool | None:
    """Включить/выключить индексатор по расписанию. None — не трогали."""
    settings = get_settings()
    config = torznab_config.watch_indexer()
    if (
        config is None
        or settings.is_mock
        or not settings.indexer_schedule_enabled
    ):
        return None
    indexer_id = int(config.indexer_id)
    hour = datetime.now(MSK).hour
    allowed = schedule_allows(
        hour, settings.indexer_hours_start, settings.indexer_hours_end
    )
    if allowed:
        disabled = _disabled_till(indexer_id)
        if disabled is not None and disabled > datetime.now(timezone.utc):
            # Prowlarr сам отложил индексер после ошибки — не спорим с ним
            return None
    try:
        changed = prowlarr().set_indexer_enabled(indexer_id, allowed)
    except Exception:
        log.warning("indexer schedule apply failed", exc_info=True)
        return None
    if changed:
        log.info(
            "indexer %s schedule: enable=%s (час %s)",
            config.slug,
            allowed,
            hour,
        )
    return changed


def _schedule_view() -> dict[str, Any]:
    settings = get_settings()
    return {
        "enabled": bool(settings.indexer_schedule_enabled),
        "start": int(settings.indexer_hours_start),
        "end": int(settings.indexer_hours_end),
    }


def summary(days: int = 7) -> dict[str, Any]:
    settings = get_settings()
    config = torznab_config.watch_indexer()
    now = datetime.now(MSK)
    since = utcnow() - timedelta(days=days)
    if config is None:
        return {
            "indexer": "",
            "label": "",
            "enabled": None,
            "last": None,
            "uptime_24h": None,
            "uptime_period": None,
            "checks_period": 0,
            "days": [
                {"date": (now - timedelta(days=offset)).date().isoformat(),
                 "hours": [[0, 0] for _ in range(24)]}
                for offset in range(days - 1, -1, -1)
            ],
            "schedule": _schedule_view(),
        }
    indexer_id = int(config.indexer_id)
    slug = config.slug

    with session_scope() as db:
        rows = db.scalars(
            select(IndexerCheck)
            .where(
                IndexerCheck.indexer == slug,
                IndexerCheck.checked_at >= since,
            )
            .order_by(IndexerCheck.checked_at)
        ).all()

    buckets: dict[tuple[str, int], list[int]] = {}
    for row in rows:
        local = row.checked_at.replace(tzinfo=timezone.utc).astimezone(MSK)
        key = (local.date().isoformat(), local.hour)
        bucket = buckets.setdefault(key, [0, 0])
        bucket[1] += 1
        if row.ok:
            bucket[0] += 1

    calendar: list[dict[str, Any]] = []
    total_ok = total = 0
    for offset in range(days - 1, -1, -1):
        day = (now - timedelta(days=offset)).date().isoformat()
        hours = []
        for hour in range(24):
            ok, count = buckets.get((day, hour), [0, 0])
            hours.append([ok, count])
            total_ok += ok
            total += count
        calendar.append({"date": day, "hours": hours})

    last = rows[-1] if rows else None
    day_ago = utcnow() - timedelta(hours=24)
    day_rows = [row for row in rows if row.checked_at >= day_ago]
    day_ok = sum(1 for row in day_rows if row.ok)

    enabled: bool | None = None
    if not settings.is_mock:
        try:
            enabled = bool(prowlarr().indexer(indexer_id).get("enable"))
        except Exception:
            enabled = None

    return {
        "indexer": slug,
        "label": config.channel_title,
        "enabled": enabled,
        "last": (
            {
                "checked_at": last.checked_at.replace(tzinfo=timezone.utc)
                .astimezone(MSK)
                .isoformat(),
                "ok": bool(last.ok),
                "message": last.message,
            }
            if last
            else None
        ),
        "uptime_24h": round(day_ok / len(day_rows), 4) if day_rows else None,
        "uptime_period": round(total_ok / total, 4) if total else None,
        "checks_period": total,
        "days": calendar,
        "schedule": _schedule_view(),
    }
