from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import get_db
from ..http import UpstreamError
from ..models import MediaRequest
from ..schemas import RequestCreate, RequestOut, RequestPlan
from ..services import requests as requests_service
from ..services import series as series_service

router = APIRouter(prefix="/api/requests", tags=["requests"])

# Сериалы, запрошенные напрямую в Sonarr, не имеют строки MediaRequest:
# в «Ожидают релиза» они приходят с синтетическим id `series-<sonarr_id>`.
SERIES_PREFIX = "series-"


@router.post("", response_model=RequestOut, status_code=201)
def create_request(payload: RequestCreate, db: Session = Depends(get_db)) -> RequestOut:
    try:
        request = requests_service.create(
            db,
            title_id=payload.title_id,
            session_id=payload.session_id,
            target=payload.target,
            quality=payload.quality,
            upgrade=payload.upgrade,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except UpstreamError as exc:
        raise HTTPException(status_code=502, detail=f"Запрос не создан: {exc.message}") from exc
    return requests_service.to_out(db, request)


@router.get("", response_model=list[RequestOut])
def list_requests(
    title_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> list[RequestOut]:
    """Заявки; с `title_id` — только по одному тайтлу (для карточки).

    Без воркера статусы обновляются здесь же, но с фильтром по тайтлу
    запрос касается одной заявки вместо пятидесяти.
    """
    query = select(MediaRequest).order_by(MediaRequest.created_at.desc())
    if title_id:
        query = query.where(MediaRequest.title_id == title_id)
    rows = db.scalars(query.limit(50)).all()
    # если воркер включён, он и обновляет статусы — не дублируем в GET
    if not get_settings().enable_worker:
        for row in rows:
            if row.status in requests_service.ACTIVE_STATES:
                requests_service.refresh(db, row)
    return [requests_service.to_out(db, row) for row in rows]


@router.get("/plan", response_model=RequestPlan)
def request_plan(media_type: str = "movie") -> RequestPlan:
    return requests_service.plan("movie" if media_type == "movie" else "tv")


@router.get("/{request_id}", response_model=RequestOut)
def get_request(request_id: str, db: Session = Depends(get_db)) -> RequestOut:
    request = db.get(MediaRequest, request_id)
    if request is None:
        raise HTTPException(status_code=404, detail="request not found")
    requests_service.refresh(db, request)
    return requests_service.to_out(db, request)


@router.get("/{request_id}/events")
def get_events(request_id: str, db: Session = Depends(get_db)) -> list[dict]:
    request = db.get(MediaRequest, request_id)
    if request is None:
        raise HTTPException(status_code=404, detail="request not found")
    return requests_service.events_for(db, request_id)


@router.post("/{request_id}/cancel", response_model=RequestOut | None)
def cancel_request(request_id: str, db: Session = Depends(get_db)) -> RequestOut | None:
    if request_id.startswith(SERIES_PREFIX):
        try:
            sonarr_id = int(request_id[len(SERIES_PREFIX):])
        except ValueError as exc:
            raise HTTPException(status_code=404, detail="request not found") from exc
        cancelled = series_service.cancel_request(
            db,
            user_id=get_settings().default_user_id,
            sonarr_id=sonarr_id,
        )
        if not cancelled:
            raise HTTPException(status_code=404, detail="request not found")
        return None
    request = db.get(MediaRequest, request_id)
    if request is None:
        raise HTTPException(status_code=404, detail="request not found")
    return requests_service.to_out(db, requests_service.cancel(db, request))


@router.delete("/{request_id}", status_code=204)
def delete_request(request_id: str, db: Session = Depends(get_db)) -> Response:
    """Удалить отменённую заявку вместе с историей."""
    request = db.get(MediaRequest, request_id)
    if request is None:
        raise HTTPException(status_code=404, detail="request not found")
    try:
        requests_service.delete_cancelled(db, request)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return Response(status_code=204)
