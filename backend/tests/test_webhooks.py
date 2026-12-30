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


def test_import_resolves_search_diagnostics(client, monkeypatch):
    """После импорта прошлые ошибки поиска не висят на странице тайтла."""
    from app.models import IndexerEvent
    from app.services import diagnostics, jellyfin as jellyfin_service

    class FakeJellyfin:
        def refresh_library(self):
            pass

    monkeypatch.setattr(jellyfin_service, "jellyfin", lambda: FakeJellyfin())

    movie = _title(616162, "movie")
    _request(movie)
    with SessionLocal() as db:
        diagnostics.record_event(
            db,
            tmdb_id=616162,
            media_type="movie",
            title_name="Demo",
            stage="search",
            reason_code="no_results",
            message="empty",
        )

    response = client.post(
        "/api/webhooks/arr?token=test-token",
        json={"eventType": "MovieFileImported", "movie": {"tmdbId": 616162}},
    )

    assert response.status_code == 200
    with SessionLocal() as db:
        event = db.query(IndexerEvent).filter_by(tmdb_id=616162).one()
        assert event.resolved_at is not None


def test_import_failure_records_indexer_from_history(client, monkeypatch):
    from app.models import IndexerEvent
    from app.services import radarr as radarr_module

    class FakeRadarr:
        def indexer_for_download(self, download_id: str) -> str:
            assert download_id == "ABC"
            return "Demo Indexer"

    monkeypatch.setattr(radarr_module, "radarr", lambda: FakeRadarr())

    movie = _title(717171, "movie")
    _request(movie)

    response = client.post(
        "/api/webhooks/arr?token=test-token",
        json={
            "eventType": "ManualInteractionRequired",
            "movie": {"tmdbId": 717171},
            "downloadInfo": {"downloadId": "ABC", "message": "Unknown movie"},
        },
    )

    assert response.status_code == 200
    with SessionLocal() as db:
        event = db.query(IndexerEvent).filter_by(tmdb_id=717171).one()
        assert event.stage == "import"
        assert event.reason_code == "import_mismatch"
        assert event.indexer == "Demo Indexer"


def test_arr_download_event_means_import_complete(client, monkeypatch):
    """Radarr/Sonarr присылают Download, когда файл уже импортирован."""
    from app.services import jellyfin as jellyfin_service

    calls: list[str] = []

    class FakeJellyfin:
        def refresh_library(self):
            calls.append("scan")

    monkeypatch.setattr(jellyfin_service, "jellyfin", lambda: FakeJellyfin())

    movie = _title(818181, "movie")
    request_id = _request(movie)

    response = client.post(
        "/api/webhooks/arr?token=test-token",
        json={
            "eventType": "Download",
            "movie": {"tmdbId": 818181},
            "movieFile": {"relativePath": "Ebenezer.mkv"},
        },
    )

    assert response.status_code == 200
    assert _status(request_id) == "available"
    assert calls == ["scan"]


def test_arr_download_failure_is_recorded(client):
    from app.models import IndexerEvent

    movie = _title(919191, "movie")
    _request(movie)

    response = client.post(
        "/api/webhooks/arr?token=test-token",
        json={
            "eventType": "DownloadFailure",
            "movie": {"tmdbId": 919191},
            "downloadInfo": {"downloadId": "ABC", "message": "no seeds"},
        },
    )

    assert response.status_code == 200
    with SessionLocal() as db:
        event = db.query(IndexerEvent).filter_by(tmdb_id=919191).one()
        assert event.stage == "download"
        assert event.reason_code == "download_failed"
