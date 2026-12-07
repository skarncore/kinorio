from __future__ import annotations

from typing import Any

from app.config import Settings
from app.services import radarr as radarr_module
from app.services import sonarr as sonarr_module
from app.services.radarr import RadarrClient
from app.services.sonarr import SonarrClient


class FakeHttp:
    def __init__(self, payloads: list[Any]) -> None:
        self.payloads = list(payloads)
        self.calls: list[str] = []

    def get_json(self, _service: str, url: str, **_kwargs) -> Any:
        self.calls.append(url)
        return self.payloads.pop(0) if self.payloads else {}


def test_radarr_statuses_in_one_pass(monkeypatch):
    settings = Settings(
        mock_mode="false", radarr_url="http://radarr:7878", radarr_api_key="k"
    )
    fake = FakeHttp(
        [
            [
                {"tmdbId": 1, "hasFile": True},
                {"tmdbId": 2, "hasFile": False},
                {"tmdbId": 3, "hasFile": False},
            ],
            {"records": [{"movie": {"tmdbId": 3}}]},
        ]
    )
    monkeypatch.setattr(radarr_module, "get_settings", lambda: settings)
    monkeypatch.setattr(radarr_module, "get_http", lambda: fake)

    statuses = RadarrClient().statuses()

    assert statuses == {1: "available", 2: "searching", 3: "downloading"}
    assert len(fake.calls) == 2  # /movie и /queue, а не по запросу на заявку


def test_sonarr_statuses_in_one_pass(monkeypatch):
    settings = Settings(
        mock_mode="false", sonarr_url="http://sonarr:8989", sonarr_api_key="k"
    )
    fake = FakeHttp(
        [
            [
                {"id": 10, "statistics": {"percentOfEpisodes": 100}},
                {"id": 11, "statistics": {"percentOfEpisodes": 50}},
                {"id": 12, "statistics": {"percentOfEpisodes": 0}},
            ],
            {"records": [{"seriesId": 12}]},
        ]
    )
    monkeypatch.setattr(sonarr_module, "get_settings", lambda: settings)
    monkeypatch.setattr(sonarr_module, "get_http", lambda: fake)

    statuses = SonarrClient().statuses()

    assert statuses == {10: "available", 11: "searching", 12: "downloading"}
