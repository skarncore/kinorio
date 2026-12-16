"""Конфигурация Torznab-прокси из env.

Код не знает имён трекеров: slug, id Prowlarr, media, профиль нормализации,
caps и заголовок RSS приходят из `TORZNAB_INDEXERS` (JSON-список).
"""

from __future__ import annotations

import json
import logging
import re
from functools import lru_cache
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator

from .config import get_settings

log = logging.getLogger(__name__)

Media = Literal["tv", "movie"]
Profile = Literal["tv_ru", "tv_bilingual", "movie_title", "movie_q_only"]
Caps = Literal["tv", "movie", "movie_q_only"]

_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")
_DEFAULT_CAPS: dict[str, str] = {
    "tv_ru": "tv",
    "tv_bilingual": "tv",
    "movie_title": "movie",
    "movie_q_only": "movie_q_only",
}


class TorznabIndexer(BaseModel):
    slug: str
    indexer_id: int = Field(gt=0)
    media: Media
    profile: Profile
    caps: Caps | None = None
    channel_title: str = "CinePick"
    priority: int = 100
    prowlarr_name: str | None = None
    watch: bool = False

    @field_validator("slug")
    @classmethod
    def _slug(cls, value: str) -> str:
        value = value.strip()
        if not _SLUG.match(value):
            raise ValueError("slug: [a-z0-9-], 1–32 символа, с буквы/цифры")
        return value

    @field_validator("channel_title")
    @classmethod
    def _title(cls, value: str) -> str:
        return value.strip() or "CinePick"

    @model_validator(mode="after")
    def _caps(self) -> "TorznabIndexer":
        if self.caps is None:
            self.caps = _DEFAULT_CAPS[self.profile]  # type: ignore[assignment]
        return self


def _parse(raw: str) -> list[TorznabIndexer]:
    try:
        data = json.loads(raw or "[]")
    except ValueError:
        log.error("TORZNAB_INDEXERS: invalid JSON")
        return []
    if isinstance(data, dict):
        data = data.get("indexers") or []
    if not isinstance(data, list):
        log.error("TORZNAB_INDEXERS: expected a JSON list")
        return []
    result: list[TorznabIndexer] = []
    seen: set[str] = set()
    for item in data:
        try:
            indexer = TorznabIndexer.model_validate(item)
        except ValidationError as exc:
            log.error("TORZNAB_INDEXERS: invalid entry %s: %s", item, exc)
            continue
        if indexer.slug in seen:
            log.error("TORZNAB_INDEXERS: duplicate slug %s", indexer.slug)
            continue
        seen.add(indexer.slug)
        result.append(indexer)
    return result


@lru_cache(maxsize=8)
def _cached(raw: str) -> tuple[TorznabIndexer, ...]:
    return tuple(_parse(raw))


def indexers() -> list[TorznabIndexer]:
    return list(_cached(get_settings().torznab_indexers or "[]"))


def by_slug(slug: str) -> TorznabIndexer | None:
    return next((item for item in indexers() if item.slug == slug), None)


def watch_indexer() -> TorznabIndexer | None:
    """Индексатор для мониторинга: `TORZNAB_WATCH_SLUG` или первый watch."""
    slug = (get_settings().torznab_watch_slug or "").strip()
    if slug:
        return by_slug(slug)
    return next((item for item in indexers() if item.watch), None)


def packs_indexer() -> TorznabIndexer | None:
    """Индексатор для поиска паков: movie-title с наивысшим приоритетом."""
    movies = [item for item in indexers() if item.profile == "movie_title"]
    return min(movies, key=lambda item: (item.priority, item.slug)) if movies else None


def rank_for(row: dict[str, Any]) -> int:
    """Приоритет строки Prowlarr для паков: меньше — выше."""
    configured = indexers()
    if not configured:
        return 100
    by_id: dict[int, int] = {}
    by_name: dict[str, int] = {}
    for item in configured:
        by_id[item.indexer_id] = min(by_id.get(item.indexer_id, 100), item.priority)
        if item.prowlarr_name:
            key = item.prowlarr_name.strip().lower()
            by_name[key] = min(by_name.get(key, 100), item.priority)
    raw_id = row.get("indexerId")
    if raw_id is not None:
        try:
            found = by_id.get(int(raw_id))
        except (TypeError, ValueError):
            found = None
        if found is not None:
            return found
    name = str(row.get("indexer") or "").strip().lower()
    return by_name.get(name, 100)
