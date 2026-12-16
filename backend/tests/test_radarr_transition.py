from __future__ import annotations

from typing import Any

import pytest

from app.config import Settings
from app.services import radarr as radarr_module
from app.services.radarr import RadarrClient

HASH = "0C914A41CFA6AC6A400E95EB28B802E2CBB7EDF2"


class FakeHttp:
    """Отдаёт ответы по очереди: импорт, затем история фильма."""

    def __init__(self, responses: list[Any]) -> None:
        self.responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    def get_json(self, service: str, url: str, **kwargs: Any) -> Any:
        self.calls.append({"service": service, "url": url, **kwargs})
        if not self.responses:
            return {"records": []}
        return self.responses.pop(0)


def make_client(
    monkeypatch: pytest.MonkeyPatch, responses: list[Any]
) -> tuple[RadarrClient, FakeHttp]:
    settings = Settings(
        mock_mode="false",
        radarr_url="http://radarr.local:7878",
        radarr_api_key="secret",
    )
    fake = FakeHttp(responses)
    monkeypatch.setattr(radarr_module, "get_settings", lambda: settings)
    monkeypatch.setattr(radarr_module, "get_http", lambda: fake)
    return RadarrClient(), fake


def import_record(download_id: str = HASH, quality: str = "Bluray-1080p") -> dict:
    return {
        "eventType": "downloadFolderImported",
        "movieId": 7,
        "date": "2026-12-12T18:49:26Z",
        "downloadId": download_id,
        "quality": {"quality": {"name": quality}},
    }


def test_download_transition_sees_upgrade(monkeypatch):
    """Апгрейд: старый файл удалён с reason=Upgrade, потом импорт."""
    movie_history = {
        "records": [
            import_record(),
            {
                "eventType": "movieFileDeleted",
                "date": "2026-12-12T18:49:25Z",
                "downloadId": None,
                "quality": {"quality": {"name": "WEBDL-1080p"}},
                "data": {"reason": "Upgrade"},
            },
        ]
    }
    client, fake = make_client(
        monkeypatch, [{"records": [import_record()]}, movie_history]
    )

    result = client.download_transition(HASH)

    assert result == {
        "quality": "Bluray-1080p",
        "previous": "WEBDL-1080p",
        "replaced": True,
    }
    assert fake.calls[0]["params"]["downloadId"] == HASH.upper()
    assert fake.calls[1]["params"]["movieId"] == 7


def test_download_transition_ignores_non_upgrade_deletion(monkeypatch):
    """Файл удалили вручную или он пропал — это не апгрейд."""
    movie_history = {
        "records": [
            import_record(quality="WEBDL-1080p"),
            {
                "eventType": "movieFileDeleted",
                "date": "2026-12-12T18:49:25Z",
                "quality": {"quality": {"name": "WEBDL-1080p"}},
                "data": {"reason": "Missing"},
            },
        ]
    }
    client, _ = make_client(
        monkeypatch,
        [{"records": [import_record(quality="WEBDL-1080p")]}, movie_history],
    )

    result = client.download_transition(HASH)

    assert result == {"quality": "WEBDL-1080p", "previous": None, "replaced": False}


def test_download_transition_without_history_records(monkeypatch):
    """Раздачи нет в истории — уведомление остаётся обычным."""
    client, _ = make_client(monkeypatch, [{"records": []}])

    assert client.download_transition(HASH) is None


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
