from __future__ import annotations

import logging
from typing import Any

from ..cache import make_key
from ..config import get_settings
from ..http import UpstreamError, get_http
from ..quality import meets_quality
from .base import cached_call, download_id_key, indexer_from_history, memoized

log = logging.getLogger(__name__)


class RadarrClient:
    def __init__(self) -> None:
        self.settings = get_settings()
        self.mock = self.settings.is_mock
        self.enabled = bool(self.settings.radarr_url and self.settings.radarr_api_key)

    @property
    def _headers(self) -> dict[str, str]:
        return {"X-Api-Key": self.settings.radarr_api_key}

    def add_movie(
        self, movie: dict[str, Any], quality_profile_id: int | None = None
    ) -> dict[str, Any]:
        if self.mock:
            return {"id": f"radarr-{movie['tmdb_id']}", "status": "requested"}
        if not self.enabled:
            raise RuntimeError("radarr is not configured")
        payload = {
            "tmdbId": movie["tmdb_id"],
            "title": movie.get("title"),
            "year": movie.get("year"),
            "qualityProfileId": quality_profile_id
            or self.settings.radarr_quality_profile_id,
            "rootFolderPath": self.settings.radarr_root_folder,
            "monitored": True,
            # не ждём цифрового релиза: если релиз уже есть (кинотеатры,
            # WEBRip), Radarr может его взять. Профиль качества всё равно
            # отсечёт мусор.
            "minimumAvailability": "inCinemas",
            "addOptions": {"searchForMovie": True},
        }
        response = get_http().request(
            "radarr",
            "POST",
            f"{self.settings.radarr_url.rstrip('/')}/api/v3/movie",
            json=payload,
            headers=self._headers,
        )
        return response.json()

    def remove_queue(self, record_id: int, *, blocklist: bool = True) -> None:
        """Снять загрузку из очереди (и из клиента) с блоклистом."""
        if self.mock or not self.enabled:
            return
        base = self.settings.radarr_url.rstrip("/")
        get_http().request(
            "radarr",
            "DELETE",
            f"{base}/api/v3/queue/{int(record_id)}",
            params={
                "removeFromClient": "true",
                "blocklist": str(bool(blocklist)).lower(),
            },
            headers=self._headers,
        )

    def grabbed_history(self, movie_id: int) -> dict[str, Any] | None:
        """Последнее событие «grabbed» по фильму — что именно качали."""
        if self.mock or not self.enabled:
            return None
        base = self.settings.radarr_url.rstrip("/")
        events = get_http().get_json(
            "radarr",
            f"{base}/api/v3/history/movie",
            params={"movieId": int(movie_id)},
            headers=self._headers,
        )
        for event in events if isinstance(events, list) else []:
            if str(event.get("eventType") or "") == "grabbed":
                return event
        return None

    def mark_history_failed(self, history_id: int) -> None:
        """Пометить загрузку неудачной — Radarr отправит релиз в блоклист."""
        if self.mock or not self.enabled:
            return
        base = self.settings.radarr_url.rstrip("/")
        get_http().request(
            "radarr",
            "POST",
            f"{base}/api/v3/history/failed/{int(history_id)}",
            headers=self._headers,
        )

    def delete_movie_file(self, file_id: int) -> None:
        """Удалить файл фильма, оставив сам фильм в Radarr."""
        if self.mock or not self.enabled:
            return
        base = self.settings.radarr_url.rstrip("/")
        get_http().request(
            "radarr",
            "DELETE",
            f"{base}/api/v3/moviefile/{int(file_id)}",
            headers=self._headers,
        )

    def set_monitored(self, movie_ids: list[int], monitored: bool = True) -> None:
        """Включить мониторинг пачкой (PUT /movie/editor).

        Заявка могла появиться у снятого с мониторинга фильма — Radarr его
        не ищет вообще, и заявка висит в «searching» вечно.
        """
        if self.mock or not self.enabled or not movie_ids:
            return
        base = self.settings.radarr_url.rstrip("/")
        get_http().request(
            "radarr",
            "PUT",
            f"{base}/api/v3/movie/editor",
            json={
                "movieIds": [int(item) for item in movie_ids],
                "monitored": bool(monitored),
            },
            headers=self._headers,
        )

    def _load_queue(self) -> list[dict[str, Any]]:
        if self.mock or not self.enabled:
            return []
        data = get_http().get_json(
            "radarr",
            f"{self.settings.radarr_url.rstrip('/')}/api/v3/queue",
            params={
                "pageSize": 100,
                "includeMovie": "true",
                "includeUnknownMovieItems": "false",
            },
            headers=self._headers,
        )
        return data.get("records", []) if isinstance(data, dict) else []

    def queue(self) -> list[dict[str, Any]]:
        return list(memoized("radarr:queue", 15, self._load_queue))

    def queue_fresh(self) -> list[dict[str, Any]]:
        """Очередь без 15-секундного кэша.

        Нужна сразу после захвата: кэш мог быть заполнен до него, и тогда
        подтверждение «раздача в очереди» было бы ложным.
        """
        return self._load_queue()

    def imported_history(self) -> list[dict[str, Any]]:
        if self.mock or not self.enabled:
            return []

        def load() -> list[dict[str, Any]]:
            return self._imported_history()

        return list(memoized("radarr:imported-history", 120, load))

    def _imported_history(self) -> list[dict[str, Any]]:
        data = get_http().get_json(
            "radarr",
            f"{self.settings.radarr_url.rstrip('/')}/api/v3/history",
            params={"pageSize": 50, "eventType": 3, "includeMovie": "true"},
            headers=self._headers,
        )
        return data.get("records", []) if isinstance(data, dict) else []

    def imported_download(self, download_id: str) -> bool | None:
        """Импортирован ли в Radarr конкретный торрент.

        `True` — в истории есть событие `downloadFolderImported` с этим
        `downloadId`; `False` — нет; `None` — проверить не удалось.
        Нужен, чтобы удаление записи из очереди не выглядело как успешный
        импорт: Radarr убирает её и при импорте, и при ручном удалении.
        """
        wanted = download_id_key(download_id)
        if self.mock or not self.enabled or not wanted:
            return None
        try:
            data = get_http().get_json(
                "radarr",
                f"{self.settings.radarr_url.rstrip('/')}/api/v3/history",
                params={
                    "downloadId": wanted,
                    "eventType": 3,
                    "pageSize": 1,
                    "includeMovie": "true",
                },
                headers=self._headers,
            )
        except Exception:
            log.warning("radarr history for %s failed", wanted, exc_info=True)
            return None
        return bool((data or {}).get("records"))

    def download_transition(self, download_id: str) -> dict[str, Any] | None:
        """Что стало с файлом при импорте: качество и была ли замена.

        Radarr при апгрейде сначала удаляет старый файл (`movieFileDeleted`
        с `reason: Upgrade`), потом импортирует новый. У события удаления
        `downloadId` пустой, поэтому искать надо по `movieId`, который
        берём из записи импорта. Для фильма, который уже лежал в медиатеке,
        это не «добавлено», а «обновлено качество».
        """
        wanted = download_id_key(download_id)
        if self.mock or not self.enabled or not wanted:
            return None
        try:
            data = get_http().get_json(
                "radarr",
                f"{self.settings.radarr_url.rstrip('/')}/api/v3/history",
                params={
                    "downloadId": wanted,
                    "eventType": 3,
                    "pageSize": 1,
                    "includeMovie": "true",
                },
                headers=self._headers,
            )
            records = (data or {}).get("records") or []
            if not records:
                return None
            imported = records[0]
            quality = self._quality_name(imported)
            movie_id = imported.get("movieId") or (imported.get("movie") or {}).get(
                "id"
            )
            if not movie_id:
                return {"quality": quality, "previous": None, "replaced": False}
            data = get_http().get_json(
                "radarr",
                f"{self.settings.radarr_url.rstrip('/')}/api/v3/history",
                params={
                    "movieId": int(movie_id),
                    "pageSize": 20,
                    "includeMovie": "true",
                },
                headers=self._headers,
            )
        except Exception:
            log.warning("radarr transition for %s failed", wanted, exc_info=True)
            return None
        previous = None
        imported_at = str(imported.get("date") or "")
        for record in (data or {}).get("records") or []:
            if str(record.get("eventType") or "") != "movieFileDeleted":
                continue
            reason = str((record.get("data") or {}).get("reason") or "").lower()
            if reason != "upgrade":
                continue
            # старое удаление другого файла не считаем: оно должно быть
            # не позже импорта, который мы проверяем
            if imported_at and str(record.get("date") or "") > imported_at:
                continue
            previous = self._quality_name(record)
            if previous:
                break
        return {
            "quality": quality,
            "previous": previous,
            "replaced": bool(previous),
        }

    @staticmethod
    def _quality_name(record: dict[str, Any]) -> str | None:
        return ((record.get("quality") or {}).get("quality") or {}).get("name")

    def indexer_for_download(self, download_id: str) -> str | None:
        """Индексер, который отдал торрент: запись `grabbed` в истории.

        Нужен, когда Radarr не смог импортировать файл: в вебхуке имени
        индексатора нет, а в истории оно сохраняется рядом с `downloadId`.
        """
        wanted = download_id_key(download_id)
        if self.mock or not self.enabled or not wanted:
            return None
        try:
            data = get_http().get_json(
                "radarr",
                f"{self.settings.radarr_url.rstrip('/')}/api/v3/history",
                params={"downloadId": wanted, "pageSize": 10},
                headers=self._headers,
            )
        except Exception:
            log.warning("radarr history for %s failed", wanted, exc_info=True)
            return None
        return indexer_from_history(data)

    def quality_profile(self, profile_id: int) -> dict[str, Any]:
        """Профиль качества Radarr целиком (allowed-качества и CF)."""

        def load() -> dict[str, Any]:
            data = get_http().get_json(
                "radarr",
                f"{self.settings.radarr_url.rstrip('/')}/api/v3/qualityprofile/{int(profile_id)}",
                headers=self._headers,
            )
            return data if isinstance(data, dict) else {}

        return cached_call(
            "status", make_key("radarr", "profile", int(profile_id)), 600, load
        )

    def quality_profile_names(self) -> dict[int, str]:
        """Все профили качества одним запросом и общим кэшем на 5 минут."""
        if self.mock or not self.enabled:
            return {}

        def load() -> dict[str, str]:
            data = get_http().get_json(
                "radarr",
                f"{self.settings.radarr_url.rstrip('/')}/api/v3/qualityprofile",
                headers=self._headers,
            )
            return {
                str(profile.get("id")): str(profile.get("name") or "")
                for profile in (data if isinstance(data, list) else [])
                if isinstance(profile, dict) and profile.get("id") is not None
            }

        cached = cached_call(
            "radarr", make_key("radarr", "quality-profiles"), 300, load
        )
        return {
            int(profile_id): name
            for profile_id, name in (cached or {}).items()
            if name
        }

    def quality_profile_name(self, profile_id: int | None = None) -> str:
        profile_id = profile_id or self.settings.radarr_quality_profile_id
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
                "radarr",
                f"{self.settings.radarr_url.rstrip('/')}/api/v3/indexer",
                headers=self._headers,
            )
            return [
                str(item.get("name"))
                for item in data
                if isinstance(item, dict) and item.get("name")
            ]

        return cached_call("radarr", make_key("radarr", "indexers"), 300, load)

    def movie_info(self, tmdb_id: int) -> dict[str, Any] | None:
        """Карточка фильма в Radarr: статус проката, цифровая дата, файл."""
        if self.mock or not self.enabled:
            return None
        base = self.settings.radarr_url.rstrip("/")

        def load() -> dict[str, Any] | None:
            try:
                movies = get_http().get_json(
                    "radarr",
                    f"{base}/api/v3/movie",
                    params={"tmdbId": tmdb_id},
                    headers=self._headers,
                )
            except UpstreamError:
                return None
            if isinstance(movies, list) and movies:
                return movies[0]
            return None

        return cached_call("status", make_key("radarr", "movie", tmdb_id), 60, load)

    def update_movie(self, movie_id: int, *, quality_profile_id: int) -> dict[str, Any]:
        """Сменить профиль качества у уже добавленного фильма."""
        if self.mock or not self.enabled:
            return {}
        base = self.settings.radarr_url.rstrip("/")
        movie = get_http().get_json(
            "radarr", f"{base}/api/v3/movie/{int(movie_id)}", headers=self._headers
        )
        movie["qualityProfileId"] = int(quality_profile_id)
        movie["monitored"] = True
        response = get_http().request(
            "radarr",
            "PUT",
            f"{base}/api/v3/movie/{int(movie_id)}",
            json=movie,
            headers=self._headers,
        )
        return response.json()

    def set_monitored(self, movie_id: int, monitored: bool) -> dict[str, Any]:
        """Включить/выключить мониторинг, не трогая профиль качества."""
        if self.mock or not self.enabled:
            return {}
        base = self.settings.radarr_url.rstrip("/")
        movie = get_http().get_json(
            "radarr", f"{base}/api/v3/movie/{int(movie_id)}", headers=self._headers
        )
        movie["monitored"] = bool(monitored)
        response = get_http().request(
            "radarr",
            "PUT",
            f"{base}/api/v3/movie/{int(movie_id)}",
            json=movie,
            headers=self._headers,
        )
        return response.json()

    def search_movie(self, movie_id: int) -> None:
        """Запустить поиск релиза для фильма (после смены профиля)."""
        if self.mock or not self.enabled:
            return
        base = self.settings.radarr_url.rstrip("/")
        get_http().request(
            "radarr",
            "POST",
            f"{base}/api/v3/command",
            json={"name": "MoviesSearch", "movieIds": [int(movie_id)]},
            headers=self._headers,
            retry=True,
        )

    def grab_release(self, guid: str, indexer_id: int, movie_id: int = 0) -> None:
        """Схватить конкретный релиз из выдачи (как Manual Grab в UI).

        movieId обязателен для релизов, которые Radarr не сопоставил сам
        (Unknown Movie): без него он отвечает 404 «Unable to find matching
        movie, will need to be manually provided».
        """
        if self.mock or not self.enabled or not guid:
            return
        base = self.settings.radarr_url.rstrip("/")
        payload: dict[str, Any] = {
            "guid": guid,
            "indexerId": int(indexer_id or 0),
        }
        if movie_id:
            payload["movieId"] = int(movie_id)
        get_http().request(
            "radarr",
            "POST",
            f"{base}/api/v3/release",
            json=payload,
            headers=self._headers,
            retry=True,
        )

    def search_releases(self, movie_id: int) -> list[dict[str, Any]]:
        """Кандидаты по всем индексаторам — как в Interactive Search."""
        if self.mock or not self.enabled:
            return []
        base = self.settings.radarr_url.rstrip("/")
        data = get_http().get_json(
            "radarr",
            f"{base}/api/v3/release",
            params={"movieId": int(movie_id)},
            headers=self._headers,
            timeout=300,
        )
        return data if isinstance(data, list) else []

    def manual_import_candidates(
        self, folder: str, movie_id: int
    ) -> list[dict[str, Any]]:
        """Что Radarr видит в папке загрузки для этого фильма.

        movieId в GET передавать нельзя: при movieId без downloadId Radarr
        игнорирует folder и сканирует папку самого фильма (ManualImportController:
        `if (movieId.HasValue && downloadId.IsNullOrWhiteSpace()) return
        GetMediaFiles(movieId)`). Папки ещё нет до импорта — Radarr отвечает
        500, кандидатов нет и импорт пака застревает. Фильм фиксируется
        позже, в POST ManualImport (movieId на каждый файл).
        """
        if self.mock or not self.enabled:
            return []
        base = self.settings.radarr_url.rstrip("/")
        data = get_http().get_json(
            "radarr",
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
        if self.mock or not self.enabled:
            return {}
        base = self.settings.radarr_url.rstrip("/")
        response = get_http().request(
            "radarr",
            "POST",
            f"{base}/api/v3/command",
            json={"name": "ManualImport", "files": files, "importMode": "move"},
            headers=self._headers,
            timeout=120,
        )
        return response.json()

    def delete_movie(self, movie_id: int, *, delete_files: bool = False) -> None:
        """Снимает фильм с мониторинга. Файлы по умолчанию не трогаем."""
        if self.mock or not self.enabled:
            return
        get_http().request(
            "radarr",
            "DELETE",
            f"{self.settings.radarr_url.rstrip('/')}/api/v3/movie/{int(movie_id)}",
            params={
                "deleteFiles": str(bool(delete_files)).lower(),
                "addImportExclusion": "false",
            },
            headers=self._headers,
        )

    def movies(self) -> list[dict[str, Any]]:
        """Все фильмы Radarr одним запросом (для статусов и сторожа файлов)."""
        if self.mock or not self.enabled:
            return []
        data = get_http().get_json(
            "radarr",
            f"{self.settings.radarr_url.rstrip('/')}/api/v3/movie",
            headers=self._headers,
        )
        return list(data) if isinstance(data, list) else []

    def snapshot(self) -> dict[int, dict[str, Any]]:
        """tmdb_id → {status, quality, movie_id, file_id, profile_id}.

        Одним проходом по /movie и /queue. Раньше на каждую заявку уходило
        два HTTP-запроса, и обход 50 заявок не укладывался в минуту —
        планировщик пропускал запуски, статусы «залипали».
        """
        if self.mock or not self.enabled:
            return {}
        base = self.settings.radarr_url.rstrip("/")
        movies = self.movies()
        try:
            queue = get_http().get_json(
                "radarr",
                f"{base}/api/v3/queue",
                params={"pageSize": 200, "includeMovie": "true"},
                headers=self._headers,
            )
        except UpstreamError:
            queue = {}
        queued = {
            int((record.get("movie") or {}).get("tmdbId") or 0)
            for record in (queue or {}).get("records", [])
        }
        result: dict[int, dict[str, Any]] = {}
        for movie in movies:
            tmdb_id = int(movie.get("tmdbId") or 0)
            if not tmdb_id:
                continue
            movie_file = movie.get("movieFile") or {}
            quality = ((movie_file.get("quality") or {}).get("quality") or {}).get(
                "name"
            )
            if movie.get("hasFile"):
                result[tmdb_id] = {
                    "status": "available",
                    "quality": quality,
                    "movie_id": int(movie.get("id") or 0),
                    "file_id": int(movie_file.get("id") or 0),
                    "profile_id": int(movie.get("qualityProfileId") or 0),
                }
            elif tmdb_id in queued:
                result[tmdb_id] = {"status": "downloading", "quality": None}
            else:
                result[tmdb_id] = {"status": "searching", "quality": None}
        return result

    def statuses(self) -> dict[int, str]:
        """tmdb_id → статус (без учёта запрошенного качества)."""
        return {key: str(value["status"]) for key, value in self.snapshot().items()}

    def status(self, tmdb_id: int, quality: str | None = None) -> str:
        if self.mock:
            return "requested"
        if not self.enabled:
            return "requested"
        base = self.settings.radarr_url.rstrip("/")
        movies = get_http().get_json(
            "radarr", f"{base}/api/v3/movie", params={"tmdbId": tmdb_id}, headers=self._headers
        )
        if isinstance(movies, list) and movies:
            item = movies[0]
            if item.get("hasFile"):
                movie_file = item.get("movieFile") or {}
                file_quality = (
                    (movie_file.get("quality") or {}).get("quality") or {}
                ).get("name")
                if not meets_quality(quality, file_quality):
                    # Файл есть, но ниже запрошенного: заявка ещё не выполнена.
                    return "upgrading"
                return "available"
            queue = get_http().get_json(
                "radarr",
                f"{base}/api/v3/queue",
                params={"pageSize": 50, "includeMovie": "true"},
                headers=self._headers,
            )
            for record in (queue or {}).get("records", []):
                if int((record.get("movie") or {}).get("tmdbId") or 0) == int(tmdb_id):
                    return "downloading"
            return "searching"
        return "requested"


def radarr() -> RadarrClient:
    return RadarrClient()
