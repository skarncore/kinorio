"""Русская биография персоны из официального API ru.wikipedia.org.

Нужна там, где TMDb не отдаёт русский текст: `ru-RU` биография пустая.
Связь с Википедией берём через Wikidata sitelink `ruwiki`, чтобы не
угадывать статью по имени. Кэш — 7 дней, запросы только при пустой
биографии TMDb.
"""

from __future__ import annotations

import logging
from typing import Any
from urllib.parse import quote

from ..cache import make_key
from ..http import get_http
from .base import cached_call

log = logging.getLogger(__name__)

WIKIDATA_API = "https://www.wikidata.org/w/api.php"
WIKIPEDIA_API = "https://ru.wikipedia.org/w/api.php"
WIKI_BIO_TTL = 7 * 24 * 3600
MAX_CHARS = 6000
USER_AGENT = "CinePick/1.0 (person page; self-hosted media assistant)"


def _wikidata_get(params: dict[str, Any]) -> dict[str, Any]:
    data = get_http().get_json(
        "wikidata",
        WIKIDATA_API,
        params={**params, "format": "json"},
        headers={"User-Agent": USER_AGENT},
    )
    return data if isinstance(data, dict) else {}


def _wikipedia_get(params: dict[str, Any]) -> dict[str, Any]:
    data = get_http().get_json(
        "wikipedia",
        WIKIPEDIA_API,
        params={**params, "format": "json", "formatversion": "2"},
        headers={"User-Agent": USER_AGENT},
    )
    return data if isinstance(data, dict) else {}


def _ruwiki_title(wikidata_id: str) -> str | None:
    data = _wikidata_get(
        {
            "action": "wbgetentities",
            "ids": wikidata_id,
            "props": "sitelinks",
            "sitefilter": "ruwiki",
        }
    )
    entity = (data.get("entities") or {}).get(wikidata_id) or {}
    title = ((entity.get("sitelinks") or {}).get("ruwiki") or {}).get("title")
    return str(title) if title else None


def _extract(title: str) -> str:
    data = _wikipedia_get(
        {
            "action": "query",
            "prop": "extracts",
            "explaintext": "1",
            "exintro": "1",
            "redirects": "1",
            "titles": title,
        }
    )
    pages = (data.get("query") or {}).get("pages") or []
    if isinstance(pages, dict):
        pages = list(pages.values())
    if not isinstance(pages, list):
        return ""
    for page in pages:
        if not isinstance(page, dict) or page.get("missing"):
            continue
        text = str(page.get("extract") or "").strip()
        if text:
            return text
    return ""


def biography(wikidata_id: str | None) -> dict[str, str | None]:
    """Вступление русской статьи Википедии; пусто, если статьи нет."""
    if not wikidata_id:
        return {"text": "", "url": None}

    def load() -> dict[str, str | None]:
        try:
            title = _ruwiki_title(str(wikidata_id))
            if not title:
                return {"text": "", "url": None}
            text = _extract(title)
            if not text:
                return {"text": "", "url": None}
            return {
                "text": text[:MAX_CHARS],
                "url": "https://ru.wikipedia.org/wiki/"
                + quote(title.replace(" ", "_"), safe=""),
            }
        except Exception:
            log.warning("wikipedia biography %s failed", wikidata_id, exc_info=True)
            return {"text": "", "url": None}

    return cached_call(
        "wikipedia",
        make_key("wikipedia", "bio", str(wikidata_id)),
        WIKI_BIO_TTL,
        load,
    )
