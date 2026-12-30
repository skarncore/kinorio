from __future__ import annotations

import os
from datetime import datetime, timezone

from app.cache import make_key
from app.config import Settings
from app.services.jellyfin import JellyfinClient


def _raw(tmdb_id: str = "603", height: int = 1080, hdr: bool = False, played: bool = False) -> dict:
    return {
        "Id": f"jf-{tmdb_id}",
        "Name": "Матрица",
        "OriginalTitle": "The Matrix",
        "ProductionYear": 1999,
        "Type": "Movie",
        "ProviderIds": {"Tmdb": tmdb_id},
        "MediaSources": [{"Height": height, "VideoRange": "HDR" if hdr else "SDR"}],
        "UserData": {"Played": played},
    }


def test_auth_header_uses_mediabrowser_scheme():
    client = JellyfinClient.__new__(JellyfinClient)
    client.settings = Settings(_env_file=None, jellyfin_api_key="test-key")
    assert client._headers == {"Authorization": 'MediaBrowser Token="test-key"'}


def test_normalize_real_jellyfin_item():
    client = JellyfinClient.__new__(JellyfinClient)
    normalized = client._normalize(_raw(height=2160, hdr=True, played=True))
    assert normalized is not None
    assert normalized["tmdb_id"] == 603
    assert normalized["height"] == 2160
    assert normalized["hdr"] is True
    assert normalized["quality"] == "4K HDR"
    assert normalized["played"] is True


def test_series_episodes_treats_missing_season_as_first():
    from app.services.jellyfin import season_number

    assert season_number(None) == 1
    assert season_number(0) == 0
    assert season_number(2) == 2


def test_episode_state_treats_near_finished_as_watched():
    from app.services.jellyfin import TICKS, JellyfinClient

    def row(position_seconds: int) -> dict:
        return {
            "Id": "ep-1",
            "MediaSources": [{"Container": "mkv"}],
            "RunTimeTicks": 1000 * TICKS,
            "UserData": {
                "Played": False,
                "PlaybackPositionTicks": position_seconds * TICKS,
            },
        }

    near_end = JellyfinClient.episode_state(row(985))
    assert near_end["watched"] is True
    assert near_end["progress"] == 1.0

    partial = JellyfinClient.episode_state(row(500))
    assert partial["watched"] is False
    assert partial["progress"] == 0.5


def _mtime_iso(timestamp: int) -> str:
    return datetime.fromtimestamp(timestamp, tz=timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%S.%fZ"
    )


def test_media_added_at_uses_file_mtime_and_earliest_episode(tmp_path):
    from app.services.jellyfin import media_added_at

    movie = tmp_path / "film.mkv"
    movie.write_bytes(b"")
    os.utime(movie, (1000, 1000))
    assert media_added_at(movie) == _mtime_iso(1000)

    show = tmp_path / "Show"
    season = show / "Season 1"
    season.mkdir(parents=True)
    nfo = show / "tvshow.nfo"
    nfo.write_text("", encoding="utf-8")
    os.utime(nfo, (500, 500))
    first = season / "S01E01.mkv"
    second = season / "S01E02.MP4"
    first.write_bytes(b"")
    second.write_bytes(b"")
    os.utime(first, (2000, 2000))
    os.utime(second, (3000, 3000))

    assert media_added_at(show) == _mtime_iso(2000)
    assert media_added_at(tmp_path / "missing") is None


def test_normalize_prefers_file_mtime_and_falls_back_to_date_created(tmp_path):
    client = JellyfinClient.__new__(JellyfinClient)
    movie = tmp_path / "film.mkv"
    movie.write_bytes(b"")
    os.utime(movie, (1700000000, 1700000000))

    raw = _raw()
    raw["Path"] = str(movie)
    raw["DateCreated"] = "2026-12-18T14:47:21Z"
    assert client._normalize(raw)["added_at"] == _mtime_iso(1700000000)

    raw_missing = _raw()
    raw_missing["Path"] = str(tmp_path / "missing.mkv")
    raw_missing["DateCreated"] = "2026-12-18T14:47:21Z"
    assert client._normalize(raw_missing)["added_at"] == "2026-12-18T14:47:21Z"


def test_normalize_skips_items_without_tmdb_id():
    client = JellyfinClient.__new__(JellyfinClient)
    raw = _raw()
    raw["ProviderIds"] = {}
    assert client._normalize(raw) is None


