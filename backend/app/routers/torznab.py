"""Torznab-эндпоинты для Sonarr и Radarr.

Slug, id Prowlarr, media и профиль нормализации приходят из
`TORZNAB_INDEXERS`; в коде нет имён трекеров.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, Response

from .. import torznab_config
from ..config import get_settings
from ..services import torznab

router = APIRouter(prefix="/torznab", tags=["torznab"])

_CAPS = {
    "tv": torznab.TV_CAPS,
    "movie": torznab.MOVIE_CAPS,
    "movie_q_only": torznab.MOVIE_Q_ONLY_CAPS,
}


@router.get("/{indexer}/api", include_in_schema=False)
def torznab_api(
    indexer: str,
    apikey: str = Query(default=""),
    t: str = Query(default="search"),
    q: str = Query(default=""),
    season: int | None = Query(default=None),
    ep: int | None = Query(default=None),
    tvdbid: int | None = Query(default=None),
    imdbid: str | None = Query(default=None),
    tmdbid: int | None = Query(default=None),
    limit: int = Query(default=100),
    offset: int = Query(default=0),
) -> Response:
    settings = get_settings()
    config = torznab_config.by_slug(indexer)
    if config is None:
        raise HTTPException(status_code=404, detail="indexer not found")
    if apikey != (settings.torznab_api_key or ""):
        raise HTTPException(status_code=401, detail="invalid api key")

    if t == "caps":
        return Response(
            _CAPS[config.caps or "tv"], media_type="application/xml"
        )

    if config.media == "movie":
        if t not in ("search", "movie", "moviesearch"):
            raise HTTPException(
                status_code=400, detail=f"unsupported search type '{t}'"
            )
        if config.profile == "movie_q_only":
            if not q.strip():
                # проверка индексатора в Radarr идёт без q — отдаём ленту,
                # иначе Radarr не сохранит индексатор
                items = torznab.feed_releases(
                    limit=limit,
                    offset=offset,
                    movie=True,
                    indexer_id=config.indexer_id,
                )
            else:
                items = torznab.q_only_movie_releases(
                    query=q,
                    limit=limit,
                    offset=offset,
                    indexer_id=config.indexer_id,
                )
        else:
            if not q.strip() and not imdbid and not tmdbid:
                items = torznab.feed_releases(
                    limit=limit,
                    offset=offset,
                    movie=True,
                    indexer_id=config.indexer_id,
                )
            else:
                items = torznab.movie_releases(
                    query=q,
                    imdb_id=imdbid,
                    tmdb_id=tmdbid,
                    limit=limit,
                    offset=offset,
                    indexer_id=config.indexer_id,
                )
        return Response(
            torznab.feed(
                items,
                query=q,
                default_category=torznab.MOVIE_CATEGORY,
                channel_title=config.channel_title,
            ),
            media_type="application/rss+xml",
        )

    if t not in ("search", "tvsearch"):
        raise HTTPException(status_code=400, detail=f"unsupported search type '{t}'")
    items = torznab.releases(
        query=q,
        season=season,
        episode=ep,
        tvdb_id=tvdbid,
        limit=limit,
        offset=offset,
        indexer_id=config.indexer_id,
        bilingual=config.profile == "tv_bilingual",
    )
    return Response(
        torznab.feed(
            items, query=q, channel_title=config.channel_title
        ),
        media_type="application/rss+xml",
    )
