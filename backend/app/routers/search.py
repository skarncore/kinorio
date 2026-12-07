from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from ..db import get_db
from ..http import UpstreamError
from ..metrics import Timer
from ..schemas import (
    CalendarItem,
    Card,
    EpisodeOut,
    SearchResponse,
    TitleDetail,
    TrailerCandidate,
)
from ..services import series
from ..services.calendar_feed import calendar_cached
from ..services.home_feed import trending_cached
from ..services.title_feed import detail_cached
from ..services.jellyfin import jellyfin
from ..services.tmdb import tmdb
from ..services.library import (
    search,
    trailers_for,
)

router = APIRouter(prefix="/api", tags=["search"])


@router.get("/search", response_model=SearchResponse)
def global_search(
    q: str = Query(default="", max_length=200),
    scope: str = Query(default="all", pattern="^(all|library)$"),
    limit: int = Query(default=20, ge=1, le=50),
    page: int = Query(default=1, ge=1, le=100),
    quality_profile: str = Query(default="1080p_ru"),
    db: Session = Depends(get_db),
) -> SearchResponse:
    with Timer("search_duration_seconds", scope=scope):
        try:
            return search(
                db,
                q,
                scope=scope,
                limit=limit,
                quality_profile=quality_profile,
                page=page,
            )
        except UpstreamError as exc:
            raise HTTPException(status_code=502, detail=f"Поиск недоступен: {exc.message}") from exc


@router.get("/trailers/{tmdb_id}", response_model=list[TrailerCandidate])
def trailer_candidates(
    tmdb_id: int,
    media_type: str = Query(default="movie", pattern="^(movie|tv)$"),
    db: Session = Depends(get_db),
) -> list[TrailerCandidate]:
    try:
        return trailers_for(db, tmdb_id, media_type)
    except UpstreamError as exc:
        raise HTTPException(status_code=502, detail=f"Трейлеры недоступны: {exc.message}") from exc


@router.get("/titles/{tmdb_id}", response_model=TitleDetail)
def title_page(
    tmdb_id: int,
    quality_profile: str = Query(default="1080p_ru"),
    media_type: str = Query(default="movie", pattern="^(movie|tv)$"),
    db: Session = Depends(get_db),
) -> TitleDetail:
    try:
        return detail_cached(db, tmdb_id, quality_profile, media_type)
    except UpstreamError as exc:
        if exc.status == 404:
            raise HTTPException(status_code=404, detail="title not found") from exc
        raise HTTPException(status_code=502, detail=f"TMDb недоступен: {exc.message}") from exc


@router.post("/titles/{tmdb_id}/prefetch", status_code=202)
def prefetch_title(
    tmdb_id: int,
    media_type: str = Query(default="movie", pattern="^(movie|tv)$"),
) -> dict:
    """Прогрев карточки в фоне: страница откроется быстрее."""
    from ..services.title_feed import prefetch_bundle

    return {"started": prefetch_bundle(int(tmdb_id), media_type)}


@router.post("/titles/{tmdb_id}/check")
def title_check(
    tmdb_id: int,
    quality_profile: str = Query(default="1080p_ru"),
    media_type: str = Query(default="movie", pattern="^(movie|tv)$"),
    db: Session = Depends(get_db),
) -> dict:
    """Ручная проверка релиза: обходит кэш preflight на один запрос."""
    from sqlalchemy import select

    from ..cache import cache, make_key
    from ..models import Title
    from ..services import title_feed
    from ..services.jellyfin import jellyfin, library_item
    from ..services.library import sync_title
    from ..services.release_checks import check_title
    from ..services.tmdb import tmdb

    title = db.scalar(
        select(Title).where(
            Title.tmdb_id == int(tmdb_id), Title.media_type == media_type
        )
    )
    if title is None:
        try:
            title = sync_title(db, tmdb().details(tmdb_id, media_type=media_type))
            db.commit()
        except UpstreamError as exc:
            raise HTTPException(
                status_code=502, detail=f"TMDb недоступен: {exc.message}"
            ) from exc

    cooldown = make_key("manual-check", media_type, int(tmdb_id))
    if cache.contains(cooldown):
        raise HTTPException(
            status_code=429,
            detail="Проверка уже была недавно — не чаще раза в минуту",
        )
    cache.set("manual-check", cooldown, 1, 60)

    try:
        in_library = (
            library_item(
                jellyfin().library(), int(tmdb_id), media_type
            )
            is not None
        )
    except Exception:
        in_library = False

    payload = check_title(
        media_type=media_type,
        tmdb_id=int(tmdb_id),
        title=title.title,
        year=title.year,
        original_title=title.original_title,
        quality_profile=quality_profile,
        in_library=in_library,
        force=True,
    )
    if payload is None:
        raise HTTPException(
            status_code=502, detail="Проверка релиза не удалась — индексаторы недоступны"
        )
    title_feed.invalidate(tmdb_id, media_type)
    return payload