def test_title_tmdb_fallback_matches_name_year_and_series(db):
    from app.models import Title

    db.add(Title(tmdb_id=808, media_type="movie", title="Шрек", original_title="Shrek", year=2001))
    db.add(Title(tmdb_id=1399, media_type="tv", title="Игра Престолов", original_title="Game of Thrones", year=2011))
    db.add(Title(tmdb_id=900, media_type="movie", title="Дюна", original_title="Dune", year=2021))
    db.add(Title(tmdb_id=901, media_type="movie", title="Дюна", original_title="Dune", year=2021))
    db.commit()

    by_year, by_name = JellyfinClient._title_tmdb_index()

    assert JellyfinClient._title_tmdb_lookup({"Name": "Shrek (2001)", "Type": "Movie"}, by_year, by_name) == 808
    assert JellyfinClient._title_tmdb_lookup({"Name": "Game of Thrones", "Type": "Series"}, by_year, by_name) == 1399
    # неоднозначное имя+год не угадываем
    assert JellyfinClient._title_tmdb_lookup({"Name": "Dune (2021)", "Type": "Movie"}, by_year, by_name) is None
    assert JellyfinClient._title_tmdb_lookup({"Name": "Unknown Movie (2020)", "Type": "Movie"}, by_year, by_name) is None


def test_build_library_uses_local_tmdb_fallback(db, monkeypatch):
    from app.models import Title

    db.add(Title(tmdb_id=808, media_type="movie", title="Шрек", original_title="Shrek", year=2001))
    db.commit()

    client = JellyfinClient.__new__(JellyfinClient)
    raw = _raw()
    raw["ProviderIds"] = {}
    raw["Name"] = "Shrek (2001)"
    monkeypatch.setattr(client, "_all_items", lambda _params: [raw])
    monkeypatch.setattr(client, "_sonarr_tmdb_by_path", lambda: {})

    built = client._build_library()

    assert list(built) == [(808, "movie")]
    assert built[(808, "movie")]["title"] == "Shrek (2001)"
    assert built[(808, "movie")]["media_type"] == "movie"


def test_build_library_keeps_movie_and_series_with_same_tmdb_id(monkeypatch):
    """TMDb id 676 бывает и у фильма, и у сериала — оба должны остаться."""
    client = JellyfinClient.__new__(JellyfinClient)
    movie = _raw(tmdb_id="676", height=1080)
    movie["Name"] = "Перл Харбор"
    movie["Type"] = "Movie"
    series = _raw(tmdb_id="676", height=0)
    series["Name"] = "Том и Джерри: Сказки"
    series["Type"] = "Series"
    series["MediaSources"] = []
    monkeypatch.setattr(client, "_all_items", lambda _params: [movie, series])
    monkeypatch.setattr(client, "_sonarr_tmdb_by_path", lambda: {})
    monkeypatch.setattr(
        client, "_series_quality", lambda _id: {"height": None, "hdr": False}
    )

    built = client._build_library()

    assert set(built) == {(676, "movie"), (676, "tv")}
    assert built[(676, "movie")]["title"] == "Перл Харбор"
    assert built[(676, "tv")]["title"] == "Том и Джерри: Сказки"
    from app.services.jellyfin import library_item

    assert library_item(built, 676, "movie")["title"] == "Перл Харбор"
    assert library_item(built, 676, "tv")["title"] == "Том и Джерри: Сказки"


def test_library_cache_roundtrip_keeps_media_type_keys():
    from app.services.jellyfin import decode_library, encode_library

    data = {
        (676, "movie"): {"tmdb_id": 676, "media_type": "movie", "title": "Перл Харбор"},
        (676, "tv"): {"tmdb_id": 676, "media_type": "tv", "title": "Том и Джерри"},
    }

    assert decode_library(encode_library(data)) == data


def test_hdr_detection_ignores_sdr():
    from app.services.jellyfin import _is_hdr

    assert _is_hdr("SDR") is False
    assert _is_hdr("HDR10") is True
    assert _is_hdr("DOVI") is True


def test_resume_point_prefers_latest_partial(monkeypatch):
    from app.services import series

    class FakeJellyfin:
        def series_episodes(self, _tmdb_id: int) -> dict:
            return {
                "2:1": {"progress": 0.5, "last_played": "2026-01-01T00:00:00Z"},
                "2:2": {"progress": 0.2, "last_played": "2026-02-01T00:00:00Z"},
                "3:1": {"watched": True, "last_played": "2026-03-01T00:00:00Z"},
            }

    monkeypatch.setattr(series, "jellyfin", lambda: FakeJellyfin())
    assert series.resume_point(1) == {"season": 2, "episode": 2, "progress": 0.2}


def test_resume_point_falls_back_to_last_watched(monkeypatch):
    from app.services import series

    class FakeJellyfin:
        def series_episodes(self, _tmdb_id: int) -> dict:
            return {
                "1:1": {"watched": True, "last_played": "2026-01-01T00:00:00Z"},
                "1:2": {"watched": True, "last_played": "2026-02-01T00:00:00Z"},
            }

    monkeypatch.setattr(series, "jellyfin", lambda: FakeJellyfin())
    assert series.resume_point(1) == {"season": 1, "episode": 2, "progress": 1.0}


