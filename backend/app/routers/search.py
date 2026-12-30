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
    ReleaseDownloadIn,
    SearchResponse,
    TitleDetail,
    TrailerCandidate,
)
from ..services import series
from ..services.calendar_feed import calendar_cached
from ..services.home_feed import trending_cached
from ..services.title_feed import detail_cached
from ..services.jellyfin import jellyfin, library_item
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
    enrich: bool = Query(default=False),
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
                enrich=enrich,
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



@router.post("/titles/{tmdb_id}/release/download")
def download_release(
    tmdb_id: int,
    payload: ReleaseDownloadIn,
    media_type: str = Query(default="tv", pattern="^(movie|tv)$"),
    db: Session = Depends(get_db),
) -> dict:
    """Ручной выбор релиза из «Найденного релиза» только для сериалов.

    Обычный путь идёт через Sonarr, но он не берёт релизы с нераспознанным
    качеством/озвучкой и сериалы без TVDB. Явно выбранный релиз качаем сами
    через qBittorrent: в Sonarr отдаём на ManualImport, а если сериала там
    нет — сразу в папку медиатеки для Jellyfin.
    """
    from sqlalchemy import select

    from ..models import PackDownload, SeriesFollow, Title
    from ..quality import parse_release_title
    from ..services import diagnostics, packs, release_checks
    from ..services.library import sync_title
    from ..services.sonarr import sonarr

    if media_type != "tv":
        raise HTTPException(
            status_code=400,
            detail="Ручной выбор релиза пока доступен только для сериалов",
        )
    title = db.scalar(
        select(Title).where(Title.tmdb_id == int(tmdb_id), Title.media_type == "tv")
    )
    if title is None:
        try:
            title = sync_title(db, tmdb().details(tmdb_id, media_type="tv"))
            db.commit()
        except UpstreamError as exc:
            raise HTTPException(
                status_code=502, detail=f"TMDb недоступен: {exc.message}"
            ) from exc
    wanted_title = (payload.title or "").strip()
    if not wanted_title:
        raise HTTPException(status_code=400, detail="Не указан релиз")
    cached = release_checks.cached_check("tv", int(tmdb_id))
    if not cached:
        raise HTTPException(
            status_code=409,
            detail="Сначала проверьте релизы кнопкой «Проверить сейчас»",
        )
    raw_options = list(cached.get("releases") or [])
    if cached.get("title") and cached.get("download_url"):
        raw_options.append(
            {
                "title": cached.get("title"),
                "indexer": cached.get("indexer"),
                "size_bytes": cached.get("size_bytes"),
                "seeders": cached.get("seeders"),
                "download_url": cached.get("download_url"),
            }
        )
    wanted_indexer = (payload.indexer or "").strip()
    found: dict | None = None
    for item in raw_options:
        if str(item.get("title") or "").strip() != wanted_title:
            continue
        if wanted_indexer and str(item.get("indexer") or "").strip() != wanted_indexer:
            continue
        if not item.get("download_url"):
            continue
        found = item
        break
    if found is None:
        raise HTTPException(
            status_code=404,
            detail="Релиз не найден в последней проверке — обновите проверку",
        )
    if parse_release_title(wanted_title).cam:
        raise HTTPException(status_code=400, detail="Экранки не скачиваем")
    active = db.scalar(
        select(PackDownload)
        .where(
            PackDownload.title_id == title.id,
            PackDownload.status.in_(("downloading", "importing")),
        )
        .limit(1)
    )
    if active is not None:
        raise HTTPException(status_code=409, detail="Этот сериал уже скачивается")

    option = {
        "title": wanted_title,
        "download_url": str(found.get("download_url")),
        "size": int(found.get("size_bytes") or found.get("size") or 0),
        "seeders": int(found.get("seeders") or 0),
        "indexer": str(found.get("indexer") or ""),
    }
    son = sonarr()
    series_id: int | None = None
    if son.enabled:
        series_id = son.find_by_tmdb(int(tmdb_id))
        if not series_id:
            follow = db.scalar(
                select(SeriesFollow)
                .where(
                    SeriesFollow.tmdb_id == int(tmdb_id),
                    SeriesFollow.sonarr_id.isnot(None),
                )
                .limit(1)
            )
            if follow is not None and follow.sonarr_id:
                series_id = int(follow.sonarr_id)
        if not series_id and title.tvdb_id:
            try:
                found_series = son.find_by_tvdb(int(title.tvdb_id))
            except Exception:
                found_series = None
            if isinstance(found_series, dict) and found_series.get("id"):
                series_id = int(found_series["id"])
    direct_path = None if series_id else packs.library_folder(title)
    if not packs.start_series(db, None, title, [option], direct_path=direct_path):
        raise HTTPException(
            status_code=502, detail="Не удалось добавить раздачу в qBittorrent"
        )
    diagnostics.resolve_title(db, int(tmdb_id), "tv", stage="search")
    return {
        "ok": True,
        "direct": direct_path is not None,
        "release": wanted_title,
    }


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
    tmdb_id: int,
    season_number: int,
    fresh: bool = False,
    db: Session = Depends(get_db),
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
    states = (
        client.series_episodes(tmdb_id, fresh=True)
        if fresh
        else client.series_episodes(tmdb_id)
    )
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
        series_item_id = (
            library_item(client.library(), int(tmdb_id), "tv") or {}
        ).get("item_id")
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
