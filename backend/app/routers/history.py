from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ..db import get_db
from ..schemas import Card, RatingIn, RatingPromptDismissIn, RatingPromptOut, WatchHistoryPage
from ..services import taste, watch_history

router = APIRouter(prefix="/api", tags=["history"])


@router.get("/history", response_model=WatchHistoryPage)
def history(
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=30, ge=1, le=100),
    db: Session = Depends(get_db),
) -> WatchHistoryPage:
    """История просмотра: фильмы и сезоны, с прогрессом и оценками."""
    return WatchHistoryPage(**watch_history.page(db, offset, limit))


@router.get("/watch/for-you", response_model=list[Card])
def for_you(
    limit: int = Query(default=20, ge=1, le=50),
    db: Session = Depends(get_db),
) -> list[Card]:
    """Лента по оценкам: похожие TMDb, люди и ключевые слова."""
    return [Card(**item) for item in taste.cached_for_you(db, limit)]


@router.put("/watch/rating")
def save_rating(payload: RatingIn, db: Session = Depends(get_db)) -> dict[str, bool]:
    watch_history.save_rating(
        db,
        tmdb_id=payload.tmdb_id,
        media_type=payload.media_type,
        season=payload.season,
        value=payload.value,
    )
    return {"ok": True}


@router.get("/watch/prompts", response_model=list[RatingPromptOut])
def prompts(
    tmdb_id: int = Query(gt=0),
    media_type: str = Query(default="movie", pattern="^(movie|tv)$"),
    db: Session = Depends(get_db),
) -> list[RatingPromptOut]:
    """Что предложить оценить на карточке: фильм или сезоны по одному."""
    items = watch_history.pending_prompts(db, tmdb_id, media_type)
    return [RatingPromptOut(**item) for item in items]


@router.post("/watch/prompts/dismiss")
def dismiss(
    payload: RatingPromptDismissIn, db: Session = Depends(get_db)
) -> dict[str, bool]:
    watch_history.dismiss_prompt(
        db,
        tmdb_id=payload.tmdb_id,
        media_type=payload.media_type,
        season=payload.season,
        forever=payload.forever,
    )
    return {"ok": True}