def test_resume_point_skips_finished_episodes_without_timestamps(monkeypatch):
    """Серии 1-6 досмотрены (≥90%), 7-я начата — продолжаем с 7-й."""
    from app.services import series

    states = {
        f"1:{n}": {"watched": True, "progress": 1.0, "last_played": None}
        for n in range(1, 7)
    }
    states["1:7"] = {"watched": False, "progress": 0.0095, "last_played": None}
    states["1:8"] = {"watched": False, "progress": None, "last_played": None}

    class FakeJellyfin:
        def series_episodes(self, _tmdb_id: int) -> dict:
            return states

    monkeypatch.setattr(series, "jellyfin", lambda: FakeJellyfin())
    assert series.resume_point(1) == {"season": 1, "episode": 7, "progress": 0.0095}


def test_resume_point_picks_last_watched_without_timestamps(monkeypatch):
    from app.services import series

    class FakeJellyfin:
        def series_episodes(self, _tmdb_id: int) -> dict:
            return {
                f"1:{n}": {"watched": True, "progress": 1.0, "last_played": None}
                for n in range(1, 9)
            }

    monkeypatch.setattr(series, "jellyfin", lambda: FakeJellyfin())
    assert series.resume_point(1) == {"season": 1, "episode": 8, "progress": 1.0}


def _library_client():
    from app.cache import cache

    client = JellyfinClient.__new__(JellyfinClient)
    client.settings = Settings(
        _env_file=None,
        jellyfin_url="http://jellyfin.local:8096",
        jellyfin_api_key="key",
        jellyfin_library_ttl=300,
    )
    client.mock = False
    client.enabled = True
    cache.invalidate_service("jellyfin")
    return client, cache


def test_library_serves_stale_snapshot_while_rebuilding(monkeypatch):
    from app.services.jellyfin import (
        LIBRARY_STALE_CACHE_KIND,
        LIBRARY_STALE_TTL,
        encode_library,
    )

    client, cache = _library_client()
    stale = encode_library(
        {(603, "movie"): {"tmdb_id": 603, "media_type": "movie", "title": "Матрица"}}
    )
    cache.set(
        "jellyfin",
        make_key("jellyfin", LIBRARY_STALE_CACHE_KIND),
        stale,
        LIBRARY_STALE_TTL,
    )

    rebuilt = {"called": False}

    def refresh_async():
        rebuilt["called"] = True

    monkeypatch.setattr(client, "_build_library", lambda: (_ for _ in ()).throw(AssertionError))
    monkeypatch.setattr(client, "_refresh_library_async", refresh_async)

    result = client.library()

    assert result[(603, "movie")]["title"] == "Матрица"
    assert rebuilt["called"] is True  # пересборка запущена в фоне


def test_library_uses_fresh_snapshot_without_rebuild(monkeypatch):
    from app.services.jellyfin import LIBRARY_CACHE_KIND, encode_library

    client, cache = _library_client()
    fresh = encode_library(
        {(603, "movie"): {"tmdb_id": 603, "media_type": "movie", "title": "Матрица"}}
    )
    cache.set("jellyfin", make_key("jellyfin", LIBRARY_CACHE_KIND), fresh, 300)

    monkeypatch.setattr(client, "_refresh_library_async", lambda: (_ for _ in ()).throw(AssertionError))

    result = client.library()

    assert result[(603, "movie")]["title"] == "Матрица"


def test_stop_encoding_calls_active_encodings_with_session_ids(monkeypatch):
    from app.services import jellyfin as jellyfin_module

    calls: list[dict] = []

    class FakeHttp:
        def get_json(self, service, url, **kwargs):
            return [
                {"Id": "web-session", "DeviceId": "web-dev", "Client": "Jellyfin Web"},
                {"Id": "api-session", "DeviceId": "api-dev", "Client": "CinePick"},
            ]

        def request(self, service, method, url, **kwargs):
            calls.append(
                {
                    "service": service,
                    "method": method,
                    "url": url,
                    "params": kwargs.get("params"),
                }
            )

    client = JellyfinClient.__new__(JellyfinClient)
    client.settings = Settings(
        _env_file=None,
        jellyfin_url="http://jellyfin.local:8096",
        jellyfin_api_key="test-key",
    )
    client.mock = False
    monkeypatch.setattr(jellyfin_module, "get_http", lambda: FakeHttp())

    assert client.stop_encoding("a" * 32) is True
    assert calls == [
        {
            "service": "jellyfin",
            "method": "DELETE",
            "url": "http://jellyfin.local:8096/Videos/ActiveEncodings",
            "params": {
                "playSessionId": "a" * 32,
                "deviceId": "api-dev",
                "sessionId": "api-session",
            },
        }
    ]
