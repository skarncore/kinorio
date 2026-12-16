from __future__ import annotations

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


def test_normalize_skips_items_without_tmdb_id():
    client = JellyfinClient.__new__(JellyfinClient)
    raw = _raw()
    raw["ProviderIds"] = {}
    assert client._normalize(raw) is None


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
    from app.services.jellyfin import LIBRARY_STALE_TTL

    client, cache = _library_client()
    stale = {603: {"tmdb_id": 603, "media_type": "movie", "title": "Матрица"}}
    cache.set(
        "jellyfin", make_key("jellyfin", "library-last"), stale, LIBRARY_STALE_TTL
    )

    rebuilt = {"called": False}

    def refresh_async():
        rebuilt["called"] = True

    monkeypatch.setattr(client, "_build_library", lambda: (_ for _ in ()).throw(AssertionError))
    monkeypatch.setattr(client, "_refresh_library_async", refresh_async)

    result = client.library()

    assert result[603]["title"] == "Матрица"
    assert rebuilt["called"] is True  # пересборка запущена в фоне


def test_library_uses_fresh_snapshot_without_rebuild(monkeypatch):
    client, cache = _library_client()
    fresh = {603: {"tmdb_id": 603, "media_type": "movie", "title": "Матрица"}}
    cache.set("jellyfin", make_key("jellyfin", "library"), fresh, 300)

    monkeypatch.setattr(client, "_refresh_library_async", lambda: (_ for _ in ()).throw(AssertionError))

    result = client.library()

    assert result[603]["title"] == "Матрица"
