from __future__ import annotations

import logging
import os
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any

from ..cache import cache, make_key
from ..config import get_settings
from ..http import get_http
from ..mocks import fixtures
from ..quality import library_quality_label
from .base import cached_call

TICKS = 10_000_000
# Титры занимают до 10%: серия с прогрессом от 90% считается просмотренной.
WATCHED_RATIO = 0.90

HDR_VALUES = {"HDR", "HDR10", "HDR10+", "HLG", "DOVI", "DOLBYVISION", "DOLBY VISION"}

# контейнер Jellyfin → MIME для Media3; None — пусть сниффит сам
CONTAINER_MIME = {
    "mkv": "video/x-matroska",
    "webm": "video/webm",
    "mp4": "video/mp4",
    "m4v": "video/mp4",
    "mov": "video/quicktime",
    "avi": "video/x-msvideo",
    "ts": "video/mp2t",
    "m2ts": "video/mp2t",
    "mpg": "video/mpeg",
    "mpeg": "video/mpeg",
    "flv": "video/x-flv",
    "wmv": "video/x-ms-wmv",
    "ogv": "video/ogg",
}


def mime_for_container(container: Any) -> str | None:
    text = str(container or "").split(",")[0].strip().lower()
    return CONTAINER_MIME.get(text)


def season_number(value: Any) -> int:
    """Номер сезона Jellyfin; без сезонной папки Jellyfin отдаёт None — сезон 1."""
    if value is None:
        return 1
    try:
        return int(value)
    except (TypeError, ValueError):
        return 1


def _mtime_iso(timestamp: float) -> str:
    return datetime.fromtimestamp(timestamp, tz=timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%S.%fZ"
    )


def media_added_at(path: Any) -> str | None:
    """Дата добавления файла/сериала по mtime видео.

    После пересканирования Jellyfin теряет DateCreated у сериалов; файлы на
    диске сохраняют mtime. Для сериала берём самую раннюю серию. Если /media
    не смонтирован или пути нет — None, вызывающий код оставит DateCreated.
    """
    raw = str(path or "")
    if not raw:
        return None
    try:
        if os.path.isfile(raw):
            return _mtime_iso(os.stat(raw).st_mtime)
        if not os.path.isdir(raw):
            return None
        earliest: float | None = None
        for root, _dirs, files in os.walk(raw):
            for name in files:
                suffix = os.path.splitext(name)[1].lower().lstrip(".")
                if suffix not in CONTAINER_MIME:
                    continue
                try:
                    mtime = os.stat(os.path.join(root, name)).st_mtime
                except OSError:
                    continue
                if earliest is None or mtime < earliest:
                    earliest = mtime
        return _mtime_iso(earliest) if earliest is not None else None
    except OSError:
        return None



def _is_hdr(value: Any) -> bool:
    text = str(value or "").upper()
    return text in HDR_VALUES

log = logging.getLogger(__name__)

# свежий снимок библиотеки и суточный запасной на случай пересборки
LIBRARY_STALE_TTL = 86400
SERIES_QUALITY_WORKERS = 4
# v2: ключ — (tmdb_id, media_type). У фильма и сериала TMDb id могут
# совпасть (например, 676), и старый словарь по одному tmdb_id терял один
# из двух элементов медиатеки.
LIBRARY_CACHE_KIND = "library-v2"
LIBRARY_STALE_CACHE_KIND = "library-last-v2"

LibraryKey = tuple[int, str]


def _media_type_of_info(info: dict[str, Any]) -> str:
    media = str(info.get("media_type") or "").strip().lower()
    if media:
        return media
    return "tv" if str(info.get("type") or "") == "Series" else "movie"


def iter_library(library: dict[Any, dict[str, Any]] | None):
    """Идём по медиатеке, понимая и новый (tmdb_id, media_type), и старый int-ключ."""
    for raw_key, info in (library or {}).items():
        if not isinstance(info, dict):
            continue
        if isinstance(raw_key, tuple) and len(raw_key) == 2:
            try:
                tmdb_id = int(raw_key[0])
            except (TypeError, ValueError):
                continue
            media_type = str(raw_key[1] or "").strip().lower() or _media_type_of_info(info)
        else:
            try:
                tmdb_id = int(raw_key)
            except (TypeError, ValueError):
                continue
            media_type = _media_type_of_info(info)
        yield tmdb_id, media_type, info


def encode_library(data: dict[LibraryKey, dict[str, Any]]) -> dict[str, Any]:
    """Словарь для JSON-кэша: ключи tuple в JSON превращаем в 'media:tmdb_id'."""
    return {
        f"{media}:{int(tmdb_id)}": info
        for (tmdb_id, media), info in data.items()
    }


