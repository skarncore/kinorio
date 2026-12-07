"""Синхронизация истории просмотра из Jellyfin.

Храним позицию и факт просмотра бессрочно — независимо от того, удалены
ли файлы и пересканирована ли медиатека.
"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..cache import cache, make_key
from ..config import get_settings
from ..db import session_scope
from ..http import UpstreamError, get_http
from ..models import User, WatchProgress
from ..utils import utcnow
from .jellyfin import jellyfin

log = logging.getLogger(__name__)

TICKS = 10_000_000


def _users(client: Any) -> list[dict[str, Any]]:
    if not client.enabled:
        return []
    try:
        data = get_http().get_json(
            "jellyfin", client._url("/Users"), headers=client._headers
        )
    except UpstreamError:
        return []
    return [item for item in data if isinstance(item, dict) and item.get("Id")] if isinstance(data, list) else []


def _items(client: Any, user_id: str, path: str, params: dict[str, Any]) -> list[dict[str, Any]]:
    try:
        data = get_http().get_json(
            "jellyfin", client._url(path), params=params, headers=client._headers
        )
    except UpstreamError:
        return []
    return data.get("Items") or [] if isinstance(data, dict) else []


def _ensure_user(db: Session, jf_user: dict[str, Any]) -> str:
    jellyfin_id = str(jf_user.get("Id"))
    row = db.scalar(select(User).where(User.jellyfin_user_id == jellyfin_id))
    if row is None:
        row = User(
            name=str(jf_user.get("Name") or "Jellyfin"),
            jellyfin_user_id=jellyfin_id,
            role="user",
        )
        db.add(row)
        db.flush()
    return row.id


def _series_tmdb(client: Any, series_id: str) -> int | None:
    key = make_key("jellyfin", "series-tmdb", series_id)

    def load() -> int | None:
        data = get_http().get_json(
            "jellyfin",
            client._url(f"/Items/{series_id}"),
            params={"Fields": "ProviderIds"},
            headers=client._headers,
        )
        ids = (data or {}).get("ProviderIds") or {}
        return int(ids.get("Tmdb") or 0) or None

    try:
        value = cache.get_or_load("jellyfin", key, 7 * 86400, load)
    except Exception:
        return None
    return int(value) if isinstance(value, int) else None


def _progress(db: Session, user_id: str, item: dict[str, Any]) -> bool:
    media_type = "tv" if item.get("Type") == "Episode" else "movie"
    ids = item.get("ProviderIds") or {}
    tmdb_id = int(ids.get("Tmdb") or 0) or None
    if media_type == "tv":
        tmdb_id = int((item.get("SeriesProviderIds") or {}).get("Tmdb") or 0) or tmdb_id
        if not tmdb_id and item.get("SeriesId"):
            tmdb_id = _series_tmdb(jellyfin(), str(item["SeriesId"]))
    if not tmdb_id:
        return False

    season = int(item.get("ParentIndexNumber") or 0) if media_type == "tv" else 0
    episode = int(item.get("IndexNumber") or 0) if media_type == "tv" else 0
    user_data = item.get("UserData") or {}
    position = int(user_data.get("PlaybackPositionTicks") or 0) // TICKS
    duration = int(item.get("RunTimeTicks") or 0) // TICKS
    watched = bool(user_data.get("Played"))

    row = db.scalar(
        select(WatchProgress).where(
            WatchProgress.user_id == user_id,
            WatchProgress.tmdb_id == int(tmdb_id),
            WatchProgress.media_type == media_type,
            WatchProgress.season == season,
            WatchProgress.episode == episode,
        )
    )
    now = utcnow()
    if row is None:
        row = WatchProgress(
            user_id=user_id,
            tmdb_id=int(tmdb_id),
            media_type=media_type,
            season=season,
            episode=episode,
            position_seconds=max(0, position),
            duration_seconds=max(0, duration),
            watched=watched,
            watched_at=now if watched else None,
        )
        db.add(row)
        return True
    row.position_seconds = max(0, position)
    row.duration_seconds = max(0, duration) or row.duration_seconds
    if watched and not row.watched:
        row.watched_at = now
    row.watched = row.watched or watched
    row.updated_at = now
    return True


def sync() -> int:
    """Обойти всех пользователей Jellyfin и обновить историю."""
    settings = get_settings()
    if settings.is_mock:
        return 0
    client = jellyfin()
    if not client.enabled:
        return 0
    saved = 0
    fields = "ProviderIds,UserData,SeriesProviderIds"
    with session_scope() as db:
        for jf_user in _users(client):
            user_id = _ensure_user(db, jf_user)
            jellyfin_id = str(jf_user["Id"])
            items = _items(
                client,
                jellyfin_id,
                f"/Users/{jellyfin_id}/Items/Resume",
                {
                    "Limit": 50,
                    "Recursive": "true",
                    "MediaTypes": "Video",
                    "Fields": fields,
                },
            ) + _items(
                client,
                jellyfin_id,
                f"/Users/{jellyfin_id}/Items",
                {
                    "Limit": 200,
                    "Recursive": "true",
                    "IncludeItemTypes": "Movie,Episode",
                    "Filters": "IsPlayed",
                    "SortBy": "DatePlayed",
                    "SortOrder": "Descending",
                    "Fields": fields,
                },
            )
            seen: set[tuple[int, str, int, int]] = set()
            for item in items:
                media_type = "tv" if item.get("Type") == "Episode" else "movie"
                season = int(item.get("ParentIndexNumber") or 0)
                episode = int(item.get("IndexNumber") or 0)
                ids = item.get("ProviderIds") or {}
                tmdb_id = int(ids.get("Tmdb") or 0) or None
                if media_type == "tv":
                    tmdb_id = (
                        int((item.get("SeriesProviderIds") or {}).get("Tmdb") or 0)
                        or tmdb_id
                    )
                if not tmdb_id:
                    continue
                key = (tmdb_id, media_type, season, episode)
                if key in seen:
                    continue
                seen.add(key)
                if _progress(db, user_id, item):
                    saved += 1
        db.commit()
    return saved
