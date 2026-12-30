from __future__ import annotations

import logging
from typing import Any

from ..cache import make_key
from ..config import get_settings
from ..http import UpstreamError, get_http
from .base import cached_call, download_id_key, indexer_from_history, memoized

log = logging.getLogger(__name__)

# Поиск TVDB через Sonarr (SkyHook) — редкий запрос при отсутствии TVDB ID
# в TMDb; результаты держим сутки, чтобы не дёргать Sonarr на каждом клике.
TVDB_LOOKUP_TTL = 86400


def season_progress(item: dict[str, Any]) -> tuple[int, int]:
    """(файлов, всего серий) по обычным сезонам, без спецвыпусков.

    `statistics.percentOfEpisodes` включает сезон 0, поэтому сериал со
    спецвыпусками не доходит до 100% и статус `available` не наступает.
    """
    files = 0
    total = 0
    for season in item.get("seasons") or []:
        if int(season.get("seasonNumber") or 0) <= 0:
            continue
        stats = season.get("statistics") or {}
        files += int(stats.get("episodeFileCount") or 0)
        total += int(stats.get("totalEpisodeCount") or 0)
    return files, total


def is_complete(item: dict[str, Any]) -> bool:
    """Все обычные серии на месте (спецвыпуски не мешают)."""
    files, total = season_progress(item)
    if total:
        return files >= total
    stats = item.get("statistics") or {}
    return float(stats.get("percentOfEpisodes") or 0) >= 100


