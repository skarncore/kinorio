from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select as sa_select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import get_db
from ..feature_flags import require_flag
from ..http import UpstreamError
from ..models import SessionCandidate, Title, User, ViewingSession
from ..schemas import (
    CandidatesOut,
    MoreOut,
    SelectIn,
    SessionCreate,
    SessionFilters,
    SessionOut,
)
from ..services import sessions as sessions_service

router = APIRouter(prefix="/api/sessions", tags=["sessions"])


def _ensure_user(db: Session) -> User:
    settings = get_settings()
    user = db.get(User, settings.default_user_id)
    if user is None:
        user = User(id=settings.default_user_id, name=settings.default_user_name, role="admin")
        db.add(user)
        db.commit()
    return user


def _get(db: Session, session_id: str) -> ViewingSession:
    session = db.get(ViewingSession, session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="session not found")
    return session


def _to_out(db: Session, session: ViewingSession) -> SessionOut:
    seed_title = None
    seed_tmdb = None
    if session.seed_title_id:
        title = db.get(Title, session.seed_title_id)
        if title:
            seed_title = title.title
            seed_tmdb = title.tmdb_id
    return SessionOut(
        id=session.id,
        mode=session.mode,  # type: ignore[arg-type]
        genres=list(session.genres_json or []),
        content_types=list((session.filters_json or {}).get("content_types") or ["movies"]),  # type: ignore[arg-type]
        seed_tmdb_id=seed_tmdb,
        seed_title=seed_title,
        quality_profile=session.quality_profile,  # type: ignore[arg-type]
        filters=SessionFilters(**(session.filters_json or {})),
        status=session.status,
        selected_title_id=session.selected_title_id,
        error=session.error,
        created_at=session.created_at,
    )


@router.post("", response_model=SessionOut, status_code=201)
def create_session(payload: SessionCreate, db: Session = Depends(get_db)) -> SessionOut:
    user = _ensure_user(db)
    try:
        session = sessions_service.create_session(db, payload, user.id)
    except UpstreamError as exc:
        raise HTTPException(status_code=502, detail=f"TMDb недоступен: {exc.message}") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _to_out(db, session)


@router.get("/{session_id}", response_model=SessionOut)
def get_session(session_id: str, db: Session = Depends(get_db)) -> SessionOut:
    return _to_out(db, _get(db, session_id))


@router.post("/{session_id}/generate", response_model=CandidatesOut)
def generate(session_id: str, db: Session = Depends(get_db)) -> CandidatesOut:
    session = _get(db, session_id)
    try:
        sessions_service.generate(db, session)
    except UpstreamError as exc:
        raise HTTPException(status_code=502, detail=f"TMDb недоступен: {exc.message}") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    cards, warning = sessions_service.candidates(db, session)
    return CandidatesOut(
        session_id=session.id, status=session.status, cards=cards, warning=warning
    )


@router.get("/{session_id}/candidates", response_model=CandidatesOut)
def get_candidates(session_id: str, db: Session = Depends(get_db)) -> CandidatesOut:
    session = _get(db, session_id)
    cards, warning = sessions_service.candidates(db, session)
    return CandidatesOut(
        session_id=session.id, status=session.status, cards=cards, warning=warning
    )


@router.post("/{session_id}/select", response_model=SessionOut)
def select_candidate(
    session_id: str, payload: SelectIn, db: Session = Depends(get_db)
) -> SessionOut:
    session = _get(db, session_id)
    row = db.scalar(
        sa_select(SessionCandidate).where(
            SessionCandidate.session_id == session.id,
            SessionCandidate.title_id == payload.title_id,
            SessionCandidate.rank.is_not(None),
        )
    )
    if row is None:
        raise HTTPException(status_code=400, detail="title is not one of the top-3 candidates")
    sessions_service.select_title(db, session, payload.title_id)
    return _to_out(db, session)


@router.post("/{session_id}/more", response_model=MoreOut)
def more(session_id: str, db: Session = Depends(get_db)) -> MoreOut:
    require_flag("more_three")
    session = _get(db, session_id)
    try:
        sessions_service.more(db, session)
    except UpstreamError as exc:
        raise HTTPException(status_code=502, detail=f"TMDb недоступен: {exc.message}") from exc
    cards, _warning = sessions_service.candidates(db, session)
    return MoreOut(session_id=session.id, status=session.status, cards=cards)
