from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import get_db
from ..models import Title, WatchProgress
from ..feature_flags import require_flag
from ..http import UpstreamError, get_http
from ..schemas import Card, LibraryPage
from ..services import image_cache
from ..services import library_artwork as artwork
from ..services.base import poster_url, poster_url_small
from ..services.genres import for_ids as genres_for_ids
from ..services.jellyfin import jellyfin

router = APIRouter(prefix="/api/library", tags=["library"])


@router.get("/issues")
def issues() -> dict:
    """P2 placeholder: interface exists, hygiene rules are not implemented."""
    require_flag("library_hygiene")
    return {"issues": [], "note": "гигиена библиотеки запланирована на P2"}


CACHE_HEADERS = {"Cache-Control": "private, max-age=60"}


def _tmdb_title(db: Session | None, tmdb_id: int, media_type: str) -> Title | None:
    """Метаданные TMDb, если тайтл уже синхронизирован в локальной БД."""
    if db is None:
        return None
    return db.scalar(
        select(Title).where(
            Title.tmdb_id == int(tmdb_id), Title.media_type == media_type
        )
    )


def _tmdb_genres(title: Title | None) -> list[str]:
    """Короткие имена жанров из уже загруженной TMDb-записи."""
    if title is None:
        return []
    return genres_for_ids([genre.get("id") for genre in (title.genres_json or [])])


ANIMATION_GENRE_ID = 16
ANIMATION_NAMES = {"animation", "мультфильм", "аниме"}


def _kind(info: dict, tmdb_title: Title | None) -> str:
    """Тип карточки для фильтров: movie, tv, cartoon или anime.

    Аниме по D-083: жанр «анимация» и (язык ja или флаг is_anime из TMDb).
    Если TMDb-метаданных нет — опираемся на жанры Jellyfin.
    """
    media = "tv" if info.get("type") == "Series" else "movie"
    genres = {str(genre).strip().casefold() for genre in (info.get("genres") or [])}
    animation = bool(genres & ANIMATION_NAMES)
    anime = False
    if tmdb_title is not None:
        genre_ids = {int(genre.get("id") or 0) for genre in (tmdb_title.genres_json or [])}
        animation = animation or ANIMATION_GENRE_ID in genre_ids
        if tmdb_title.is_anime is not None:
            anime = bool(tmdb_title.is_anime)
        else:
            anime = animation and (tmdb_title.original_language or "") == "ja"
    elif "anime" in genres:
        anime = True
    if anime:
        return "anime"
    if animation:
        return "cartoon"
    return media


def _card(
    tmdb_id: int,
    info: dict,
    db: Session | None = None,
    titles: dict[tuple[int, str], Title] | None = None,
    watched: bool = False,
) -> Card:
    item_id = info.get("item_id")
    media_type = "tv" if info.get("type") == "Series" else "movie"
    if titles is not None:
        # метаданные уже загружены одним запросом — не ходим в БД на каждую карточку
        tmdb_title = titles.get((int(tmdb_id), media_type))
    else:
        tmdb_title = _tmdb_title(db, tmdb_id, media_type)
    if get_settings().is_mock:
        poster = f"/api/mock/poster/{tmdb_id}.svg"
        poster_small = poster
    elif artwork.exists(media_type, tmdb_id):
        # обложка уже лежит на NAS — никаких запросов к TMDb
        poster = f"/api/library/artwork/{media_type}/{tmdb_id}"
        poster_small = poster
    elif tmdb_title is not None and tmdb_title.poster_path:
        # Jellyfin Primary иногда указывает на 16:9 кадр из видео, а не на
        # постер. Предпочитаем сохранённый официальный TMDb artwork; для
        # тайтлов без локальных TMDb-метаданных оставляем Jellyfin fallback.
        poster = poster_url(tmdb_id, tmdb_title.poster_path)
        poster_small = poster_url_small(tmdb_id, tmdb_title.poster_path)
    else:
        poster = f"/api/library/poster/{item_id}" if item_id else None
        # сетки показывают постер ~250 px: не тянем 400-пиксельный оригинал
        poster_small = (
            f"/api/library/poster/{item_id}?w=250" if item_id else None
        )
    return Card(
        title_id=f"jellyfin:{item_id or tmdb_id}",
        tmdb_id=tmdb_id,
        title=info.get("name") or "",
        original_title=info.get("original_title"),
        media_type=media_type,
        year=info.get("year"),
        poster_url=poster,
        poster_url_small=poster_small,
        in_library=True,
        library_quality=info.get("quality"),
        audio_tracks=info.get("audio_tracks") or [],
        status="in_library",
        action="play",
        source="library",
        reason="в медиатеке",
        genre_names=_tmdb_genres(tmdb_title) or (info.get("genres") or []),
        warning="просмотрено" if info.get("played") else None,
        watched=watched or bool(info.get("played")),
        jellyfin_url=jellyfin().deep_link(item_id) if item_id else None,
        jellyfin_item_id=item_id,
    )


