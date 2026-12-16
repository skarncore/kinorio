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
