from __future__ import annotations

import threading
import time

from typing import Any

from ..cache import make_key
from ..config import get_settings

_search_lock = threading.Lock()
_last_search_started = 0.0
_slots: threading.BoundedSemaphore | None = None
_slots_guard = threading.Lock()


def _search_slots(concurrency: int) -> threading.BoundedSemaphore:
    global _slots
    with _slots_guard:
        if _slots is None:
            _slots = threading.BoundedSemaphore(max(1, int(concurrency)))
        return _slots
from ..http import UpstreamError, get_http
from ..mocks import fixtures
from .base import cached_call


def _cp1251_bytes(value: str) -> bytes | None:
    """Строка → байты cp1251, включая «неопределённые» байты вроде 0x98.

    .NET (Sonarr/Prowlarr) декодирует cp1251 мягче Python: байт 0x98
    становится U+0098, а не ошибкой. Без этого кракозябры с таким байтом
    не чинились.
    """
    out = bytearray()
    for ch in value:
        try:
            out += ch.encode("cp1251")
        except UnicodeEncodeError:
            code = ord(ch)
            if code > 0xFF:
                return None
            out.append(code)
    return bytes(out)


def _fix_encoding(value: Any) -> str | None:
    """Prowlarr отдаёт некоторые трекеры в CP1251 — чиним кракозябры.

    Строка «РћР±СЃРµСЃСЃРёСЏ» — это UTF-8, прочитанный как windows-1251;
    обратное преобразование даёт исходное название.
    """
    if not isinstance(value, str) or not value:
        return value
    raw = _cp1251_bytes(value)
    if raw is None:
        return value
    try:
        fixed = raw.decode("utf-8")
    except UnicodeDecodeError:
        return value
    return fixed if fixed != value else value


class ProwlarrClient:
    """Release lookup ONLY through Prowlarr. No direct indexer access."""

    def __init__(self) -> None:
        self.settings = get_settings()
        self.mock = self.settings.is_mock
        self.enabled = self.mock or bool(self.settings.prowlarr_url and self.settings.prowlarr_api_key)

    @property
    def _headers(self) -> dict[str, str]:
        return {"X-Api-Key": self.settings.prowlarr_api_key}

    def _throttled_search(
        self, query: str, media_type: str = "movie"
    ) -> list[dict[str, Any]]:
        """Глобальный троттлинг поисков Prowlarr.

        rtproxy ищет последовательно по каждому трекеру (13–30 с на запрос),
        поэтому пачка из 20 тайтлов ставила очередь длиннее, чем ждёт
        Prowlarr, и часть запросов получала unavailable/backoff. Здесь одно
        место: не больше prowlarr_concurrency одновременно и не чаще одного
        старта в prowlarr_min_interval_seconds.
        """
        global _last_search_started
        slots = _search_slots(int(self.settings.prowlarr_concurrency))
        with slots:
            with _search_lock:
                interval = max(0.0, float(self.settings.prowlarr_min_interval_seconds))
                wait = interval - (time.monotonic() - _last_search_started)
                if wait > 0:
                    time.sleep(wait)
                _last_search_started = time.monotonic()
            return self._search(query, media_type)

    def _search(self, query: str, media_type: str = "movie") -> list[dict[str, Any]]:
        categories = (
            self.settings.movie_category_ids
            if media_type == "movie"
            else self.settings.tv_category_ids
        )
        data = get_http().get_json(
            "prowlarr",
            f"{self.settings.prowlarr_url.rstrip('/')}/api/v1/search",
            params={
                "query": query,
                "type": "search",
                "categories": categories,
            },
            headers=self._headers,
            timeout=self.settings.prowlarr_timeout_seconds,
        )
        results = data if isinstance(data, list) else data.get("results", [])
        return [
            {
                "title": _fix_encoding(item.get("title")),
                "size": item.get("size"),
                "seeders": item.get("seeders"),
                "indexer": item.get("indexer"),
                "downloadUrl": item.get("downloadUrl"),
            }
            for item in results
        ]

    def indexer(self, indexer_id: int) -> dict[str, Any]:
        return get_http().get_json(
            "prowlarr",
            f"{self.settings.prowlarr_url.rstrip('/')}/api/v1/indexer/{int(indexer_id)}",
            headers=self._headers,
        )

    def test_indexer(self, indexer_id: int) -> tuple[bool, str | None]:
        """Проверка входа и поиска через Prowlarr (официальный API)."""
        base = self.settings.prowlarr_url.rstrip("/")
        try:
            item = self.indexer(indexer_id)
            get_http().request(
                "prowlarr",
                "POST",
                f"{base}/api/v1/indexer/test",
                json=item,
                headers=self._headers,
                timeout=120,
            )
        except UpstreamError as exc:
            return False, (exc.message or "ошибка")[:400]
        except Exception as exc:  # noqa: BLE001
            return False, str(exc)[:400]
        return True, None

    def set_indexer_enabled(self, indexer_id: int, enabled: bool) -> bool:
        """Включить или выключить индексатор в Prowlarr."""
        base = self.settings.prowlarr_url.rstrip("/")
        item = self.indexer(indexer_id)
        if bool(item.get("enable")) == bool(enabled):
            return False
        item["enable"] = bool(enabled)
        get_http().request(
            "prowlarr",
            "PUT",
            f"{base}/api/v1/indexer/{int(indexer_id)}",
            json=item,
            headers=self._headers,
            timeout=60,
        )
        return True

    def indexer_status(self) -> list[dict[str, Any]]:
        data = get_http().get_json(
            "prowlarr",
            f"{self.settings.prowlarr_url.rstrip('/')}/api/v1/indexerstatus",
            headers=self._headers,
        )
        return data if isinstance(data, list) else []

    def key_for(self, title: str, year: int | None, media_type: str = "movie") -> str:
        query = f"{title} {year}" if year else title
        return make_key("prowlarr", media_type, "search", query.lower())

    def is_cached(self, title: str, year: int | None, media_type: str = "movie") -> bool:
        from ..cache import cache

        return cache.contains(self.key_for(title, year, media_type))

    def releases(
        self,
        title: str,
        year: int | None,
        media_type: str = "movie",
        *,
        force: bool = False,
    ) -> list[dict[str, Any]]:
        if self.mock:
            for item in fixtures.ALL_TITLES:
                if item["title"] == title or item.get("original_title") == title:
                    return list(item.get("releases", []))
            return []

        if not self.enabled:
            raise RuntimeError("prowlarr is not configured")

        query = f"{title} {year}" if year else title
        key = self.key_for(title, year, media_type)

        def load() -> list[dict[str, Any]]:
            return self._throttled_search(query, media_type)

        if force:
            from ..cache import cache

            cache.delete(key)
        return cached_call(
            "prowlarr",
            key,
            self.settings.prowlarr_cache_ttl,
            load,
            ttl_for=lambda value: (
                self.settings.prowlarr_negative_ttl if not value else self.settings.prowlarr_cache_ttl
            ),
        )


def prowlarr() -> ProwlarrClient:
    return ProwlarrClient()
