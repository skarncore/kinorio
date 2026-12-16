from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..feature_flags import require_flag
from ..models import MediaRequest, Rating, ViewingSession
from ..services.jellyfin import jellyfin

router = APIRouter(prefix="/api", tags=["analytics"])


@router.get("/analytics/summary")
def summary(db: Session = Depends(get_db)) -> dict:
    require_flag("analytics")
    sessions = db.scalar(select(func.count(ViewingSession.id))) or 0
    requests_count = db.scalar(select(func.count(MediaRequest.id))) or 0
    ratings = db.scalar(select(func.count(Rating.id))) or 0
    try:
        library_size = len(jellyfin().library())
    except Exception:
        library_size = 0
    return {
        "sessions": sessions,
        "requests": requests_count,
        "ratings": ratings,
        "library_items": library_size,
    }
