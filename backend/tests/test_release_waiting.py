from __future__ import annotations

from app.services.radarr import RadarrClient

IN_CINEMAS = {
    "hasFile": False,
    "status": "inCinemas",
    "inCinemas": "2026-11-06T00:00:00Z",
    "digitalRelease": None,
}


def test_title_in_cinemas_suggests_remind(client, monkeypatch):
    monkeypatch.setattr(RadarrClient, "movie_info", lambda self, tmdb_id: IN_CINEMAS)

    payload = client.get("/api/titles/872585").json()

    assert payload["availability"] == "in_cinemas"
    assert payload["action"] == "remind"
    assert payload["status"] == "upcoming"
    assert "прокате" in (payload["warning"] or "")


def test_request_waits_for_digital_release(client, monkeypatch):
    monkeypatch.setattr(RadarrClient, "movie_info", lambda self, tmdb_id: IN_CINEMAS)

    results = client.get("/api/search", params={"q": "Оппенгеймер"}).json()["results"]
    title_id = results[0]["title_id"]
    created = client.post(
        "/api/requests", json={"title_id": title_id, "target": "radarr"}
    )
    assert created.status_code == 201, created.text

    items = client.get("/api/requests").json()
    request = next(item for item in items if item["title_id"] == title_id)
    assert request["waiting_release"] is True
    assert request["in_cinemas"] == "2026-11-06T00:00:00Z"
    assert request["digital_release"] is None


def test_pending_prefetches_movie_info_in_parallel(client, monkeypatch):
    """Холодный /api/downloads/pending не должен складывать запросы в очередь."""
    import threading

    from app.db import SessionLocal
    from app.models import MediaRequest, Title
    from app.services import requests as requests_service

    with SessionLocal() as db:
        for index in range(2):
            title = Title(
                tmdb_id=900 + index,
                media_type="movie",
                title=f"Фильм {index}",
            )
            db.add(title)
            db.flush()
            db.add(
                MediaRequest(
                    title_id=title.id,
                    target="radarr",
                    quality="1080p",
                    status="requested",
                )
            )
        db.commit()

    barrier = threading.Barrier(2)
    calls: list[int] = []
    lock = threading.Lock()

    class FakeRadarr:
        enabled = True

        def movie_info(self, tmdb_id: int):
            with lock:
                calls.append(tmdb_id)
            # Если запросы идут последовательно, второй не дойдёт до барьера
            barrier.wait(timeout=2)
            return IN_CINEMAS

    monkeypatch.setattr(requests_service, "radarr", lambda: FakeRadarr())

    items = client.get("/api/downloads/pending").json()
    waiting = {item["tmdb_id"]: item["waiting_release"] for item in items}
    assert waiting[900] is True
    assert waiting[901] is True
    assert sorted(calls) == [900, 901]
