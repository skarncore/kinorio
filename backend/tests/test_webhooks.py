from __future__ import annotations

from app.db import SessionLocal
from app.models import MediaRequest, Title


def _title(tmdb_id: int, media_type: str) -> Title:
    with SessionLocal() as db:
        row = Title(tmdb_id=tmdb_id, media_type=media_type, title=f"{media_type} {tmdb_id}")
        db.add(row)
        db.commit()
        db.refresh(row)
        return row


def _request(title: Title) -> str:
    with SessionLocal() as db:
        row = MediaRequest(title_id=title.id, target="radarr", status="requested")
        db.add(row)
        db.commit()
        db.refresh(row)
        return row.id


def _status(request_id: str) -> str:
    with SessionLocal() as db:
        return db.get(MediaRequest, request_id).status


def test_webhook_requires_token(client):
    assert client.post("/api/webhooks/arr", json={}).status_code == 401
    assert (
        client.post("/api/webhooks/arr?token=wrong", json={}).status_code == 401
    )


def test_webhook_with_token_works(client):
    response = client.post(
        "/api/webhooks/jellyfin?token=test-token", json={"NotificationType": "Test"}
    )
    assert response.status_code == 200


def test_series_event_does_not_touch_movie_request(client):
    movie = _title(424242, "movie")
    _title(424242, "tv")
    request_id = _request(movie)

    response = client.post(
        "/api/webhooks/arr?token=test-token",
        json={"eventType": "MovieFileImported", "series": {"tmdbId": 424242}},
    )

    assert response.status_code == 200
    assert _status(request_id) == "requested"  # заявка фильма не тронута


def test_download_complete_is_not_available(client):
    movie = _title(515151, "movie")
    request_id = _request(movie)

    response = client.post(
        "/api/webhooks/arr?token=test-token",
        json={"eventType": "DownloadComplete", "movie": {"tmdbId": 515151}},
    )

    assert response.status_code == 200
    assert _status(request_id) == "downloading"


def test_failed_download_marks_request_failed(client):
    movie = _title(616161, "movie")
    request_id = _request(movie)

    response = client.post(
        "/api/webhooks/arr?token=test-token",
        json={"eventType": "DownloadFailed", "movie": {"tmdbId": 616161}},
    )

    assert response.status_code == 200
    assert _status(request_id) == "failed"


def test_import_event_triggers_jellyfin_scan(client, monkeypatch):
    """Импорт в Radarr просит Jellyfin пересканировать библиотеку."""
    from app.services import jellyfin as jellyfin_service

    calls: list[str] = []

    class FakeJellyfin:
        def refresh_library(self):
            calls.append("scan")

    monkeypatch.setattr(jellyfin_service, "jellyfin", lambda: FakeJellyfin())

    movie = _title(616161, "movie")
    _request(movie)

    response = client.post(
        "/api/webhooks/arr?token=test-token",
        json={"eventType": "MovieFileImported", "movie": {"tmdbId": 616161}},
    )

    assert response.status_code == 200
    assert calls == ["scan"]