class SonarrClient:
    def __init__(self) -> None:
        self.settings = get_settings()
        self.mock = self.settings.is_mock
        self.enabled = bool(self.settings.sonarr_url and self.settings.sonarr_api_key)

    @property
    def _headers(self) -> dict[str, str]:
        return {"X-Api-Key": self.settings.sonarr_api_key}

    def add_series(
        self,
        series: dict[str, Any],
        quality_profile_id: int | None = None,
        *,
        seasons: list[int] | None = None,
        monitor: str = "future",
        search: bool = True,
    ) -> dict[str, Any]:
        if self.mock:
            return {"id": f"sonarr-{series['tmdb_id']}", "status": "requested"}
        if not self.enabled:
            raise RuntimeError("sonarr is not configured")
        tvdb_id = series.get("tvdb_id")
        if not tvdb_id:
            raise UpstreamError(
                "sonarr", "для Sonarr нужен TVDB ID, а TMDb его не вернул", status=422
            )
        payload = {
            "tvdbId": tvdb_id,
            "title": series.get("title"),
            "year": series.get("year"),
            "qualityProfileId": quality_profile_id
            or self.settings.sonarr_quality_profile_id,
            "rootFolderPath": self.settings.sonarr_root_folder,
            "monitored": True,
            "addOptions": {
                "monitor": monitor,
                "searchForMissingEpisodes": bool(search),
            },
        }
        if seasons is not None:
            payload["seasons"] = [
                {"seasonNumber": int(number), "monitored": True} for number in seasons
            ]
        response = get_http().request(
            "sonarr",
            "POST",
            f"{self.settings.sonarr_url.rstrip('/')}/api/v3/series",
            json=payload,
            headers=self._headers,
        )
        return response.json()

    def find_by_tmdb(self, tmdb_id: int) -> int | None:
        """id сериала в Sonarr по TMDb (для пак-пути)."""
        if self.mock or not self.enabled:
            return None
        base = self.settings.sonarr_url.rstrip("/")
        data = get_http().get_json(
            "sonarr", f"{base}/api/v3/series", headers=self._headers
        )
        for item in data if isinstance(data, list) else []:
            if int(item.get("tmdbId") or 0) == int(tmdb_id):
                return int(item.get("id") or 0) or None
        return None

    def lookup(self, term: str) -> list[dict[str, Any]]:
        """Поиск сериала в TVDB через Sonarr (tmdb:<id>, название, tvdb:<id>)."""
        if self.mock or not self.enabled:
            return []
        normalized = term.strip()
        if not normalized:
            return []
        base = self.settings.sonarr_url.rstrip("/")

        def load() -> list[dict[str, Any]]:
            data = get_http().get_json(
                "sonarr",
                f"{base}/api/v3/series/lookup",
                params={"term": normalized},
                headers=self._headers,
            )
            return data if isinstance(data, list) else []

        result = cached_call(
            "sonarr",
            make_key("sonarr", "lookup", normalized.lower()),
            TVDB_LOOKUP_TTL,
            load,
        )
        return list(result)

    def find_by_tvdb(self, tvdb_id: int) -> dict[str, Any] | None:
        if self.mock or not self.enabled:
            return None
        base = self.settings.sonarr_url.rstrip("/")
        data = get_http().get_json("sonarr", f"{base}/api/v3/series", headers=self._headers)
        for item in data if isinstance(data, list) else []:
            if int(item.get("tvdbId") or 0) == int(tvdb_id):
                return item
        return None

    def series_detail(self, series_id: int) -> dict[str, Any] | None:
        if self.mock or not self.enabled:
            return None
        base = self.settings.sonarr_url.rstrip("/")
        return get_http().get_json(
            "sonarr", f"{base}/api/v3/series/{int(series_id)}", headers=self._headers
        )

    def update_series(self, series: dict[str, Any]) -> dict[str, Any]:
        base = self.settings.sonarr_url.rstrip("/")
        return get_http().request(
            "sonarr",
            "PUT",
            f"{base}/api/v3/series/{int(series['id'])}",
            json=series,
            headers=self._headers,
        ).json()

    def all_series(self) -> list[dict[str, Any]]:
        if self.mock or not self.enabled:
            return []

        def load() -> list[dict[str, Any]]:
            base = self.settings.sonarr_url.rstrip("/")
            data = get_http().get_json(
                "sonarr", f"{base}/api/v3/series", headers=self._headers
            )
            return data if isinstance(data, list) else []

        return list(memoized("sonarr:series", 30, load))

    def episodes(
        self, series_id: int, *, include_files: bool = False
    ) -> list[dict[str, Any]]:
        if self.mock or not self.enabled:
            return []
        base = self.settings.sonarr_url.rstrip("/")
        params: dict[str, Any] = {"seriesId": int(series_id)}
        if include_files:
            params["includeEpisodeFile"] = "true"
        data = get_http().get_json(
            "sonarr",
            f"{base}/api/v3/episode",
            params=params,
            headers=self._headers,
        )
        return data if isinstance(data, list) else []

    def quality_profile(self, profile_id: int) -> dict[str, Any]:
        """Профиль качества Sonarr целиком (allowed-качества и порядок)."""
        if self.mock or not self.enabled:
            return {}
        base = self.settings.sonarr_url.rstrip("/")
        data = get_http().get_json(
            "sonarr",
            f"{base}/api/v3/qualityprofile/{int(profile_id)}",
            headers=self._headers,
        )
        return data if isinstance(data, dict) else {}

    def remove_queue(self, record_id: int, *, blocklist: bool = True) -> None:
        """Снять загрузку из очереди Sonarr (и из клиента) с блоклистом."""
        if self.mock or not self.enabled:
            return
        base = self.settings.sonarr_url.rstrip("/")
        get_http().request(
            "sonarr",
            "DELETE",
            f"{base}/api/v3/queue/{int(record_id)}",
            params={
                "removeFromClient": "true",
                "blocklist": str(bool(blocklist)).lower(),
            },
            headers=self._headers,
        )

    def command(self, payload: dict[str, Any]) -> dict[str, Any]:
        base = self.settings.sonarr_url.rstrip("/")
        return get_http().request(
            "sonarr",
            "POST",
            f"{base}/api/v3/command",
            json=payload,
            headers=self._headers,
            retry=True,
        ).json()

    def command_status(self, command_id: int) -> dict[str, Any]:
        if self.mock or not self.enabled or not command_id:
            return {}
        base = self.settings.sonarr_url.rstrip("/")
        data = get_http().get_json(
            "sonarr",
            f"{base}/api/v3/command/{int(command_id)}",
            headers=self._headers,
        )
        return data if isinstance(data, dict) else {}

    def monitor_episodes(self, episode_ids: list[int], monitored: bool = True) -> None:
        base = self.settings.sonarr_url.rstrip("/")
        get_http().request(
            "sonarr",
            "PUT",
            f"{base}/api/v3/episode/monitor",
            json={"episodeIds": [int(item) for item in episode_ids], "monitored": monitored},
            headers=self._headers,
        )

    def search_episodes(self, episode_ids: list[int]) -> None:
        self.command(
            {"name": "EpisodeSearch", "episodeIds": [int(item) for item in episode_ids]}
        )

    def set_season_monitored(
        self, series_id: int, season: int, monitored: bool
    ) -> None:
        """Включить/снять мониторинг сезона вместе со всеми его сериями.

        PUT сериала меняет только флаг сезона — серии остаются как были,
        поэтому мониторинг серий выставляем отдельно. Sonarr скачивает
        только серии с `monitored=true`, без этого сезон «включён», но
        качать нечего.
        """
        if self.mock or not self.enabled:
            return
        detail = self.series_detail(series_id)
        if isinstance(detail, dict):
            for item in detail.get("seasons") or []:
                if int(item.get("seasonNumber") or 0) == int(season):
                    item["monitored"] = bool(monitored)
            self.update_series(detail)
        ids = [
            int(item["id"])
            for item in self.episodes(series_id)
            if int(item.get("seasonNumber") or 0) == int(season) and item.get("id")
        ]
        if ids:
            self.monitor_episodes(ids, monitored)
        if monitored:
            self.search_season(series_id, season)

    def search_season(self, series_id: int, season: int) -> None:
        self.command(
            {
                "name": "SeasonSearch",
                "seriesId": int(series_id),
                "seasonNumber": int(season),
            }
        )

    def delete_episode_file(self, file_id: int) -> None:
        base = self.settings.sonarr_url.rstrip("/")
        get_http().request(
            "sonarr",
            "DELETE",
            f"{base}/api/v3/episodefile/{int(file_id)}",
            headers=self._headers,
        )

    def history(self, series_id: int, page_size: int = 20) -> list[dict[str, Any]]:
        if self.mock or not self.enabled:
            return []
        base = self.settings.sonarr_url.rstrip("/")
        data = get_http().get_json(
            "sonarr",
            f"{base}/api/v3/history/series",
            params={
                "seriesId": int(series_id),
                "pageSize": int(page_size),
                "includeEpisode": "true",
                "includeSeries": "true",
                "sortKey": "date",
                "sortDirection": "descending",
            },
            headers=self._headers,
        )
        return data if isinstance(data, list) else []

    def episode(self, episode_id: int) -> dict[str, Any] | None:
        """Серия по id: история Sonarr отдаёт только episodeId."""
        if self.mock or not self.enabled:
            return None
        base = self.settings.sonarr_url.rstrip("/")
        try:
            data = get_http().get_json(
                "sonarr",
                f"{base}/api/v3/episode/{int(episode_id)}",
                headers=self._headers,
            )
        except UpstreamError:
            return None
        return data if isinstance(data, dict) else None

    def manual_import_candidates(
        self, folder: str, series_id: int
    ) -> list[dict[str, Any]]:
        """Что Sonarr видит в папке загрузки для этого сериала.

        seriesId в GET передавать нельзя: при seriesId без downloadId Sonarr
        игнорирует folder и отдаёт файлы из папки сериала, причём без
        filterExistingFiles — в ManualImport (importMode=move) могли уйти
        уже лежащие в медиатеке файлы. Сериал задаётся в POST
        (seriesId + episodeIds на каждый файл).
        """
        if self.mock or not self.enabled:
            return []
        base = self.settings.sonarr_url.rstrip("/")
        data = get_http().get_json(
            "sonarr",
            f"{base}/api/v3/manualimport",
            params={
                "folder": folder,
                "filterExistingFiles": "true",
            },
            headers=self._headers,
            timeout=120,
        )
        return data if isinstance(data, list) else []

    def manual_import(self, files: list[dict[str, Any]]) -> dict[str, Any]:
        """Импортировать файлы (мультисезонный пак Sonarr сам не берёт)."""
        if self.mock or not self.enabled:
            return {}
        base = self.settings.sonarr_url.rstrip("/")
        response = get_http().request(
            "sonarr",
            "POST",
            f"{base}/api/v3/command",
            json={"name": "ManualImport", "files": files, "importMode": "move"},
            headers=self._headers,
            timeout=120,
        )
        return response.json()

    def queue(self) -> list[dict[str, Any]]:
        if self.mock or not self.enabled:
            return []

        def load() -> list[dict[str, Any]]:
            data = get_http().get_json(
                "sonarr",
                f"{self.settings.sonarr_url.rstrip('/')}/api/v3/queue",
                params={"pageSize": 100, "includeSeries": "true"},
                headers=self._headers,
            )
            return data.get("records", []) if isinstance(data, dict) else []

        return list(memoized("sonarr:queue", 15, load))

    def imported_history(self) -> list[dict[str, Any]]:
        if self.mock or not self.enabled:
            return []

        def load() -> list[dict[str, Any]]:
            return self._imported_history()

        return list(memoized("sonarr:imported-history", 120, load))

    def _imported_history(self) -> list[dict[str, Any]]:
        data = get_http().get_json(
            "sonarr",
            f"{self.settings.sonarr_url.rstrip('/')}/api/v3/history",
            params={"pageSize": 50, "eventType": 3, "includeSeries": "true"},
            headers=self._headers,
        )
        return data.get("records", []) if isinstance(data, dict) else []

    def indexer_for_download(self, download_id: str) -> str | None:
        """Индексер, который отдал торрент: запись `grabbed` в истории."""
        wanted = download_id_key(download_id)
        if self.mock or not self.enabled or not wanted:
            return None
        try:
            data = get_http().get_json(
                "sonarr",
                f"{self.settings.sonarr_url.rstrip('/')}/api/v3/history",
                params={"downloadId": wanted, "pageSize": 10},
                headers=self._headers,
            )
        except Exception:
            log.warning("sonarr history for %s failed", wanted, exc_info=True)
            return None
        return indexer_from_history(data)

    def quality_profile_names(self) -> dict[int, str]:
        """Все профили качества одним запросом и общим кэшем на 5 минут."""
        if self.mock or not self.enabled:
            return {}

        def load() -> dict[str, str]:
            data = get_http().get_json(
                "sonarr",
                f"{self.settings.sonarr_url.rstrip('/')}/api/v3/qualityprofile",
                headers=self._headers,
            )
            return {
                str(profile.get("id")): str(profile.get("name") or "")
                for profile in (data if isinstance(data, list) else [])
                if isinstance(profile, dict) and profile.get("id") is not None
            }

        cached = cached_call(
            "sonarr", make_key("sonarr", "quality-profiles"), 300, load
        )
        return {
            int(profile_id): name
            for profile_id, name in (cached or {}).items()
            if name
        }

    def quality_profile_name(self, profile_id: int | None = None) -> str:
        profile_id = profile_id or self.settings.sonarr_quality_profile_id
        if self.mock or not self.enabled:
            return f"профиль {profile_id}"
        return self.quality_profile_names().get(int(profile_id)) or (
            f"профиль {profile_id}"
        )

    def indexer_names(self) -> list[str]:
        if self.mock or not self.enabled:
            return []

        def load() -> list[str]:
            data = get_http().get_json(
                "sonarr",
                f"{self.settings.sonarr_url.rstrip('/')}/api/v3/indexer",
                headers=self._headers,
            )
            return [
                str(item.get("name"))
                for item in data
                if isinstance(item, dict) and item.get("name")
            ]

        return cached_call("sonarr", make_key("sonarr", "indexers"), 300, load)

    def search_series(self, series_id: int) -> None:
        """Запустить поиск по сериалу (после смены профиля качества)."""
        if self.mock or not self.enabled:
            return
        self.command({"name": "SeriesSearch", "seriesId": int(series_id)})

    def delete_series(self, series_id: int, *, delete_files: bool = False) -> None:
        """Снимает сериал с мониторинга. Файлы по умолчанию не трогаем."""
        if self.mock or not self.enabled:
            return
        get_http().request(
            "sonarr",
            "DELETE",
            f"{self.settings.sonarr_url.rstrip('/')}/api/v3/series/{int(series_id)}",
            params={
                "deleteFiles": str(bool(delete_files)).lower(),
                "addImportListExclusion": "false",
            },
            headers=self._headers,
        )

    def statuses(self) -> dict[int, str]:
        """seriesId → статус: сериалы и очередь одним проходом."""
        if self.mock or not self.enabled:
            return {}
        base = self.settings.sonarr_url.rstrip("/")
        try:
            series = get_http().get_json(
                "sonarr", f"{base}/api/v3/series", headers=self._headers
            )
        except UpstreamError:
            return {}
        try:
            queue = get_http().get_json(
                "sonarr",
                f"{base}/api/v3/queue",
                params={"pageSize": 200, "includeSeries": "true"},
                headers=self._headers,
            )
        except UpstreamError:
            queue = {}
        queued = {
            int(record.get("seriesId") or 0)
            for record in (queue or {}).get("records", [])
        }
        result: dict[int, str] = {}
        for item in series if isinstance(series, list) else []:
            series_id = int(item.get("id") or 0)
            if not series_id:
                continue
            if is_complete(item):
                result[series_id] = "available"
            elif series_id in queued:
                result[series_id] = "downloading"
            else:
                result[series_id] = "searching"
        return result

    def status(self, series_id: int) -> str:
        if self.mock:
            return "requested"
        if not self.enabled:
            return "requested"
        base = self.settings.sonarr_url.rstrip("/")
        try:
            item = get_http().get_json(
                "sonarr",
                f"{base}/api/v3/series/{series_id}",
                headers=self._headers,
            )
        except UpstreamError:
            return "requested"
        if is_complete(item or {}):
            return "available"
        # «скачивается» — только если серия реально в очереди Sonarr;
        # иначе заявка просто ждёт выхода серий
        try:
            queue = get_http().get_json(
                "sonarr",
                f"{base}/api/v3/queue",
                params={"pageSize": 50, "includeSeries": "true"},
                headers=self._headers,
            )
        except UpstreamError:
            return "requested"
        for record in (queue or {}).get("records", []):
            if int(record.get("seriesId") or 0) == int(series_id):
                return "downloading"
        return "requested"


def sonarr() -> SonarrClient:
    return SonarrClient()
