from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..feature_flags import require_flag
from ..models import Rating, ViewingSession
from ..schemas import HistoryItem, RatingIn
from ..services import sessions as sessions_service

router = APIRouter(prefix="/api", tags=["history"])


@router.get("/history", response_model=list[HistoryItem])
def history(limit: int = 20, db: Session = Depends(get_db)) -> list[HistoryItem]:
    limit = max(1, min(limit, 100))
    # в историю попадают только сессии с выбранным финалистом: просто
    # собранные тройки без выбора — не «вечер», а черновик
    sessions = db.scalars(
        select(ViewingSession)
        .where(ViewingSession.selected_title_id.is_not(None))
        .order_by(ViewingSession.created_at.desc())
        .limit(limit)
    ).all()
    result: list[HistoryItem] = []
    for session in sessions:
        cards, _ = sessions_service.candidates(db, session)
        selected = next(
            (card for card in cards if card.title_id == session.selected_title_id), None
        )
        result.append(
            HistoryItem(
                id=session.id,
                created_at=session.created_at,
                mode=session.mode,
                quality_profile=session.quality_profile,
                status=session.status,
                selected=selected,
                cards=cards,
            )
        )
    return result


@router.post("/ratings")
def rate(payload: RatingIn, db: Session = Depends(get_db)) -> dict:
    require_flag("ratings")
    existing = db.scalar(
        select(Rating).where(
            Rating.user_id == "local", Rating.title_id == payload.title_id
        )
    )
    if existing:
        existing.value = payload.value
    else:
        db.add(Rating(user_id="local", title_id=payload.title_id, value=payload.value))
    db.commit()
    return {"ok": True}
