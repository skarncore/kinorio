from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Title, WatchedTitle


def watched_ids(db: Session, user_id: str) -> set[int]:
    return {
        int(value)
        for value in db.scalars(
            select(WatchedTitle.tmdb_id).where(WatchedTitle.user_id == user_id)
        ).all()
    }


def sync_from_jellyfin(db: Session, user_id: str) -> set[int]:
    """Copy Jellyfin's played flags into local storage (never deletes).

    Jellyfin remains the source of truth for what is played *now*; rows here
    keep the fact forever, so a rescan or a removed item does not resurrect
    an already watched film in the top-3.
    """
    from .jellyfin import jellyfin

    played = {int(value) for value in jellyfin().history()}
    if not played:
        return set()

    known = watched_ids(db, user_id)
    missing = played - known
    if not missing:
        return played

    titles = {
        int(title.tmdb_id): title
        for title in db.scalars(select(Title).where(Title.tmdb_id.in_(missing))).all()
    }
    for tmdb_id in sorted(missing):
        title = titles.get(tmdb_id)
        db.add(
            WatchedTitle(
                user_id=user_id,
                tmdb_id=tmdb_id,
                media_type=title.media_type if title else "movie",
                title=title.title if title else "",
                source="jellyfin",
            )
        )
    db.commit()
    return played


def mark_watched(
    db: Session,
    user_id: str,
    tmdb_id: int,
    *,
    media_type: str = "movie",
    title: str = "",
    source: str = "manual",
) -> WatchedTitle:
    row = db.scalar(
        select(WatchedTitle).where(
            WatchedTitle.user_id == user_id, WatchedTitle.tmdb_id == tmdb_id
        )
    )
    if row is None:
        row = WatchedTitle(
            user_id=user_id,
            tmdb_id=tmdb_id,
            media_type=media_type,
            title=title,
            source=source,
        )
        db.add(row)
        db.commit()
    return row