def _search_text(value: str | None) -> str:
    """Нормализация для поиска по медиатеке: регистр и «ё» → «е»."""
    return (value or "").casefold().replace("ё", "е")


def info_year(info: dict) -> int | None:
    value = info.get("year")
    try:
        return int(value) if value else None
    except (TypeError, ValueError):
        return None


@router.get("/artwork/{media_type}/{tmdb_id}")
def library_artwork_file(media_type: str, tmdb_id: int) -> Response:
    """Постоянная обложка медиатеки: файл на NAS, без похода в TMDb."""
    if media_type not in ("movie", "tv"):
        raise HTTPException(status_code=400, detail="недопустимый тип")
    file = artwork.path_for(media_type, tmdb_id)
    if not file.is_file():
        raise HTTPException(status_code=404, detail="обложки нет")
    return Response(
        content=file.read_bytes(),
        media_type="image/jpeg",
        headers={"Cache-Control": "public, max-age=604800, immutable"},
    )


def _watched_map(db: Session) -> set[tuple[int, str]]:
    """Что уже смотрели — по WatchProgress, а не по UserData админа Jellyfin."""
    rows = db.scalars(select(WatchProgress)).all()
    watched: set[tuple[int, str]] = set()
    series: dict[int, set[int]] = {}
    for row in rows:
        if row.media_type == "movie":
            ratio = (
                row.position_seconds / row.duration_seconds
                if row.duration_seconds
                else 0.0
            )
            if (row.play_count or 0) > 0 or ratio >= 0.90:
                watched.add((int(row.tmdb_id), "movie"))
        elif row.season > 0 and (row.play_count or 0) > 0:
            series.setdefault(int(row.tmdb_id), set()).add(int(row.season))
    if series:
        from ..services.tmdb import tmdb

        for tmdb_id, seasons in series.items():
            try:
                details = tmdb().details(tmdb_id, "tv")
                total = int(details.get("number_of_seasons") or 0)
            except Exception:
                total = 0
            if total and len(seasons) >= total:
                watched.add((tmdb_id, "tv"))
    return watched


@router.get("/items", response_model=LibraryPage)
def library_items(
    response: Response,
    db: Session = Depends(get_db),
    q: str = "",
    page: int = Query(1, ge=1),
    limit: int = Query(24, ge=1, le=60),
    sort: str = Query("added", pattern="^(added|title|year)$"),
    media_type: str = Query("all", pattern="^(all|movie|tv)$"),
    kind: str = Query("all", pattern="^(all|movie|tv|cartoon|anime)$"),
    year: int = Query(0, ge=0),
) -> LibraryPage:
    """Films and series that exist in the Jellyfin library.

    `kind` — фильтры медиатеки (фильмы/сериалы/мультфильмы/аниме),
    `year` — год выхода, `sort` — порядок: по дате добавления (по умолчанию),
    по алфавиту или по дате выхода.

    Карточки собираем только для запрошенной страницы: раньше на каждый
    фильтр строились все ~180 карточек (по запросу в БД на каждую), из-за
    чего переключение «Мультфильмов» на приставке заметно тормозило.
    """
    library = jellyfin().library()
    artwork.ensure_async(library)
    query = _search_text(q.strip())
    rows: list[tuple[int, dict, str, str]] = []
    for tmdb_id, info in library.items():
        rows.append(
            (
                int(tmdb_id),
                info,
                "tv" if info.get("type") == "Series" else "movie",
                _added_at(info),
            )
        )

    # метаданные TMDb одним запросом: по ним определяется тип (мультфильм/аниме)
    titles: dict[tuple[int, str], Title] = {}
    if rows:
        ids = {tmdb_id for tmdb_id, _info, _media, _added in rows}
        loaded = db.scalars(select(Title).where(Title.tmdb_id.in_(ids))).all()
        titles = {(title.tmdb_id, title.media_type): title for title in loaded}

    def kind_of(info: dict, tmdb_id: int, media: str) -> str:
        return _kind(info, titles.get((tmdb_id, media)))

    if media_type != "all":
        rows = [row for row in rows if row[2] == media_type]
    if kind != "all":
        rows = [row for row in rows if kind_of(row[1], row[0], row[2]) == kind]
    years = sorted({info.get("year") for _id, info, _m, _a in rows if info.get("year")}, reverse=True)
    if year:
        rows = [row for row in rows if info_year(row[1]) == year]
    if query:
        rows = [
            row
            for row in rows
            if query in _search_text(row[1].get("name"))
            or query in _search_text(row[1].get("original_title"))
        ]
    watched_map = _watched_map(db)

    if sort == "year":
        rows.sort(key=lambda row: (row[1].get("name") or "").casefold())
        rows.sort(key=lambda row: info_year(row[1]) or 0, reverse=True)
    elif sort == "title":
        rows.sort(key=lambda row: (row[1].get("name") or "").casefold())
    else:
        rows.sort(key=lambda row: (row[1].get("name") or "").casefold())
        rows.sort(key=lambda row: row[3], reverse=True)
        # по умолчанию просмотренное уходит вниз; порядок внутри групп
        # остаётся «сначала новые»
        rows.sort(
            key=lambda row: (row[0], row[2]) in watched_map
            or bool(row[1].get("played"))
        )

    response.headers.update(CACHE_HEADERS)
    total = len(rows)
    start_index = (page - 1) * limit
    page_rows = rows[start_index : start_index + limit]
    items = [
        _card(
            tmdb_id,
            info,
            db,
            titles=titles,
            watched=(tmdb_id, "tv" if info.get("type") == "Series" else "movie")
            in watched_map,
        )
        for tmdb_id, info, _media, _added in page_rows
    ]
    return LibraryPage(
        items=items,
        page=page,
        limit=limit,
        total=total,
        has_more=start_index + limit < total,
        years=years,
    )


