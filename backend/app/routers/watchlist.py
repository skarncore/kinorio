from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..feature_flags import require_flag
from ..models import Title, Watchlist
from ..schemas import WatchlistIn, WatchlistOut

router = APIRouter(prefix="/api/watchlist", tags=["watchlist"])


def _out(db: Session, row: Watchlist) -> WatchlistOut:
    title = db.get(Title, row.title_id)
    return WatchlistOut(
        id=row.id,
        title_id=row.title_id,
        title=title.title if title else None,
        poster_url=None,
        year=title.year if title else None,
        status=row.status,
        priority=row.priority,
        created_at=row.created_at,
    )


@router.get("", response_model=list[WatchlistOut])
def list_watchlist(db: Session = Depends(get_db)) -> list[WatchlistOut]:
    require_flag("watchlist")
    rows = db.scalars(select(Watchlist).order_by(Watchlist.created_at.desc())).all()
    return [_out(db, row) for row in rows]


@router.post("", response_model=WatchlistOut, status_code=201)
def add_watchlist(payload: WatchlistIn, db: Session = Depends(get_db)) -> WatchlistOut:
    require_flag("watchlist")
    if db.get(Title, payload.title_id) is None:
        raise HTTPException(status_code=404, detail="title not found")
    row = Watchlist(
        user_id="local",
        title_id=payload.title_id,
        status=payload.status,
        priority=payload.priority,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return _out(db, row)


@router.delete("/{item_id}")
def delete_watchlist(item_id: str, db: Session = Depends(get_db)) -> dict:
    require_flag("watchlist")
    row = db.get(Watchlist, item_id)
    if row is None:
        raise HTTPException(status_code=404, detail="watchlist item not found")
    db.delete(row)
    db.commit()
    return {"ok": True}
