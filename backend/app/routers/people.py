from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from ..db import get_db
from ..http import UpstreamError
from ..schemas import PersonExtras, PersonFilmography, PersonOut, PersonPage
from ..services.library import (
    person_extras as get_person_extras,
    person_filmography as get_person_filmography,
    person_head as get_person_head,
    person_page as get_person_page,
)

router = APIRouter(prefix="/api/people", tags=["people"])


def _upstream(exc: UpstreamError) -> HTTPException:
    if exc.status == 404:
        return HTTPException(status_code=404, detail="person not found")
    return HTTPException(status_code=502, detail=f"TMDb недоступен: {exc.message}")


@router.get("/{person_id}", response_model=PersonPage, deprecated=True)
def person(
    person_id: int,
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=24, ge=1, le=48),
    db: Session = Depends(get_db),
) -> PersonPage:
    """Устарел: собирает все три части сразу и отвечает медленно.

    Страница персоны ходит в `/head`, `/filmography` и `/extras`.
    Оставлен для старых клиентов; удаление — отдельное ломающее изменение.
    """
    try:
        return get_person_page(db, person_id, page, limit)
    except UpstreamError as exc:
        raise _upstream(exc) from exc


@router.get("/{person_id}/head", response_model=PersonOut)
def person_head(person_id: int) -> PersonOut:
    """Первый этап: шапка персоны из TMDb (без Wikidata/Wikipedia)."""
    try:
        return get_person_head(person_id)
    except UpstreamError as exc:
        raise _upstream(exc) from exc


@router.get("/{person_id}/filmography", response_model=PersonFilmography)
def person_filmography(
    person_id: int,
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=24, ge=1, le=48),
    db: Session = Depends(get_db),
) -> PersonFilmography:
    """Второй этап: карточки фильмографии отдельным запросом."""
    try:
        return get_person_filmography(db, person_id, page, limit)
    except UpstreamError as exc:
        raise _upstream(exc) from exc


@router.get("/{person_id}/extras", response_model=PersonExtras)
def person_extras(person_id: int) -> PersonExtras:
    """Третий этап: Wikidata/Wikipedia. Ошибки не ломают уже открытую страницу."""
    try:
        return get_person_extras(person_id)
    except UpstreamError as exc:
        if exc.status == 404:
            raise _upstream(exc) from exc
        return PersonExtras()
