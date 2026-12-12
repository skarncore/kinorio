from __future__ import annotations

from typing import Any

import pytest

from app.config import Settings
from app.services import radarr as radarr_module
from app.services.radarr import RadarrClient

HASH = "0C914A41CFA6AC6A400E95EB28B802E2CBB7EDF2"


class FakeHttp:
    def __init__(self, payload: Any) -> None:
        self.payload = payload
        self.calls: list[dict[str, Any]] = []

    def get_json(self, service: str, url: str, **kwargs: Any) -> Any:
        self.calls.append({"service": service, "url": url, **kwargs})
        return self.payload


def make_client(
    monkeypatch: pytest.MonkeyPatch, payload: Any
) -> tuple[RadarrClient, FakeHttp]:
    settings = Settings(
        mock_mode="false",
        radarr_url="http://radarr.local:7878",
        radarr_api_key="secret",
    )
    fake = FakeHttp(payload)
    monkeypatch.setattr(radarr_module, "get_settings", lambda: settings)
    monkeypatch.setattr(radarr_module, "get_http", lambda: fake)
    return RadarrClient(), fake


def test_download_transition_sees_upgrade(monkeypatch):
    """Апгрейд в Radarr: старый файл удалён, новый импортирован."""
    fake_payload = {
        "records": [
            {
                "eventType": "downloadFolderImported",
                "quality": {"quality": {"name": "Bluray-1080p"}},
            },
            {
                "eventType": "movieFileDeleted",
                "quality": {"quality": {"name": "WEBDL-1080p"}},
            },
        ]
    }
    client, fake = make_client(monkeypatch, fake_payload)

    result = client.download_transition(HASH)

    assert result == {
        "quality": "Bluray-1080p",
        "previous": "WEBDL-1080p",
        "replaced": True,
    }
    assert fake.calls[0]["params"]["downloadId"] == HASH.upper()


def test_download_transition_without_replacement(monkeypatch):
    """Первый импорт: файла до него не было, предыдущего качества нет."""
    payload = {
        "records": [
            {
                "eventType": "downloadFolderImported",
                "quality": {"quality": {"name": "WEBDL-1080p"}},
            },
            {"eventType": "grabbed", "quality": {"quality": {"name": "WEBDL-1080p"}}},
        ]
    }
    client, _ = make_client(monkeypatch, payload)

    result = client.download_transition(HASH)

    assert result == {"quality": "WEBDL-1080p", "previous": None, "replaced": False}


def test_download_transition_handles_history_failure(monkeypatch):
    class BrokenHttp:
        def get_json(self, service: str, url: str, **kwargs: Any) -> Any:
            raise RuntimeError("radarr down")

    settings = Settings(
        mock_mode="false",
        radarr_url="http://radarr.local:7878",
        radarr_api_key="secret",
    )
    monkeypatch.setattr(radarr_module, "get_settings", lambda: settings)
    monkeypatch.setattr(radarr_module, "get_http", lambda: BrokenHttp())

    assert RadarrClient().download_transition(HASH) is None
