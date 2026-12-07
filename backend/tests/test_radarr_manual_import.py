from __future__ import annotations

from typing import Any

import pytest

from app.config import Settings
from app.services import radarr as radarr_module
from app.services.radarr import RadarrClient


class FakeResponse:
    def __init__(self, payload: Any) -> None:
        self._payload = payload

    def json(self) -> Any:
        return self._payload


class FakeHttp:
    def __init__(self, payload: Any = None) -> None:
        self.payload = payload if payload is not None else []
        self.calls: list[dict[str, Any]] = []

    def request(self, service: str, method: str, url: str, **kwargs: Any) -> FakeResponse:
        self.calls.append({"service": service, "method": method, "url": url, **kwargs})
        return FakeResponse(self.payload)

    def get_json(self, service: str, url: str, **kwargs: Any) -> Any:
        self.calls.append({"service": service, "method": "GET", "url": url, **kwargs})
        return self.payload


def make_client(monkeypatch: pytest.MonkeyPatch, fake: FakeHttp) -> RadarrClient:
    settings = Settings(
        mock_mode="false",
        radarr_url="http://radarr.local:7878",
        radarr_api_key="secret",
    )
    monkeypatch.setattr(radarr_module, "get_settings", lambda: settings)
    monkeypatch.setattr(radarr_module, "get_http", lambda: fake)
    return RadarrClient()


def test_manual_import_candidates_does_not_send_movie_id(monkeypatch):
    """movieId в GET переключает Radarr на папку фильма и теряет folder.

    Radarr: `if (movieId.HasValue && downloadId.IsNullOrWhiteSpace()) return
    GetMediaFiles(movieId)` — folder игнорируется, а папки фильма до импорта
    ещё нет (DirectoryNotFoundException → 500).
    """
    fake = FakeHttp(payload=[{"path": "/media/.downloads/Film.mkv"}])
    client = make_client(monkeypatch, fake)

    items = client.manual_import_candidates("/media/.downloads", 142)

    assert items == [{"path": "/media/.downloads/Film.mkv"}]
    params = fake.calls[0]["params"]
    assert params == {"folder": "/media/.downloads", "filterExistingFiles": "true"}
    assert "movieId" not in params


def test_manual_import_pins_movie_id_in_post(monkeypatch):
    """Фильм задаётся при импорте, а не при сканировании папки."""
    fake = FakeHttp(payload={"id": 1})
    client = make_client(monkeypatch, fake)

    client.manual_import([{"path": "/media/.downloads/Film.mkv", "movieId": 142}])

    call = fake.calls[0]
    assert call["method"] == "POST"
    assert call["url"] == "http://radarr.local:7878/api/v3/command"
    assert call["json"]["files"][0]["movieId"] == 142
