from __future__ import annotations

from typing import Any

import pytest

from app.config import Settings
from app.services import prowlarr as prowlarr_module
from app.services.prowlarr import ProwlarrClient


class FakeHttp:
    def __init__(self, response: Any = None) -> None:
        self.response = response if response is not None else []
        self.calls: list[dict[str, Any]] = []

    def get_json(self, service: str, url: str, **kwargs: Any) -> Any:
        self.calls.append({"service": service, "url": url, **kwargs})
        return self.response


def make_client(monkeypatch: pytest.MonkeyPatch, fake: FakeHttp) -> ProwlarrClient:
    settings = Settings(
        mock_mode="false",
        prowlarr_url="http://prowlarr.local:9696",
        prowlarr_api_key="secret-key",
    )
    monkeypatch.setattr(prowlarr_module, "get_settings", lambda: settings)
    monkeypatch.setattr(prowlarr_module, "get_http", lambda: fake)
    return ProwlarrClient()


def test_fix_encoding_handles_undefined_cp1251_byte():
    """«И» в UTF-8 — D0 98, а 0x98 в cp1251 не определён: .NET отдаёт U+0098."""
    fixed = "Игра"
    mojibake = "".join(
        bytes([byte]).decode("cp1251") if byte != 0x98 else "\u0098"
        for byte in fixed.encode("utf-8")
    )
    assert prowlarr_module._fix_encoding(mojibake) == fixed


def test_fix_encoding_keeps_normal_text():
    assert prowlarr_module._fix_encoding("Игра престолов") == "Игра престолов"


def test_movie_search_uses_prowlarr_api_with_categories_and_key(monkeypatch):
    fake = FakeHttp(
        [
            {
                "title": "Movie.2024.1080p.WEB-DL.DUB.Rus.mkv",
                "size": 123,
                "seeders": 7,
                "indexer": "Tracker",
                "downloadUrl": "http://tracker/download/1",
                "extra": "ignored",
            }
        ]
    )
    client = make_client(monkeypatch, fake)

    releases = client.releases("Movie", 2024, "movie")

    assert len(fake.calls) == 1
    call = fake.calls[0]
    assert call["service"] == "prowlarr"
    assert call["url"] == "http://prowlarr.local:9696/api/v1/search"
    assert call["headers"] == {"X-Api-Key": "secret-key"}
    assert call["params"]["query"] == "Movie 2024"
    assert call["params"]["type"] == "search"
    assert call["params"]["categories"] == [2000, 2010, 2020, 2030, 2040, 2045, 2050, 2060]
    assert releases == [
        {
            "title": "Movie.2024.1080p.WEB-DL.DUB.Rus.mkv",
            "size": 123,
            "seeders": 7,
            "indexer": "Tracker",
            "downloadUrl": "http://tracker/download/1",
        }
    ]


def test_tv_search_uses_tv_categories(monkeypatch):
    fake = FakeHttp([])
    client = make_client(monkeypatch, fake)

    client.releases("Show", 2023, "tv")

    assert fake.calls[0]["params"]["categories"] == [
        5000,
        5010,
        5020,
        5030,
        5040,
        5045,
        5050,
        5060,
        5070,
        5080,
    ]


def test_results_are_cached_per_title_and_year(monkeypatch):
    fake = FakeHttp([{"title": "Movie.2024.1080p.WEB-DL.DUB.Rus.mkv", "seeders": 1}])
    client = make_client(monkeypatch, fake)

    first = client.releases("Movie", 2024, "movie")
    second = client.releases("Movie", 2024, "movie")

    assert len(fake.calls) == 1
    assert first == second
    assert client.is_cached("Movie", 2024, "movie") is True
    assert client.is_cached("Movie", 2025, "movie") is False


def test_missing_configuration_raises(monkeypatch):
    settings = Settings(mock_mode="false", prowlarr_url="", prowlarr_api_key="")
    monkeypatch.setattr(prowlarr_module, "get_settings", lambda: settings)
    client = ProwlarrClient()

    with pytest.raises(RuntimeError, match="not configured"):
        client.releases("Movie", 2024, "movie")
