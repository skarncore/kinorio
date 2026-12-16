"""Каталог «популярное по категориям».

Источник — TMDb (официальный API), не IMDb. Пул популярных тайтлов
собирается раз в сутки, из него убирается медиатека и то, что ещё не
вышло, поэтому в списке остаются только запрашиваемые позиции.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from ..cache import make_key
from ..config import get_settings
from ..http import UpstreamError
from .base import cached_call, poster_url, poster_url_small
from .jellyfin import jellyfin, library_item
from .genres import names as genre_names
from .tmdb import CATALOG_KINDS, release_status_for, tmdb

KINDS = CATALOG_KINDS

# сколько страниц TMDb discover забирать в пул (20 тайтлов на страницу)
POOL_PAGES = 5

# фильм в прокате может быть «вышедшим» по дате премьеры, но без цифрового
# релиза запросить его нельзя — у свежих тайтлов уточняем цифровую дату
RECENT_DAYS = 120


def _is_released(client, title: dict[str, Any]) -> bool:
    if release_status_for(title) != "released":
        return False
    released = str(title.get("release_date") or "")
    recent = (date.today() - timedelta(days=RECENT_DAYS)).isoformat()
    if released and released >= recent:
        try:
            details = client.details(
                int(title["tmdb_id"]), media_type=str(title["media_type"])
            )
        except UpstreamError:
            return True
        return release_status_for(details) == "released"
    return True


def _pool(kind: str) -> list[dict[str, Any]]:
    settings = get_settings()

    def load() -> list[dict[str, Any]]:
        client = tmdb()
        try:
            library_map = jellyfin().library()
        except UpstreamError:
            library_map = {}
        items: list[dict[str, Any]] = []
        names = genre_names(client)
        for title in client.discover_catalog(kind, pages=POOL_PAGES):
            tmdb_id = int(title["tmdb_id"])
            media_type = str(title["media_type"])
            if library_item(library_map, tmdb_id, media_type) is not None:
                continue
            if not _is_released(client, title):
                continue
            items.append(
                {
                    "tmdb_id": tmdb_id,
                    "media_type": media_type,
                    "title": title.get("title") or "",
                    "original_title": title.get("original_title") or None,
                    "year": title.get("year"),
                    "poster_url": poster_url(tmdb_id, title.get("poster_path")),
                    "poster_url_small": poster_url_small(
                        tmdb_id, title.get("poster_path")
                    ),
                    "overview": title.get("overview") or None,
                    "release_date": title.get("release_date"),
                    "rating": round(float(title.get("vote_average") or 0), 1)
                    or None,
                    "vote_count": int(title.get("vote_count") or 0),
                    "genres": [
                        names[genre_id]
                        for genre_id in (title.get("genre_ids") or [])
                        if genre_id in names
                    ][:3],
                }
            )
        return items

    return cached_call(
        "tmdb",
        make_key("catalog4", kind),
        settings.catalog_ttl,
        load,
    )


def page(kind: str, offset: int = 0, limit: int = 42) -> dict[str, Any]:
    if kind not in KINDS:
        raise ValueError(f"unknown catalog kind: {kind}")
    pool = _pool(kind)
    offset = max(0, int(offset))
    limit = max(1, int(limit))
    items = pool[offset : offset + limit]
    return {
        "items": items,
        "total": len(pool),
        "offset": offset,
        "has_more": offset + len(items) < len(pool),
    }
