from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import get_db
from ..http import UpstreamError
from ..schemas import (
    SeriesFollowIn,
    SeriesFollowOut,
    SeriesMonitorIn,
    SeriesRequestIn,
    SeriesResumeOut,
    SeriesSeasonsOut,
)
from ..services import series

router = APIRouter(prefix="/api/series", tags=["series"])


def _user_id() -> str:
    return get_settings().default_user_id


@router.get("/follows", response_model=list[SeriesFollowOut])
def list_follows(db: Session = Depends(get_db)) -> list[SeriesFollowOut]:
    return [SeriesFollowOut(**item) for item in series.list_follows(db, _user_id())]


@router.get("/{tmdb_id}/resume", response_model=SeriesResumeOut)
def resume(tmdb_id: int) -> SeriesResumeOut:
    point = series.resume_point(tmdb_id)
    return SeriesResumeOut(**(point or {}))


@router.post("/{tmdb_id}/request", response_model=SeriesFollowOut)
def request_series(
    tmdb_id: int, payload: SeriesRequestIn, db: Session = Depends(get_db)
) -> SeriesFollowOut:
    try:
        result = series.request_series(
            db,
            user_id=_user_id(),
            tmdb_id=tmdb_id,
            quality=payload.quality,
            seasons=payload.seasons,
            episodes=payload.episodes,
            follow=payload.follow,
            new_only=payload.new_only,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except UpstreamError as exc:
        raise HTTPException(status_code=502, detail=exc.message) from exc
    return SeriesFollowOut(**result)


@router.post("/{tmdb_id}/episodes/{season}/{episode}/download")
def download_episode(
    tmdb_id: int,
    season: int,
    episode: int,
    quality: str = Query(default="1080p"),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        return series.download_episode(
            db,
            user_id=_user_id(),
            tmdb_id=tmdb_id,
            season=season,
            episode=episode,
            quality=quality,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except UpstreamError as exc:
        raise HTTPException(status_code=exc.status or 502, detail=exc.message) from exc


@router.post("/{tmdb_id}/seasons/{season}/monitor", response_model=SeriesSeasonsOut)
def set_season_monitor(
    tmdb_id: int,
    season: int,
    payload: SeriesMonitorIn,
    db: Session = Depends(get_db),
) -> SeriesSeasonsOut:
    try:
        result = series.set_season_monitor(
            db,
            user_id=_user_id(),
            tmdb_id=tmdb_id,
            season=season,
            monitored=payload.monitored,
        )
    except UpstreamError as exc:
        raise HTTPException(status_code=exc.status or 502, detail=exc.message) from exc
    if result is None:
        raise HTTPException(status_code=404, detail="подписка не найдена")
    return SeriesSeasonsOut(**result)


@router.post("/{tmdb_id}/follow", response_model=SeriesFollowOut)
def set_follow(
    tmdb_id: int, payload: SeriesFollowIn, db: Session = Depends(get_db)
) -> SeriesFollowOut:
    result = series.set_follow(
        db, user_id=_user_id(), tmdb_id=tmdb_id, follow=payload.follow
    )
    if result is None:
        raise HTTPException(status_code=404, detail="подписка не найдена")
    return SeriesFollowOut(**result)


@router.get("/{tmdb_id}/seasons", response_model=SeriesSeasonsOut)
def seasons(tmdb_id: int, db: Session = Depends(get_db)) -> SeriesSeasonsOut:
    view = series.seasons_view(db, user_id=_user_id(), tmdb_id=tmdb_id)
    if view is None:
        raise HTTPException(status_code=404, detail="подписка не найдена")
    return SeriesSeasonsOut(**view)


@router.post("/{tmdb_id}/seasons/{season}/delete")
def delete_season(
    tmdb_id: int, season: int, db: Session = Depends(get_db)
) -> dict:
    try:
        return series.delete_season(
            db, user_id=_user_id(), tmdb_id=tmdb_id, season=season
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except UpstreamError as exc:
        raise HTTPException(status_code=502, detail=exc.message) from exc
