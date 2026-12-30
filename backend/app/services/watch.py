"""Синхронизация истории просмотра из Jellyfin.

Храним позицию и факт просмотра бессрочно — независимо от того, удалены
ли файлы и пересканирована ли медиатека.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..cache import cache, make_key
from ..config import get_settings
from ..db import session_scope
from ..http import UpstreamError, get_http
from ..models import Title, User, WatchProgress
from ..utils import utcnow
from .jellyfin import jellyfin

log = logging.getLogger(__name__)

TICKS = 10_000_000
# Титры занимают до 10%: завершённым считаем просмотр от 90%.
WATCHED_RATIO = 0.90
MIN_PROGRESS_RATIO = 0.03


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


def _all_items(
    client: Any, user_id: str, path: str, params: dict[str, Any], *, batch: int = 200
) -> list[dict[str, Any]]:
    """Обойти весь список по страницам: Resume легко превышает 50 записей."""
    result: list[dict[str, Any]] = []
    start = 0
    while True:
        page = _items(
            client,
            user_id,
            path,
            {**params, "Limit": batch, "StartIndex": start},
        )
        result.extend(page)
        if len(page) < batch:
            break
        start += len(page)
    return result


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
    key = make_key("jellyfin", "series-tmdb2", series_id)

    def load() -> int | None:
        # /Items/{id} у Jellyfin 10.10 отвечает 400; нужен путь через
        # пользователя, иначе TMDb-идентификатор сериала не находится.
        user = client._resolve_user()
        path = (
            f"/Users/{user}/Items/{series_id}"
            if user
            else f"/Items/{series_id}"
        )
        data = get_http().get_json(
            "jellyfin",
            client._url(path),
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


def _is_watched(played: bool, position: int, duration: int) -> bool:
    if played:
        return True
    return duration > 0 and position / duration >= WATCHED_RATIO


def _last_played(user_data: dict[str, Any]) -> datetime | None:
    raw = str(user_data.get("LastPlayedDate") or "")
    if not raw:
        return None
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
    return parsed


def _snapshot(
    db: Session, tmdb_id: int, media_type: str, item: dict[str, Any]
) -> tuple[str, int | None, str | None]:
    """Название/год/постер на момент просмотра — история должна пережить удаление."""
    row = db.scalar(
        select(Title).where(
            Title.tmdb_id == int(tmdb_id), Title.media_type == media_type
        )
    )
    if row is not None:
        return row.title, row.year, row.poster_path
    if media_type == "tv":
        name = str(item.get("SeriesName") or item.get("Name") or "")
        year = item.get("SeriesProductionYear") or item.get("ProductionYear")
    else:
        name = str(item.get("Name") or "")
        year = item.get("ProductionYear")
    try:
        parsed_year = int(year) if year else None
    except (TypeError, ValueError):
        parsed_year = None
    return name[:300], parsed_year, None


def _drop_stale(
    db: Session,
    user_id: str,
    episode_tmdb: int | None,
    series_tmdb: int,
    season: int,
    episode: int,
) -> None:
    """Убрать запись, созданную до исправления: эпизод как отдельный «сериал»."""
    if not episode_tmdb or int(episode_tmdb) == int(series_tmdb):
        return
    stale = db.scalar(
        select(WatchProgress).where(
            WatchProgress.user_id == user_id,
            WatchProgress.tmdb_id == int(episode_tmdb),
            WatchProgress.media_type == "tv",
            WatchProgress.season == season,
            WatchProgress.episode == episode,
        )
    )
    if stale is not None:
        db.delete(stale)


def _progress(
    db: Session,
    user_id: str,
    item: dict[str, Any],
    *,
    played_at: datetime | None = None,
) -> bool:
    media_type = "tv" if item.get("Type") == "Episode" else "movie"
    ids = item.get("ProviderIds") or {}
    episode_tmdb = int(ids.get("Tmdb") or 0) or None
    tmdb_id = episode_tmdb
    if media_type == "tv":
        # У серии свой TMDb id; для истории нужен id сериала, иначе каждый
        # эпизод становится отдельным «сериалом».
        tmdb_id = int((item.get("SeriesProviderIds") or {}).get("Tmdb") or 0) or None
        if not tmdb_id and item.get("SeriesId"):
            tmdb_id = _series_tmdb(jellyfin(), str(item["SeriesId"]))
    if not tmdb_id:
        return False

    season = int(item.get("ParentIndexNumber") or 0) if media_type == "tv" else 0
    episode = int(item.get("IndexNumber") or 0) if media_type == "tv" else 0
    user_data = item.get("UserData") or {}
    position = int(user_data.get("PlaybackPositionTicks") or 0) // TICKS
    duration = int(item.get("RunTimeTicks") or 0) // TICKS
    played = bool(user_data.get("Played"))
    watched = _is_watched(played, position, duration)
    last_played = _last_played(user_data) or played_at
    # PlayCount — только из Jellyfin: не выдумываем просмотр по позиции.
    play_count = int(user_data.get("PlayCount") or 0)
    title_text, year_text, poster_path = _snapshot(db, int(tmdb_id), media_type, item)

    ratio = (position / duration) if duration > 0 else 0.0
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
    if row is None and not watched and ratio < MIN_PROGRESS_RATIO:
        # открыли на пару секунд и закрыли — в историю не тащим
        return False
    if row is None:
        row = WatchProgress(
            user_id=user_id,
            tmdb_id=int(tmdb_id),
            media_type=media_type,
            season=season,
            episode=episode,
            position_seconds=max(0, position),
            duration_seconds=max(0, duration),
            play_count=play_count,
            title=title_text,
            year=year_text,
            poster_path=poster_path,
            watched=watched,
            last_played_at=last_played,
            watched_at=last_played if watched else None,
        )
        db.add(row)
        if media_type == "tv":
            _drop_stale(db, user_id, episode_tmdb, tmdb_id, season, episode)
        return True
    before = (
        row.position_seconds,
        row.duration_seconds,
        row.play_count,
        row.watched,
        row.title,
        row.year,
        row.poster_path,
        row.last_played_at,
        row.watched_at,
    )
    row.position_seconds = max(0, position)
    row.duration_seconds = max(0, duration) or row.duration_seconds
    row.play_count = play_count
    if last_played and (row.last_played_at is None or last_played > row.last_played_at):
        row.last_played_at = last_played
    if title_text:
        row.title = title_text
    if year_text:
        row.year = year_text
    if poster_path:
        row.poster_path = poster_path
    if watched and last_played:
        if row.watched_at is None or last_played > row.watched_at:
            row.watched_at = last_played
    row.watched = row.watched or watched
    after = (
        row.position_seconds,
        row.duration_seconds,
        row.play_count,
        row.watched,
        row.title,
        row.year,
        row.poster_path,
        row.last_played_at,
        row.watched_at,
    )
    # updated_at — время последнего изменения, а не каждого синка: иначе
    # старые записи выглядят так, будто их пересмотрели только что.
    if before != after:
        row.updated_at = now
    if media_type == "tv":
        _drop_stale(db, user_id, episode_tmdb, tmdb_id, season, episode)
    return True


def _cleanup_orphans(db: Session) -> int:
    """Удалить записи с TMDb id, который не является сериалом.

    Такие строки остались от старой синхронизации, когда за сериал
    принимался TMDb id эпизода. Они не имеют названия и не отображаются.
    """
    from .tmdb import tmdb

    ids = list(
        db.scalars(
            select(WatchProgress.tmdb_id)
            .where(WatchProgress.media_type == "tv", WatchProgress.title == "")
            .distinct()
        )
    )
    removed = 0
    for tmdb_id in ids:
        try:
            tmdb().details(int(tmdb_id), "tv")
            continue
        except UpstreamError as exc:
            if exc.status != 404:
                continue
        except Exception:
            continue
        removed += (
            db.query(WatchProgress)
            .filter(
                WatchProgress.media_type == "tv",
                WatchProgress.tmdb_id == int(tmdb_id),
            )
            .delete(synchronize_session=False)
        )
    return removed


def record_progress(item_id: str) -> bool:
    """Сразу обновить историю по элементу, прогресс которого только что сохранён.

    Не ждём 15-минутный sync: после выхода из плеера карточка и «История
    просмотра» должны сразу знать о просмотре и запросить оценку.
    """
    client = jellyfin()
    if client.mock or not client.enabled:
        return False
    jellyfin_id = client._resolve_user()
    if not jellyfin_id:
        return False
    try:
        item = get_http().get_json(
            "jellyfin",
            client._url(f"/Users/{jellyfin_id}/Items/{item_id}"),
            params={
                "Fields": (
                    "ProviderIds,UserData,SeriesProviderIds,RunTimeTicks,"
                    "ProductionYear,SeriesProductionYear,SeriesName"
                )
            },
            headers=client._headers,
        )
    except Exception:  # noqa: BLE001 — история не должна ломать плеер
        log.warning("watch record: item %s unavailable", item_id)
        return False
    if not isinstance(item, dict):
        return False
    media_type = "tv" if item.get("Type") == "Episode" else "movie"
    tmdb_id = 0
    if media_type == "tv":
        tmdb_id = int((item.get("SeriesProviderIds") or {}).get("Tmdb") or 0)
        if not tmdb_id and item.get("SeriesId"):
            tmdb_id = int(_series_tmdb(client, str(item["SeriesId"])) or 0)
    else:
        tmdb_id = int((item.get("ProviderIds") or {}).get("Tmdb") or 0)
    # POST UserData из плеера не пишет LastPlayedDate; время просмотра
    # фиксируем сами в момент сохранения прогресса.
    try:
        with session_scope() as db:
            user = db.scalar(
                select(User).where(User.jellyfin_user_id == str(jellyfin_id))
            )
            if user is None:
                user = User(
                    name="Jellyfin",
                    jellyfin_user_id=str(jellyfin_id),
                    role="user",
                )
                db.add(user)
                db.flush()
            saved = _progress(db, user.id, item, played_at=utcnow())
            db.commit()
        if tmdb_id:
            # Карточка сериала кэширует статусы серий на 30 с: после выхода
            # из плеера она должна увидеть прогресс сразу, без перезагрузки.
            try:
                cache.delete(make_key("jellyfin", "series-episodes", int(tmdb_id)))
            except Exception:
                log.debug("series episodes cache invalidation failed", exc_info=True)
        return saved
    except Exception:  # noqa: BLE001 — история не должна ломать плеер
        log.warning("watch record failed for %s", item_id, exc_info=True)
        return False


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
            items = _all_items(
                client,
                jellyfin_id,
                f"/Users/{jellyfin_id}/Items/Resume",
                {
                    "Recursive": "true",
                    "MediaTypes": "Video",
                    "Fields": fields,
                },
            ) + _all_items(
                client,
                jellyfin_id,
                f"/Users/{jellyfin_id}/Items",
                {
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
        _cleanup_orphans(db)
        db.commit()
    return saved