def decode_library(payload: Any) -> dict[LibraryKey, dict[str, Any]]:
    if not isinstance(payload, dict):
        return {}
    result: dict[LibraryKey, dict[str, Any]] = {}
    for raw_key, info in payload.items():
        if not isinstance(info, dict):
            continue
        media = _media_type_of_info(info)
        if isinstance(raw_key, str) and ":" in raw_key:
            stored_media, raw_id = raw_key.split(":", 1)
            try:
                tmdb_id = int(raw_id)
            except ValueError:
                continue
            media = stored_media.strip().lower() or media
        else:
            try:
                tmdb_id = int(raw_key)
            except (TypeError, ValueError):
                continue
        result[(tmdb_id, media)] = info
    return result


_library_refresh_lock = threading.Lock()
_library_refreshing = False


class JellyfinClient:
    def __init__(self) -> None:
        self.settings = get_settings()
        self.mock = self.settings.is_mock
        self.token = (
            self.settings.jellyfin_api_key or self.settings.jellyfin_user_token
        )
        self.enabled = self.mock or bool(self.settings.jellyfin_url and self.token)

    # -- helpers -----------------------------------------------------------
    def _url(self, path: str) -> str:
        return f"{self.settings.jellyfin_url.rstrip('/')}{path}"

    @property
    def _headers(self) -> dict[str, str]:
        # Jellyfin 12.x rejects X-Emby-Token; MediaBrowser auth works on 10.x–12.x.
        token = self.settings.jellyfin_api_key or self.settings.jellyfin_user_token
        return {"Authorization": f'MediaBrowser Token="{token}"'}

    def _resolve_user(self) -> str | None:
        if self.settings.jellyfin_user_id:
            return self.settings.jellyfin_user_id
        if not self.enabled:
            return None

        def load() -> str | None:
            data = get_http().get_json(
                "jellyfin", self._url("/Users"), headers=self._headers
            )
            users = data if isinstance(data, list) else data.get("Items", [])
            admins = [
                user
                for user in users
                if (user.get("Policy") or {}).get("IsAdministrator")
            ]
            picked = admins[0] if admins else (users[0] if users else None)
            return (picked or {}).get("Id")

        try:
            return cached_call(
                "jellyfin",
                make_key("jellyfin", "user"),
                86400,
                load,
            )
        except Exception:
            return None

    def _items(self, params: dict[str, Any]) -> list[dict[str, Any]]:
        user = self._resolve_user()
        path = f"/Users/{user}/Items" if user else "/Items"
        query = {
            "Recursive": "true",
            "IncludeItemTypes": "Movie,Series",
            "Fields": "Path,ProviderIds,MediaSources,MediaStreams,UserData,OriginalTitle,DateCreated,Genres",
            "EnableImages": "false",
            **params,
        }
        data = get_http().get_json(
            "jellyfin", self._url(path), params=query, headers=self._headers
        )
        return data.get("Items", [])

    def _all_items(self, params: dict[str, Any]) -> list[dict[str, Any]]:
        """Paginated fetch — avoids the 5000-item cap on large libraries."""
        batch_size = 500
        start = 0
        result: list[dict[str, Any]] = []
        while True:
            batch = self._items({**params, "Limit": batch_size, "StartIndex": start})
            result.extend(batch)
            if len(batch) < batch_size:
                break
            start += batch_size
        return result

    def _normalize(
        self, item: dict[str, Any], tmdb_fallback: int | None = None
    ) -> dict[str, Any] | None:
        provider_ids = item.get("ProviderIds") or {}
        tmdb_raw = provider_ids.get("Tmdb")
        tmdb_id = 0
        if tmdb_raw:
            try:
                tmdb_id = int(tmdb_raw)
            except (TypeError, ValueError):
                tmdb_id = 0
        elif tmdb_fallback:
            # Jellyfin иногда не сопоставляет сериал с TMDb (новые/редкие
            # тайтлы) и ProviderIds пуст. Без tmdb_id карточка выпадала из
            # медиатеки; берём id из Sonarr по совпадению пути.
            tmdb_id = int(tmdb_fallback)
        if not tmdb_id:
            return None

        sources = item.get("MediaSources") or []
        height = 0
        width = 0
        hdr = False
        audio_tracks: list[dict[str, Any]] = []
        for source in sources:
            if source.get("Height"):
                height = max(height, int(source["Height"]))
            if source.get("Width"):
                width = max(width, int(source["Width"]))
            if _is_hdr(source.get("VideoRange")) or _is_hdr(source.get("VideoRangeType")):
                hdr = True
            for stream in source.get("MediaStreams") or []:
                stream_type = stream.get("Type")
                if stream_type == "Video":
                    if stream.get("Height"):
                        height = max(height, int(stream["Height"]))
                    if stream.get("Width"):
                        width = max(width, int(stream["Width"]))
                    if _is_hdr(stream.get("VideoRange")) or _is_hdr(stream.get("VideoRangeType")):
                        hdr = True
                elif stream_type == "Audio":
                    track = {
                        "language": stream.get("Language"),
                        "title": stream.get("DisplayTitle") or stream.get("Title"),
                        "codec": stream.get("Codec"),
                        "channels": int(stream["Channels"]) if stream.get("Channels") else None,
                    }
                    if track not in audio_tracks:
                        audio_tracks.append(track)
        resolution = max(width, height) or None

        user_data = item.get("UserData") or {}
        media_type = "tv" if str(item.get("Type") or "") == "Series" else "movie"
        return {
            "tmdb_id": tmdb_id,
            "media_type": media_type,
            "title": item.get("Name"),
            "item_id": item.get("Id"),
            "name": item.get("Name"),
            "original_title": item.get("OriginalTitle"),
            "year": item.get("ProductionYear"),
            "type": item.get("Type"),
            "height": height or None,
            "width": width or None,
            "resolution": resolution,
            "hdr": hdr,
            "audio_tracks": audio_tracks,
            "quality": library_quality_label(resolution, hdr),
            "genres": [str(item) for item in (item.get("Genres") or [])][:3],
            "played": bool(user_data.get("Played")),
            "added_at": media_added_at(item.get("Path")) or item.get("DateCreated"),
        }

    # -- public ------------------------------------------------------------
    def _series_quality(self, series_id: str) -> dict[str, Any]:
        """Качество сериала по его сериям: у Series нет MediaSources."""
        if not series_id:
            return {"height": None, "hdr": False}

        def load() -> dict[str, Any]:
            data = get_http().get_json(
                "jellyfin",
                self._url(f"/Shows/{series_id}/Episodes"),
                params={
                    "Fields": "MediaSources,MediaStreams",
                    "EnableImages": "false",
                    "Limit": 2000,
                },
                headers=self._headers,
            )
            width = 0
            height = 0
            hdr = False
            for row in data.get("Items") or []:
                for source in row.get("MediaSources") or []:
                    if source.get("Width"):
                        width = max(width, int(source["Width"]))
                    if source.get("Height"):
                        height = max(height, int(source["Height"]))
                    if _is_hdr(source.get("VideoRange")) or _is_hdr(source.get("VideoRangeType")):
                        hdr = True
                    for stream in source.get("MediaStreams") or []:
                        if stream.get("Type") != "Video":
                            continue
                        if stream.get("Width"):
                            width = max(width, int(stream["Width"]))
                        if stream.get("Height"):
                            height = max(height, int(stream["Height"]))
                        if _is_hdr(stream.get("VideoRange")) or _is_hdr(stream.get("VideoRangeType")):
                            hdr = True
            # у широкоэкранных фильмов height = 800, поэтому качество считаем
            # по большей стороне кадра
            resolution = max(width, height) or None
            return {"height": resolution, "hdr": hdr}

        try:
            return cached_call(
                "jellyfin",
                make_key("jellyfin", "series-quality", series_id),
                3600,
                load,
            )
        except Exception:
            return {"height": None, "hdr": False}

    def library(self) -> dict[LibraryKey, dict[str, Any]]:
        if self.mock:
            result: dict[LibraryKey, dict[str, Any]] = {}
            for item in fixtures.library_items():
                normalized = self._normalize(item)
                if normalized:
                    result[(int(normalized["tmdb_id"]), _media_type_of_info(normalized))] = normalized
            return result

        if not self.enabled:
            return {}

        fresh_key = make_key("jellyfin", LIBRARY_CACHE_KIND)
        stale_key = make_key("jellyfin", LIBRARY_STALE_CACHE_KIND)

        fresh = cache.get(fresh_key)
        if isinstance(fresh, dict):
            return decode_library(fresh)

        stale = cache.get(stale_key)
        if isinstance(stale, dict):
            # отдаём прошлый снимок сразу, пересобираем в фоне
            self._refresh_library_async()
            return decode_library(stale)

        data = self._build_library()
        self._store_library(data)
        return dict(data)

    def _store_library(self, data: dict[LibraryKey, dict[str, Any]]) -> None:
        ttl = max(5, int(self.settings.jellyfin_library_ttl))
        payload = encode_library(data)
        cache.set("jellyfin", make_key("jellyfin", LIBRARY_CACHE_KIND), payload, ttl)
        cache.set(
            "jellyfin",
            make_key("jellyfin", LIBRARY_STALE_CACHE_KIND),
            payload,
            LIBRARY_STALE_TTL,
        )

    @staticmethod
    def _sonarr_tmdb_by_path() -> dict[str, int]:
        """TMDb id сериалов Sonarr по их пути — для артефактов Jellyfin без ProviderIds."""
        try:
            from .sonarr import sonarr

            rows = sonarr().all_series()
        except Exception:
            return {}
        mapping: dict[str, int] = {}
        for row in rows:
            path = str(row.get("path") or "").rstrip("/").casefold()
            tmdb_id = int(row.get("tmdbId") or 0)
            if path and tmdb_id:
                mapping[path] = tmdb_id
        return mapping

    # «Shrek (2001)» → название и год; Jellyfin иногда отдаёт элементы без
    # ProviderIds, если его провайдер TMDb не успел/не смог обновить метаданные.
    _TITLE_YEAR_RE = re.compile(r"^(.*?)\s*\((\d{4})\)\s*$")
    _NAME_CLEAN_RE = re.compile(r"[^0-9a-zа-я]+")

    @classmethod
    def _norm_title_name(cls, value: Any) -> str:
        text = str(value or "").casefold().replace("ё", "е")
        return cls._NAME_CLEAN_RE.sub(" ", text).strip()

    @classmethod
    def _title_tmdb_index(
        cls,
    ) -> tuple[dict[tuple[str, int, str], int], dict[tuple[str, str], set[int]]]:
        """Индекс локальной БД titles: нормализованное имя (+год) → TMDb id.

        Нужен только как fallback для элементов Jellyfin без ProviderIds:
        не тратит внешние API и не зависит от доступности TMDb у Jellyfin.
        """
        from sqlalchemy import select

        from ..db import SessionLocal
        from ..models import Title

        by_year: dict[tuple[str, int, str], int] = {}
        by_name: dict[tuple[str, str], set[int]] = {}
        try:
            with SessionLocal() as db:
                rows = db.execute(
                    select(
                        Title.tmdb_id,
                        Title.media_type,
                        Title.title,
                        Title.original_title,
                        Title.year,
                    )
                ).all()
        except Exception:
            log.warning("library tmdb fallback index failed", exc_info=True)
            return by_year, by_name
        for tmdb_id, media_type, title, original_title, year in rows:
            media = "tv" if media_type == "tv" else "movie"
            names = {
                cls._norm_title_name(title),
                cls._norm_title_name(original_title),
            }
            names.discard("")
            for name in names:
                by_name.setdefault((name, media), set()).add(int(tmdb_id))
                if year:
                    key = (name, int(year), media)
                    existing = by_year.get(key)
                    if existing is None:
                        by_year[key] = int(tmdb_id)
                    elif existing != int(tmdb_id):
                        # два разных тайтла с тем же названием и годом — не угадываем
                        by_year[key] = 0
        return by_year, by_name

    @classmethod
    def _title_tmdb_lookup(
        cls,
        item: dict[str, Any],
        by_year: dict[tuple[str, int, str], int],
        by_name: dict[tuple[str, str], set[int]],
    ) -> int | None:
        raw_name = str(item.get("Name") or "")
        year_value: Any = item.get("ProductionYear")
        match = cls._TITLE_YEAR_RE.match(raw_name)
        if match:
            raw_name = match.group(1)
            year_value = match.group(2)
        try:
            year = int(year_value) if year_value else 0
        except (TypeError, ValueError):
            year = 0
        media = "tv" if str(item.get("Type") or "") == "Series" else "movie"
        name = cls._norm_title_name(raw_name)
        if not name:
            return None
        if year:
            exact = by_year.get((name, year, media))
            if exact:
                return exact
        candidates = by_name.get((name, media)) or set()
        if len(candidates) == 1:
            return next(iter(candidates))
        return None

    def _build_library(self) -> dict[LibraryKey, dict[str, Any]]:
        """Собирает медиатеку: фильмы сразу, качество сериалов параллельно."""
        result: dict[LibraryKey, dict[str, Any]] = {}
        series: list[dict[str, Any]] = []
        by_path = self._sonarr_tmdb_by_path()
        title_by_year: dict[tuple[str, int, str], int] | None = None
        title_by_name: dict[tuple[str, str], set[int]] = {}
        for raw in self._all_items({}):
            fallback = None
            if by_path:
                path = str(raw.get("Path") or "").rstrip("/").casefold()
                fallback = by_path.get(path)
            provider_ids = raw.get("ProviderIds") or {}
            if not fallback and not provider_ids.get("Tmdb"):
                if title_by_year is None:
                    title_by_year, title_by_name = self._title_tmdb_index()
                fallback = self._title_tmdb_lookup(raw, title_by_year, title_by_name)
            normalized = self._normalize(raw, fallback)
            if not normalized:
                continue
            if normalized.get("media_type") == "tv" and not normalized.get("resolution"):
                series.append(normalized)
            key = (int(normalized["tmdb_id"]), _media_type_of_info(normalized))
            result[key] = normalized

        if series:
            with ThreadPoolExecutor(max_workers=SERIES_QUALITY_WORKERS) as pool:
                qualities = list(
                    pool.map(
                        lambda item: self._series_quality(str(item.get("item_id") or "")),
                        series,
                    )
                )
            for normalized, quality in zip(series, qualities):
                height = quality.get("height")
                if height:
                    normalized["height"] = height
                    normalized["resolution"] = height
                    normalized["hdr"] = bool(quality.get("hdr"))
                    normalized["quality"] = library_quality_label(
                        height, bool(quality.get("hdr"))
                    )
        return result

    def _refresh_library_async(self) -> None:
        """Пересборка под локом: параллельные запросы не плодят сканы."""
        global _library_refreshing
        with _library_refresh_lock:
            if _library_refreshing:
                return
            _library_refreshing = True

        def run() -> None:
            global _library_refreshing
            try:
                self._store_library(self._build_library())
            except Exception:
                log.warning("jellyfin library refresh failed", exc_info=True)
            finally:
                with _library_refresh_lock:
                    _library_refreshing = False

        threading.Thread(target=run, name="jellyfin-library", daemon=True).start()

    @staticmethod
    def episode_state(row: dict[str, Any]) -> dict[str, Any]:
        """Состояние серии по данным Jellyfin: файл, просмотр, позиция."""
        user_data = row.get("UserData") or {}
        position = int(user_data.get("PlaybackPositionTicks") or 0) // TICKS
        duration = int(row.get("RunTimeTicks") or 0) // TICKS
        played = bool(user_data.get("Played"))
        ratio = position / duration if duration > 0 else 0.0
        watched = played or ratio >= WATCHED_RATIO
        progress = None
        if watched:
            progress = 1.0
        elif duration > 0 and position > 0:
            progress = round(min(1.0, ratio), 4)
        premiere = str(row.get("PremiereDate") or "")
        return {
            "in_library": bool(row.get("MediaSources")),
            # дата выхода нужна, когда нумерация сезонов у Sonarr и TMDb разная
            "air_date": premiere[:10] or None,
            "watched": watched,
            "progress": progress,
            "position_seconds": position,
            "duration_seconds": duration,
            "item_id": row.get("Id"),
            "last_played": user_data.get("LastPlayedDate"),
        }

    def users(self) -> list[dict[str, Any]]:
        """Пользователи Jellyfin: id, имя и признак администратора."""
        if self.mock or not self.enabled:
            return []
        try:
            data = get_http().get_json(
                "jellyfin", self._url("/Users"), headers=self._headers
            )
        except Exception:
            return []
        rows = data if isinstance(data, list) else data.get("Items", [])
        result: list[dict[str, Any]] = []
        for row in rows or []:
            if not isinstance(row, dict) or not row.get("Id"):
                continue
            result.append(
                {
                    "id": str(row["Id"]),
                    "name": str(row.get("Name") or ""),
                    "is_admin": bool((row.get("Policy") or {}).get("IsAdministrator")),
                }
            )
        return result

    def series_episodes(
        self, tmdb_id: int, *, fresh: bool = False
    ) -> dict[str, dict[str, Any]]:
        """Статусы серий сериала: файл, просмотр, позиция.

        Ключ — ``"<сезон>:<серия>"``. Кэш короткий: после просмотра статус
        должен обновиться без ожидания фоновой синхронизации.
        `fresh=True` — перечитать Jellyfin прямо сейчас (возврат из плеера).
        """
        if self.mock or not self.enabled:
            return {}
        item = library_item(self.library(), tmdb_id, "tv")
        if not item or item.get("media_type") != "tv" or not item.get("item_id"):
            return {}
        series_id = str(item["item_id"])
        user = self._resolve_user()

        def load() -> dict[str, Any]:
            path = (
                f"/Users/{user}/Items"
                if user
                else f"/Shows/{series_id}/Episodes"
            )
            params: dict[str, Any] = {
                "Fields": "MediaSources,UserData,PremiereDate",
                "EnableImages": "false",
            }
            if user:
                params.update(
                    {
                        "ParentId": series_id,
                        "IncludeItemTypes": "Episode",
                        "Recursive": "true",
                        "Limit": 2000,
                    }
                )
            data = get_http().get_json(
                "jellyfin", self._url(path), params=params, headers=self._headers
            )
            rows = data.get("Items") or [] if isinstance(data, dict) else []
            result: dict[str, Any] = {}
            for row in rows:
                season = season_number(row.get("ParentIndexNumber"))
                number = int(row.get("IndexNumber") or 0)
                if number <= 0:
                    continue
                result[f"{season}:{number}"] = self.episode_state(row)
            return result

        key = make_key("jellyfin", "series-episodes", tmdb_id)
        if fresh:
            try:
                result = load()
                cache.set("jellyfin", key, result, 30)
                return result
            except Exception:
                pass
        try:
            return cached_call("jellyfin", key, 30, load)
        except Exception:
            return {}

    def history(self) -> set[int]:
        if self.mock:
            return fixtures.watched_tmdb_ids()

        if not self.enabled:
            return set()

        def load() -> list[int]:
            watched = set()
            for raw in self._all_items({"Filters": "IsPlayed"}):
                normalized = self._normalize(raw)
                if normalized:
                    watched.add(normalized["tmdb_id"])
            return sorted(watched)

        return set(
            cached_call(
                "jellyfin",
                make_key("jellyfin", "history"),
                self.settings.jellyfin_history_ttl,
                load,
            )
        )

    def refresh_library(self) -> None:
        """Ask Jellyfin to rescan libraries after an import (best effort)."""
        if self.mock or not self.enabled:
            return
        try:
            get_http().request(
                "jellyfin",
                "POST",
                self._url("/Library/Refresh"),
                headers=self._headers,
                retry=True,
            )
        except Exception:
            return

    def search(self, query: str, limit: int = 20) -> list[dict[str, Any]]:
        if self.mock:
            normalized = []
            for item in fixtures.library_items():
                name = (item.get("Name") or "").lower()
                original = (item.get("OriginalTitle") or "").lower()
                if query.lower() in name or query.lower() in original:
                    result = self._normalize(item)
                    if result:
                        normalized.append(result)
            return normalized[:limit]

        if not self.enabled:
            return []

        def load() -> list[dict[str, Any]]:
            results = []
            for raw in self._items({"searchTerm": query, "Limit": limit}):
                normalized = self._normalize(raw)
                if normalized:
                    results.append(normalized)
            return results

        return cached_call(
            "jellyfin",
            make_key("jellyfin", "search", query.lower(), limit),
            self.settings.jellyfin_search_ttl,
            load,
        )

    def deep_link(self, item_id: str) -> str | None:
        if not item_id:
            return None
        base = self.settings.jellyfin_external_url or self.settings.jellyfin_url
        if not base:
            if self.mock:
                base = "http://jellyfin.local"
            else:
                return None
        # В новых версиях Jellyfin маршрут /video не работает (уводит на главную),
        # поэтому открываем карточку: плеер запускается кнопкой Play.
        return f"{base.rstrip('/')}/web/index.html#/details?id={item_id}"

    def item(self, item_id: str) -> dict[str, Any] | None:
        """Свежие данные элемента: позиция, длительность, контейнер."""
        if self.mock:
            for row in fixtures.library_items():
                if str(row.get("Id")) == item_id:
                    return row
            return None
        user = self._resolve_user()
        path = f"/Users/{user}/Items/{item_id}" if user else f"/Items/{item_id}"
        try:
            data = get_http().get_json(
                "jellyfin",
                self._url(path),
                headers=self._headers,
                params={"Fields": "UserData,MediaSources,RunTimeTicks"},
            )
        except Exception:
            return None
        return data if isinstance(data, dict) else None

    def series_episodes_sorted(self, series_id: str) -> list[dict[str, Any]]:
        """Все серии сериала по порядку сезон/эпизод (для соседних серий)."""
        if self.mock or not self.enabled:
            return []
        user = self._resolve_user()
        path = f"/Users/{user}/Items" if user else f"/Shows/{series_id}/Episodes"
        params: dict[str, Any] = {
            "Fields": "MediaSources,UserData,RunTimeTicks",
            "EnableImages": "false",
            "SortBy": "ParentIndexNumber,IndexNumber",
            "SortOrder": "Ascending",
            "Limit": 500,
        }
        if user:
            params.update(
                {
                    "ParentId": series_id,
                    "IncludeItemTypes": "Episode",
                    "Recursive": "true",
                }
            )
        try:
            data = get_http().get_json(
                "jellyfin", self._url(path), params=params, headers=self._headers
            )
        except Exception:  # noqa: BLE001 — без списка кнопки просто не появятся
            return []
        rows = data.get("Items") if isinstance(data, dict) else None
        return rows or []

    def episode_neighbors(
        self, item_id: str
    ) -> tuple[dict[str, Any] | None, dict[str, Any] | None] | None:
        """(предыдущая, следующая) серия. None — если это не эпизод сериала."""
        if self.mock or not self.enabled:
            return None
        item = self.item(item_id)
        if item is None or str(item.get("Type") or "") != "Episode":
            return None
        series_id = str(item.get("SeriesId") or "")
        if not series_id:
            return None
        rows = [
            row
            for row in self.series_episodes_sorted(series_id)
            if row.get("MediaSources")
        ]
        ids = [str(row.get("Id") or "") for row in rows]
        if item_id not in ids:
            return None
        index = ids.index(item_id)
        prev_row = rows[index - 1] if index > 0 else None
        next_row = rows[index + 1] if index + 1 < len(rows) else None
        return prev_row, next_row

    def series_episode(self, series_id: str) -> dict[str, Any] | None:
        """Серия для запуска сериала: недосмотренная, первая непросмотренная,
        иначе первая. У Series нет MediaSources, играть нужно эпизод."""
        if self.mock or not self.enabled:
            return None
        user = self._resolve_user()
        path = (
            f"/Users/{user}/Items"
            if user
            else f"/Shows/{series_id}/Episodes"
        )
        params: dict[str, Any] = {
            "Fields": "MediaSources,UserData,RunTimeTicks",
            "EnableImages": "false",
            "SortBy": "ParentIndexNumber,IndexNumber",
            "SortOrder": "Ascending",
            "Limit": 500,
        }
        if user:
            params.update(
                {
                    "ParentId": series_id,
                    "IncludeItemTypes": "Episode",
                    "Recursive": "true",
                }
            )
        try:
            data = get_http().get_json(
                "jellyfin", self._url(path), params=params, headers=self._headers
            )
        except Exception:  # noqa: BLE001 — без серий остаётся фолбэк
            return None
        rows = data.get("Items") or [] if isinstance(data, dict) else []
        if not rows:
            return None

        def state(row: dict[str, Any]) -> tuple[bool, int]:
            user_data = row.get("UserData") or {}
            played = bool(user_data.get("Played"))
            position = int(user_data.get("PlaybackPositionTicks") or 0)
            duration = int(row.get("RunTimeTicks") or 0)
            ratio = position / duration if duration > 0 else 0.0
            return played or ratio >= WATCHED_RATIO, position

        for row in rows:
            played, position = state(row)
            if not played and position > 0:
                return row
        for row in rows:
            if not state(row)[0]:
                return row
        return rows[0]

    def media_segments(self, item_id: str) -> list[dict[str, Any]]:
        """MediaSegments (Intro/Outro/...) для исключения титров из превью.

        Эндпоинт есть не во всех версиях Jellyfin, поэтому ошибка — это
        пустой список: нарезка всё равно отсечёт начало эвристикой.
        """
        if self.mock or not self.enabled or not item_id:
            return []
        try:
            data = get_http().get_json(
                "jellyfin",
                self._url(f"/MediaSegments/{item_id}"),
                headers=self._headers,
            )
        except Exception:
            return []
        rows = data.get("Items") if isinstance(data, dict) else None
        result: list[dict[str, Any]] = []
        for row in rows or []:
            try:
                kind = str(row.get("Type") or "")
                start = float(row.get("StartTicks") or 0) / TICKS
                end = float(row.get("EndTicks") or 0) / TICKS
            except (TypeError, ValueError):
                continue
            if kind and end > start:
                result.append({"type": kind, "start": start, "end": end})
        return result

    def _preview_source(self, row: dict[str, Any]) -> dict[str, Any] | None:
        sources = row.get("MediaSources") or []
        path = str(row.get("Path") or "")
        if not path:
            for source in sources:
                if source.get("Path"):
                    path = str(source["Path"])
                    break
        if not path:
            return None
        ticks = row.get("RunTimeTicks")
        if not ticks and sources:
            ticks = sources[0].get("RunTimeTicks")
        duration = None
        if ticks:
            try:
                duration = float(ticks) / TICKS
            except (TypeError, ValueError):
                duration = None
        chapters: list[dict[str, Any]] = []
        for chapter in row.get("Chapters") or []:
            try:
                start = float(chapter.get("StartPositionTicks") or 0) / TICKS
            except (TypeError, ValueError):
                continue
            chapters.append(
                {
                    "name": str(chapter.get("Name") or ""),
                    "start": start,
                    "end": None,
                }
            )
        chapters.sort(key=lambda item: item["start"])
        for index, chapter in enumerate(chapters):
            nxt = chapters[index + 1]["start"] if index + 1 < len(chapters) else duration
            chapter["end"] = nxt
        item_id = str(row.get("Id") or "")
        return {
            "item_id": item_id,
            "path": path,
            "duration": duration,
            "chapters": chapters,
            "segments": self.media_segments(item_id) if item_id else [],
        }

    def preview_movie_source(self, item_id: str) -> dict[str, Any] | None:
        """Путь и метаданные фильма для превью-клипа."""
        if self.mock or not self.enabled or not item_id:
            return None
        user = self._resolve_user()
        path = f"/Users/{user}/Items/{item_id}" if user else f"/Items/{item_id}"
        try:
            data = get_http().get_json(
                "jellyfin",
                self._url(path),
                headers=self._headers,
                params={
                    "Fields": "Path,MediaSources,RunTimeTicks,Chapters",
                },
            )
        except Exception:
            return None
        if not isinstance(data, dict):
            return None
        return self._preview_source(data)

    def preview_series_sources(self, series_id: str, limit: int = 3) -> list[dict[str, Any]]:
        """Первые скачанные серии по порядку сезонов/эпизодов (без спецвыпусков)."""
        if self.mock or not self.enabled or not series_id:
            return []
        user = self._resolve_user()
        path = f"/Users/{user}/Items" if user else f"/Shows/{series_id}/Episodes"
        params: dict[str, Any] = {
            "Fields": "Path,MediaSources,RunTimeTicks,Chapters",
            "EnableImages": "false",
            "SortBy": "ParentIndexNumber,IndexNumber",
            "SortOrder": "Ascending",
            "Limit": 500,
        }
        if user:
            params.update(
                {
                    "ParentId": series_id,
                    "IncludeItemTypes": "Episode",
                    "Recursive": "true",
                }
            )
        try:
            data = get_http().get_json(
                "jellyfin", self._url(path), params=params, headers=self._headers
            )
        except Exception:
            return []
        rows = data.get("Items") if isinstance(data, dict) else None
        if not rows:
            return []
        ordered = sorted(
            rows,
            key=lambda row: (
                int(row.get("ParentIndexNumber") or 0),
                int(row.get("IndexNumber") or 0),
            ),
        )
        result: list[dict[str, Any]] = []
        for row in ordered:
            season = int(row.get("ParentIndexNumber") or 0)
            # спецвыпуски (сезон 0) в превью не берём
            if season <= 0:
                continue
            source = self._preview_source(row)
            if source is None:
                continue
            source["season"] = season
            source["episode"] = int(row.get("IndexNumber") or 0)
            result.append(source)
            if len(result) >= limit:
                break
        return result

    def stream_target(self, item_id: str) -> tuple[str, dict[str, str]]:
        """Прямой поток Jellyfin и заголовки авторизации для прокси."""
        return self._url(f"/Videos/{item_id}/stream?static=true"), dict(self._headers)

    def hls_target(self, item_id: str, rest: str) -> tuple[str, dict[str, str]]:
        """HLS-транскод Jellyfin (плейлисты и сегменты) и заголовки для прокси."""
        return self._url(f"/Videos/{item_id}/{rest}"), dict(self._headers)

    def stop_encoding(self, play_session_id: str) -> bool:
        """Остановить HLS-транскод Jellyfin и удалить его временные файлы.

        Jellyfin 12.x принимает DELETE /Videos/ActiveEncodings с
        playSessionId, deviceId и sessionId. Сессия принадлежит нашему
        API-ключу (Client=CinePick), поэтому её id и deviceId берём из
        /Sessions. Без этого старый ffmpeg после смены качества или выхода
        из плеера продолжает писать сегменты, пока не сработает таймаут.
        """
        if self.mock:
            return False
        data = get_http().get_json(
            "jellyfin", self._url("/Sessions"), headers=self._headers
        )
        sessions = data if isinstance(data, list) else data.get("Items", [])
        session = next(
            (
                row
                for row in sessions
                if str(row.get("Client") or "") == "CinePick"
                and row.get("Id")
                and row.get("DeviceId")
            ),
            None,
        )
        if session is None:
            first = next(
                (
                    row
                    for row in sessions
                    if str(row.get("Client") or "").startswith("CinePick")
                    and row.get("Id")
                    and row.get("DeviceId")
                ),
                None,
            )
            session = first
        if session is None:
            return False
        get_http().request(
            "jellyfin",
            "DELETE",
            self._url("/Videos/ActiveEncodings"),
            params={
                "playSessionId": play_session_id,
                "deviceId": str(session["DeviceId"]),
                "sessionId": str(session["Id"]),
            },
            headers=self._headers,
        )
        return True

    def mark_played(self, item_id: str) -> None:
        """Отметить элемент просмотренным штатным эндпоинтом Jellyfin.

        В отличие от POST .../UserData, PlayedItems сам проставляет
        LastPlayedDate и PlayCount, поэтому история не теряет дату.
        """
        if self.mock:
            return
        user = self._resolve_user()
        if not user:
            raise RuntimeError("не удалось определить пользователя Jellyfin")
        get_http().request(
            "jellyfin",
            "POST",
            self._url(f"/Users/{user}/Items/{item_id}/PlayedItems"),
            headers=self._headers,
        )

    def update_user_data(
        self,
        item_id: str,
        *,
        position_ticks: int | None = None,
        played: bool | None = None,
    ) -> None:
        """Позиция и отметка о просмотре — выбранному пользователю (D-035).

        Проверено на Jellyfin 12.4: эндпоинт пишет PlaybackPositionTicks,
        и элемент появляется в «Продолжить просмотр».
        """
        if self.mock:
            return
        user = self._resolve_user()
        if not user:
            raise RuntimeError("не удалось определить пользователя Jellyfin")
        payload: dict[str, Any] = {}
        if position_ticks is not None:
            payload["PlaybackPositionTicks"] = max(0, int(position_ticks))
        if played is not None:
            payload["Played"] = bool(played)
        if not payload:
            return
        get_http().request(
            "jellyfin",
            "POST",
            self._url(f"/Users/{user}/Items/{item_id}/UserData"),
            headers=self._headers,
            json=payload,
        )


def library_item(
    library: dict[Any, dict[str, Any]], tmdb_id: int, media_type: str
) -> dict[str, Any] | None:
    """Элемент медиатеки с проверкой типа: у фильма и сериала id могут совпасть."""
    if not isinstance(library, dict):
        return None
    try:
        key_id = int(tmdb_id)
    except (TypeError, ValueError):
        return None
    media = str(media_type or "").strip().lower()
    if not key_id or not media:
        return None
    info = library.get((key_id, media))
    if info is None:
        # Старый формат: ключ — только tmdb_id. Держим для тестов и
        # снимков, собранных до перехода на (tmdb_id, media_type).
        legacy = library.get(key_id)
        if isinstance(legacy, dict) and (
            not str(legacy.get("media_type") or "").strip() or _media_type_of_info(legacy) == media
        ):
            info = legacy
    if not isinstance(info, dict):
        return None
    stored = str(info.get("media_type") or "").strip().lower()
    if stored and stored != media:
        return None
    return info


def jellyfin() -> JellyfinClient:
    return JellyfinClient()
