from __future__ import annotations

from typing import Any

import pytest

from app.config import Settings
from app.http import UpstreamError
from app.services import sonarr as sonarr_module
from app.services.sonarr import SonarrClient


class FakeResponse:
    def __init__(self, payload: Any) -> None:
        self._payload = payload

    def json(self) -> Any:
        return self._payload


class FakeHttp:
    def __init__(self, payload: Any = None) -> None:
        self.payload = payload if payload is not None else {"id": 7}
        self.calls: list[dict[str, Any]] = []

    def request(self, service: str, method: str, url: str, **kwargs: Any) -> FakeResponse:
        self.calls.append({"service": service, "method": method, "url": url, **kwargs})
        return FakeResponse(self.payload)

    def get_json(self, service: str, url: str, **kwargs: Any) -> Any:
        self.calls.append({"service": service, "method": "GET", "url": url, **kwargs})
        return self.payload


def make_client(monkeypatch: pytest.MonkeyPatch, fake: FakeHttp) -> SonarrClient:
    settings = Settings(
        mock_mode="false",
        sonarr_url="http://sonarr.local:8989",
        sonarr_api_key="secret",
    )
    monkeypatch.setattr(sonarr_module, "get_settings", lambda: settings)
    monkeypatch.setattr(sonarr_module, "get_http", lambda: fake)
    return SonarrClient()


def test_add_series_requires_tvdb_id(monkeypatch):
    fake = FakeHttp()
    client = make_client(monkeypatch, fake)

    with pytest.raises(UpstreamError, match="TVDB"):
        client.add_series({"tmdb_id": 1399, "title": "Show"})
    assert fake.calls == []


def test_add_series_sends_tvdb_id_not_tmdb(monkeypatch):
    fake = FakeHttp()
    client = make_client(monkeypatch, fake)

    client.add_series(
        {"tmdb_id": 1399, "tvdb_id": 81189, "title": "Show", "year": 2011}
    )

    payload = fake.calls[0]["json"]
    assert payload["tvdbId"] == 81189
    assert payload["title"] == "Show"
    assert fake.calls[0]["url"] == "http://sonarr.local:8989/api/v3/series"


def test_status_uses_series_id(monkeypatch):
    settings = Settings(
        mock_mode="false",
        sonarr_url="http://sonarr.local:8989",
        sonarr_api_key="secret",
    )
    monkeypatch.setattr(sonarr_module, "get_settings", lambda: settings)
    client = SonarrClient()


    class Http:
        def __init__(self) -> None:
            self.url = ""

        def get_json(self, service: str, url: str, **kwargs: Any) -> Any:
            self.url = url
            return {"statistics": {"percentOfEpisodes": 100}}

    http = Http()
    monkeypatch.setattr(sonarr_module, "get_http", lambda: http)

    assert client.status(42) == "available"
    assert http.url.endswith("/api/v3/series/42")


def test_external_ids_for_tv_uses_tmdb_endpoint():
    from app.services.tmdb import TMDbClient

    client = TMDbClient.__new__(TMDbClient)
    client.settings = Settings(mock_mode="false")
    client.mock = False
    calls: list[tuple[str, dict]] = []

    def fake_get(path: str, params: dict | None = None) -> dict:
        calls.append((path, params or {}))
        return {"tvdb_id": 81189, "imdb_id": "tt0903747"}

    client._get = fake_get  # type: ignore[method-assign]

    ids = client.external_ids(1396, "tv")

    assert ids["tvdb_id"] == 81189
    assert calls[0][0] == "/tv/1396/external_ids"


class FakeJsonHttp:
    def __init__(self, payloads: dict[str, Any]) -> None:
        self.payloads = payloads
        self.calls: list[str] = []

    def get_json(self, service: str, url: str, params: Any = None, headers: Any = None) -> Any:
        self.calls.append(url)
        for suffix, payload in self.payloads.items():
            if url.endswith(suffix):
                return payload
        raise UpstreamError("sonarr", "not found", status=404)


def test_status_is_requested_without_queue_items(monkeypatch):
    fake = FakeJsonHttp(
        {
            "/api/v3/series/1": {"statistics": {"percentOfEpisodes": 0}},
            "/api/v3/queue": {"records": []},
        }
    )
    settings = Settings(
        mock_mode="false",
        sonarr_url="http://sonarr.local:8989",
        sonarr_api_key="secret",
    )
    monkeypatch.setattr(sonarr_module, "get_settings", lambda: settings)
    monkeypatch.setattr(sonarr_module, "get_http", lambda: fake)

    assert SonarrClient().status(1) == "requested"


def test_status_is_downloading_when_series_in_queue(monkeypatch):
    fake = FakeJsonHttp(
        {
            "/api/v3/series/1": {"statistics": {"percentOfEpisodes": 0}},
            "/api/v3/queue": {"records": [{"seriesId": 1, "title": "The.Body.S01.1080p"}]},
        }
    )
    settings = Settings(
        mock_mode="false",
        sonarr_url="http://sonarr.local:8989",
        sonarr_api_key="secret",
    )
    monkeypatch.setattr(sonarr_module, "get_settings", lambda: settings)
    monkeypatch.setattr(sonarr_module, "get_http", lambda: fake)

    assert SonarrClient().status(1) == "downloading"


def test_manual_import_candidates_does_not_send_series_id(monkeypatch):
    """seriesId в GET переключает Sonarr на папку сериала, игнорируя folder
    и filterExistingFiles — в ManualImport могли уйти файлы из медиатеки."""
    fake = FakeHttp(payload=[{"path": "/downloads/Show/S01E01.mkv"}])
    client = make_client(monkeypatch, fake)

    items = client.manual_import_candidates("/downloads/Show", 11)

    assert items == [{"path": "/downloads/Show/S01E01.mkv"}]
    params = fake.calls[0]["params"]
    assert params == {"folder": "/downloads/Show", "filterExistingFiles": "true"}
    assert "seriesId" not in params