@router.get("/titles/{tmdb_id}/diagnostics")
def title_diagnostics(
    tmdb_id: int,
    media_type: str = Query(default="movie", pattern="^(movie|tv)$"),
) -> dict:
    from ..db import SessionLocal
    from ..services import diagnostics

    with SessionLocal() as db:
        return {"events": diagnostics.title_events(db, tmdb_id, media_type)}


@router.get("/titles/{tmdb_id}/season/{season_number}", response_model=list[EpisodeOut])
def season_episodes(
    tmdb_id: int, season_number: int, db: Session = Depends(get_db)
) -> list[EpisodeOut]:
    """Серии сезона: состав из TMDb, кроме случаев разной нумерации сезонов.

    Аниме TMDb часто склеивает курсы в один сезон (25 серий), а Sonarr делит
    по годам (12 + 13). Тогда структуру сезона берём из Sonarr, а наличие
    файла сверяем ещё и по дате выхода.
    """
    items: list[dict] = []
    tmdb_error: UpstreamError | None = None
    try:
        items = tmdb().season(tmdb_id, season_number)
    except UpstreamError as exc:
        # у аниме TMDb может не знать «второй сезон» — Sonarr знает
        tmdb_error = exc
    client = jellyfin()
    states = client.series_episodes(tmdb_id)
    sonarr_rows = series.sonarr_episodes(db, tmdb_id)
    sonarr_season = [row for row in sonarr_rows if row["season"] == season_number]
    files = {
        (int(row["season"]), int(row["episode"]))
        for row in sonarr_rows
        if row.get("has_file")
    }
    files_by_date = {
        str(row.get("air_date"))
        for row in sonarr_rows
        if row.get("has_file") and row.get("air_date")
    }
    state_by_date: dict[str, dict] = {}
    for state in states.values():
        date = state.get("air_date")
        if date:
            state_by_date.setdefault(str(date), state)

    series_item_id = None
    try:
        series_item_id = (client.library().get(int(tmdb_id)) or {}).get("item_id")
    except Exception:
        series_item_id = None
    series_url = None
    if series_item_id:
        try:
            series_url = client.deep_link(series_item_id)
        except Exception:
            series_url = None

    def make(item: dict, state: dict) -> EpisodeOut:
        item_id = state.get("item_id")
        number = int(item.get("number") or 0)
        in_library = bool(state.get("in_library")) or (season_number, number) in files
        date = str(item.get("air_date") or "")[:10]
        if not in_library and date:
            in_library = date in files_by_date
        link = client.deep_link(item_id) if item_id else None
        if link is None and in_library:
            link = series_url
        return EpisodeOut(
            **item,
            in_library=in_library,
            watched=bool(state.get("watched")),
            progress=state.get("progress"),
            item_id=item_id,
            jellyfin_url=link,
        )

    # расхождение разбивки: у Sonarr этот сезон другой длины — берём его состав
    if sonarr_season and (not items or len(sonarr_season) != len(items)):
        result: list[EpisodeOut] = []
        for row in sorted(sonarr_season, key=lambda item: int(item["episode"])):
            state = (
                states.get(f"{season_number}:{int(row['episode'])}")
                or state_by_date.get(str(row.get("air_date") or ""))
                or {}
            )
            result.append(
                make(
                    {
                        "number": int(row["episode"]),
                        "name": row.get("title") or f"Серия {row['episode']}",
                        "air_date": row.get("air_date"),
                        "overview": None,
                    },
                    state,
                )
            )
        return result

    if tmdb_error is not None:
        raise HTTPException(
            status_code=502, detail=f"TMDb недоступен: {tmdb_error.message}"
        ) from tmdb_error

    result = []
    for item in items:
        number = int(item.get("number") or 0)
        state = states.get(f"{season_number}:{number}") or state_by_date.get(
            str(item.get("air_date") or "")[:10]
        ) or {}
        result.append(make(item, state))
    return result


@router.get("/trending", response_model=list[Card])
def trending(
    limit: int = Query(default=5, ge=1, le=21),
    offset: int = Query(default=0, ge=0, le=21),
    media_type: str = Query(default="movie", pattern="^(movie|tv)$"),
    db: Session = Depends(get_db),
) -> list[Card]:
    try:
        return trending_cached(db, limit, offset, media_type=media_type)
    except UpstreamError as exc:
        raise HTTPException(status_code=502, detail=f"TMDb недоступен: {exc.message}") from exc


@router.get("/calendar", response_model=list[CalendarItem])
def calendar(
    media_type: str = Query(default="all", pattern="^(all|movie|tv)$"),
    days: int = Query(default=180, ge=7, le=730),
    limit: int = Query(default=24, ge=1, le=60),
) -> list[CalendarItem]:
    try:
        return [
            CalendarItem(**item)
            for item in calendar_cached(media_type, days, limit)
        ]
    except UpstreamError as exc:
        raise HTTPException(status_code=502, detail=f"TMDb недоступен: {exc.message}") from exc
