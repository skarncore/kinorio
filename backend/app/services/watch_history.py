"""История просмотра для интерфейса: фильмы и сезоны сериалов."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Rating, RatingPrompt, WatchProgress
from ..utils import utcnow
from .base import poster_url, poster_url_small
from .tmdb import tmdb

LOCAL_USER = "local"
SNOOZE_DAYS = 7
WATCHED_RATIO = 0.90
# Случайное открытие на несколько секунд не считаем «начатым просмотром».
MIN_PROGRESS_RATIO = 0.03


def ensure_local_user(db: Session) -> str:
    """Оценки и подсказки живут на локальном пользователе интерфейса."""
    from ..models import User

    row = db.get(User, LOCAL_USER)
    if row is None:
        db.add(User(id=LOCAL_USER, name="local", role="admin"))
        db.commit()
    return LOCAL_USER


def _ratio(position: int, duration: int) -> float:
    if duration <= 0:
        return 0.0
    return max(0.0, min(1.0, position / duration))


def _rating(db: Session, tmdb_id: int, media_type: str, season: int) -> int | None:
    row = db.scalar(
        select(Rating).where(
            Rating.user_id == LOCAL_USER,
            Rating.tmdb_id == int(tmdb_id),
            Rating.media_type == media_type,
            Rating.season == int(season),
        )
    )
    return int(row.value) if row is not None else None


def _fallback_meta(
    tmdb_id: int,
    media_type: str,
    title: str,
    year: int | None,
    poster: str | None,
) -> tuple[str, int | None, str | None]:
    """Добрать название/год/постер из TMDb, если снимка ещё нет."""
    if title and poster:
        return title, year, poster
    try:
        info = tmdb().details(int(tmdb_id), media_type)
    except Exception:
        return title, year, poster
    return (
        title or str(info.get("title") or ""),
        year if year is not None else info.get("year"),
        poster or info.get("poster_path"),
    )


def _snapshot(rows: list[WatchProgress]) -> tuple[str, int | None, str | None]:
    for row in sorted(rows, key=lambda item: item.updated_at, reverse=True):
        if row.title or row.poster_path:
            return row.title or "", row.year, row.poster_path
    return "", None, None


def _movie(db: Session, tmdb_id: int, rows: list[WatchProgress]) -> dict[str, Any]:
    latest = max(rows, key=lambda item: item.updated_at)
    progress = max((_ratio(row.position_seconds, row.duration_seconds) for row in rows), default=0.0)
    plays = max((row.play_count or 0) for row in rows)
    # PlayCount > 0 — фильм уже досматривали раньше; сейчас может идти пересмотр.
    # row.watched не используем: он мог быть выставлен по старому порогу 85%.
    watched = plays > 0 or progress >= WATCHED_RATIO
    if watched:
        # при пересмотре показываем текущую попытку, иначе — 100%
        progress = progress if 0.01 < progress < WATCHED_RATIO else 1.0
    title, year, poster = _snapshot(rows)
    title, year, poster = _fallback_meta(int(tmdb_id), "movie", title, year, poster)
    watched_at = max(
        (row.watched_at for row in rows if row.watched_at is not None), default=None
    )
    last_played = max(
        (row.last_played_at for row in rows if row.last_played_at is not None),
        default=None,
    )
    if watched and watched_at is None:
        # не подставляем время синхронизации: это не дата просмотра
        watched_at = last_played
    last_activity = max(
        (value for value in (watched_at, last_played) if value is not None),
        default=None,
    )
    if last_activity is None:
        # Старые записи, сохранённые через POST UserData, пришли из Jellyfin
        # без LastPlayedDate: показываем время последней локальной фиксации.
        last_activity = latest.updated_at
    return {
        "tmdb_id": int(tmdb_id),
        "media_type": "movie",
        "season": 0,
        "title": title,
        "year": year,
        "poster_url": poster_url(int(tmdb_id), poster),
        "poster_url_small": poster_url_small(int(tmdb_id), poster),
        "watched": watched,
        "progress": round(progress, 4),
        "watched_at": watched_at,
        "last_played_at": last_played,
        "last_activity_at": last_activity,
        "updated_at": latest.updated_at,
        "play_count": plays,
        "rating": _rating(db, int(tmdb_id), "movie", 0),
        "episodes_total": None,
        "episodes_watched": None,
        "last_position_seconds": latest.position_seconds,
        "duration_seconds": latest.duration_seconds,
    }


def _season_total(tmdb_id: int, season: int, rows: list[WatchProgress]) -> int:
    try:
        episodes = tmdb().season(int(tmdb_id), int(season))
    except Exception:
        episodes = []
    if episodes:
        return len(episodes)
    return max((row.episode for row in rows), default=0)


def _season(db: Session, tmdb_id: int, season: int, rows: list[WatchProgress]) -> dict[str, Any]:
    total = _season_total(tmdb_id, season, rows)
    def is_watched(row: WatchProgress) -> bool:
        ratio = _ratio(row.position_seconds, row.duration_seconds)
        return bool(row.watched) or (row.play_count or 0) > 0 or ratio >= WATCHED_RATIO

    watched_rows = [row for row in rows if is_watched(row)]
    partial = 0.0
    for row in rows:
        if not is_watched(row):
            partial = max(partial, _ratio(row.position_seconds, row.duration_seconds))
    watched_count = len(watched_rows)
    if total:
        progress = min(1.0, (watched_count + partial) / total)
    else:
        progress = 1.0 if watched_rows else partial
    watched = bool(total) and watched_count >= total
    if not watched and total and len(rows) >= total:
        # сезон уже проходили раньше, сейчас может идти пересмотр
        watched = all(is_watched(row) for row in rows)
    if watched:
        progress = 1.0
    title, year, poster = _snapshot(rows)
    title, year, poster = _fallback_meta(int(tmdb_id), "tv", title, year, poster)
    latest = max(rows, key=lambda item: item.updated_at)
    watched_at = max(
        (row.watched_at for row in rows if row.watched_at is not None), default=None
    )
    last_played = max(
        (row.last_played_at for row in rows if row.last_played_at is not None),
        default=None,
    )
    if watched and watched_at is None:
        watched_at = last_played
    last_activity = max(
        (value for value in (watched_at, last_played) if value is not None),
        default=None,
    )
    if last_activity is None:
        # см. _movie: у старых записей Jellyfin не отдал LastPlayedDate.
        last_activity = latest.updated_at
    play_count = min((row.play_count or 1) for row in rows) if watched else 0
    return {
        "tmdb_id": int(tmdb_id),
        "media_type": "tv",
        "season": int(season),
        "title": title or f"TMDb {tmdb_id}",
        "year": year,
        "poster_url": poster_url(int(tmdb_id), poster),
        "poster_url_small": poster_url_small(int(tmdb_id), poster),
        "watched": watched,
        "progress": round(progress, 4),
        "watched_at": watched_at,
        "last_played_at": last_played,
        "last_activity_at": last_activity,
        "updated_at": latest.updated_at,
        "play_count": play_count,
        "rating": _rating(db, int(tmdb_id), "tv", season),
        "episodes_total": total or None,
        "episodes_watched": watched_count,
        "last_position_seconds": latest.position_seconds,
        "duration_seconds": latest.duration_seconds,
    }


def _aggregate(db: Session, rows: list[WatchProgress]) -> list[dict[str, Any]]:
    movies: dict[int, list[WatchProgress]] = {}
    seasons: dict[tuple[int, int], list[WatchProgress]] = {}
    for row in rows:
        if not row.watched and row.position_seconds <= 0:
            continue
        if row.media_type == "tv":
            if row.season <= 0:
                continue  # спешлы не показываем
            seasons.setdefault((row.tmdb_id, row.season), []).append(row)
        else:
            movies.setdefault(row.tmdb_id, []).append(row)
    items = [_movie(db, tmdb_id, group) for tmdb_id, group in movies.items()]
    items += [_season(db, tmdb_id, season, group) for (tmdb_id, season), group in seasons.items()]
    # Без названия и постера запись бесполезна: обычно это старый TMDb id
    # эпизода, который не резолвится как сериал.
    items = [
        item
        for item in items
        if item["title"]
        and (
            item["watched"]
            or item["play_count"] > 0
            # сезон, где уже есть просмотренные серии, показываем даже без даты
            # (Jellyfin не всегда отдаёт LastPlayedDate у отмеченных серий)
            or (item["episodes_watched"] or 0) > 0
            # старые записи из нативного плеера пришли без LastPlayedDate,
            # но с реальной позицией — дату им даём по локальной фиксации
            or item["progress"] >= MIN_PROGRESS_RATIO
        )
    ]
    # Сначала записи с реальной датой (последняя активность), затем без даты:
    # старые resume-позиции не должны всплывать наверх с датой синка.
    items.sort(
        key=lambda item: (
            item.get("last_activity_at") is not None,
            item.get("last_activity_at")
            or item.get("last_played_at")
            or item["updated_at"],
        ),
        reverse=True,
    )
    return items


def page(db: Session, offset: int = 0, limit: int = 30) -> dict[str, Any]:
    rows = db.scalars(select(WatchProgress).order_by(WatchProgress.updated_at.desc())).all()
    items = _aggregate(db, list(rows))
    total = len(items)
    offset = max(0, int(offset))
    limit = max(1, min(int(limit), 100))
    return {
        "items": items[offset : offset + limit],
        "total": total,
        "offset": offset,
        "limit": limit,
        "has_more": offset + limit < total,
    }


def title_items(db: Session, tmdb_id: int, media_type: str) -> list[dict[str, Any]]:
    rows = db.scalars(
        select(WatchProgress).where(
            WatchProgress.tmdb_id == int(tmdb_id),
            WatchProgress.media_type == media_type,
        )
    ).all()
    return _aggregate(db, list(rows))


def _prompt_hidden(db: Session, tmdb_id: int, media_type: str, season: int) -> bool:
    row = db.scalar(
        select(RatingPrompt).where(
            RatingPrompt.user_id == LOCAL_USER,
            RatingPrompt.tmdb_id == int(tmdb_id),
            RatingPrompt.media_type == media_type,
            RatingPrompt.season == int(season),
        )
    )
    if row is None:
        return False
    if row.dismissed_at is not None:
        return True
    return row.snoozed_until is not None and row.snoozed_until > utcnow()


def pending_prompts(db: Session, tmdb_id: int, media_type: str) -> list[dict[str, Any]]:
    """Завершённые и ещё не оценённые фильм/сезоны, по одному."""
    items = title_items(db, tmdb_id, media_type)
    result: list[dict[str, Any]] = []
    for item in items:
        if not item["watched"] or item["rating"] is not None:
            continue
        if _prompt_hidden(db, tmdb_id, media_type, item["season"]):
            continue
        result.append(
            {
                "tmdb_id": item["tmdb_id"],
                "media_type": item["media_type"],
                "season": item["season"],
                "title": item["title"],
                "year": item["year"],
                "poster_url": item["poster_url"],
                "watched_at": item["watched_at"],
            }
        )
    # сериалы — по порядку сезонов, фильм — единственный
    result.sort(key=lambda item: (item["season"], item["tmdb_id"]))
    return result


def dismiss_prompt(
    db: Session, tmdb_id: int, media_type: str, season: int, *, forever: bool
) -> None:
    ensure_local_user(db)
    row = db.scalar(
        select(RatingPrompt).where(
            RatingPrompt.user_id == LOCAL_USER,
            RatingPrompt.tmdb_id == int(tmdb_id),
            RatingPrompt.media_type == media_type,
            RatingPrompt.season == int(season),
        )
    )
    now = utcnow()
    if row is None:
        row = RatingPrompt(
            user_id=LOCAL_USER,
            tmdb_id=int(tmdb_id),
            media_type=media_type,
            season=int(season),
        )
        db.add(row)
    row.dismissed_at = now if forever else None
    row.snoozed_until = None if forever else now + timedelta(days=SNOOZE_DAYS)
    db.commit()


def save_rating(
    db: Session, tmdb_id: int, media_type: str, season: int, value: int | None
) -> None:
    ensure_local_user(db)
    row = db.scalar(
        select(Rating).where(
            Rating.user_id == LOCAL_USER,
            Rating.tmdb_id == int(tmdb_id),
            Rating.media_type == media_type,
            Rating.season == int(season),
        )
    )
    if value is None:
        if row is not None:
            db.delete(row)
            db.commit()
        return
    value = max(0, min(10, int(value)))
    if row is None:
        row = Rating(
            user_id=LOCAL_USER,
            tmdb_id=int(tmdb_id),
            media_type=media_type,
            season=int(season),
            value=value,
        )
        db.add(row)
    else:
        row.value = value
    db.commit()