@router.get("/recent", response_model=list[Card])
def library_recent(
    response: Response,
    limit: int = Query(7, ge=1, le=20),
    db: Session = Depends(get_db),
) -> list[Card]:
    """Last added films and series, newest first."""
    library = jellyfin().library()
    # сортируем до сборки карточек: иначе на каждый запрос строились карточки
    # всех ~300 тайтлов медиатеки, а отдавались только последние limit
    ordered = sorted(
        library.items(),
        key=lambda pair: _added_at(pair[1]),
        reverse=True,
    )[:limit]
    titles: dict[tuple[int, str], Title] = {}
    if ordered:
        ids = {int(tmdb_id) for tmdb_id, _info in ordered}
        loaded = db.scalars(select(Title).where(Title.tmdb_id.in_(ids))).all()
        titles = {(title.tmdb_id, title.media_type): title for title in loaded}
    items = [
        _card(tmdb_id, info, db, titles=titles)
        for tmdb_id, info in ordered
    ]
    response.headers.update(CACHE_HEADERS)
    return items


def _added_at(info: dict) -> str:
    return str(info.get("added_at") or "")


POSTER_SIZES = {200, 250, 400, 600}
POSTER_TTL = 24 * 3600


@router.get("/poster/{item_id}")
def library_poster(
    item_id: str, request: Request, w: int = Query(default=400)
) -> Response:
    """Proxy Jellyfin posters so the API key never reaches the browser.

    Ответ кэшируется файлом на сутки: без этого каждая карточка ходила в
    Jellyfin (150–250 мс) на каждую загрузку страницы.
    """
    if w not in POSTER_SIZES:
        raise HTTPException(status_code=400, detail="недопустимый размер постера")
    client = jellyfin()
    if not client.enabled:
        raise HTTPException(status_code=404, detail="jellyfin is not configured")

    key = f"jellyfin-poster:{item_id}:{w}"
    tag = image_cache.etag(key)
    headers = {"ETag": tag, "Cache-Control": "public, max-age=86400"}
    if request.headers.get("if-none-match") == tag:
        return Response(status_code=304, headers=headers)

    if image_cache.is_fresh(key, POSTER_TTL):
        cached = image_cache.load(key)
        if cached is not None:
            data, content_type = cached
            return Response(content=data, media_type=content_type, headers=headers)

    url = client._url(f"/Items/{item_id}/Images/Primary")
    try:
        response = get_http().request(
            "jellyfin",
            "GET",
            url,
            params={"maxWidth": w, "quality": 90},
            headers=client._headers,
        )
    except UpstreamError as exc:
        raise HTTPException(status_code=502, detail="poster unavailable") from exc
    if response.status_code != 200:
        raise HTTPException(status_code=404, detail="poster not found")
    content_type = response.headers.get("Content-Type", "image/jpeg")
    image_cache.store(key, response.content, content_type)
    return Response(content=response.content, media_type=content_type, headers=headers)


@router.post("/refresh")
def refresh_library() -> dict:
    """Просит Jellyfin пересканировать библиотеку и сбрасывает кэш CinePick."""
    from ..cache import cache

    try:
        jellyfin().refresh_library()
    except UpstreamError as exc:
        raise HTTPException(status_code=502, detail=f"Jellyfin: {exc.message}") from exc
    cache.invalidate_service("jellyfin")
    return {"ok": True}
