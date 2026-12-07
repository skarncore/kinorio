from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from ..db import get_db
from ..http import UpstreamError
from ..schemas import PersonPage
from ..services.library import person_page as get_person_page

router = APIRouter(prefix="/api/people", tags=["people"])


@router.get("/{person_id}", response_model=PersonPage)
def person(
    person_id: int,
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=24, ge=1, le=48),
    db: Session = Depends(get_db),
) -> PersonPage:
    try:
        return get_person_page(db, person_id, page, limit)
    except UpstreamError as exc:
        if exc.status == 404:
            raise HTTPException(status_code=404, detail="person not found") from exc
        raise HTTPException(status_code=502, detail=f"TMDb недоступен: {exc.message}") from exc
