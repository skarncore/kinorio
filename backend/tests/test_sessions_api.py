from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select

from app.db import SessionLocal
from app.models import MediaRequest, SessionCandidate, Title
from app.utils import utcnow


def create_session(client, **overrides) -> str:
    payload = {
        "mode": "genre",
        "genres": [878],
        "quality_profile": "1080p_ru",
        "filters": {
            "released_only": True,
            "include_watched": False,
            "only_in_library": False,
        },
    }
    payload.update(overrides)
    response = client.post("/api/sessions", json=payload)
    assert response.status_code == 201, response.text
    return response.json()["id"]


def generate(client, session_id: str) -> dict:
    response = client.post(f"/api/sessions/{session_id}/generate")
    assert response.status_code == 200, response.text
    return response.json()


def test_genre_mode_returns_three_cards(client):
    session_id = create_session(client)
    payload = generate(client, session_id)
    cards = payload["cards"]
    assert len(cards) == 3
    assert all(card["reason"] for card in cards)
    assert all(card["rating"] is not None and card["rating"] > 0 for card in cards)
    assert all(card["action"] in ("play", "request", "request_upgrade", "remind") for card in cards)
    collections = [card["title"] for card in cards]
    assert len(collections) == len(set(collections))
    assert any(card["trailer_candidates"] for card in cards)
    assert payload["status"] == "ready"


def test_watched_and_upcoming_are_excluded(client):
    session_id = create_session(client)
    generate(client, session_id)
    with SessionLocal() as db:
        tmdb_ids = {
            row[0]
            for row in db.execute(
                select(Title.tmdb_id)
                .join(SessionCandidate, SessionCandidate.title_id == Title.id)
                .where(SessionCandidate.session_id == session_id)
            ).all()
        }
    assert 329865 not in tmdb_ids  # Прибытие — просмотрено
    assert 49047 not in tmdb_ids  # Гравитация — просмотрено
    assert 131631 not in tmdb_ids  # Дюна: Мессия — не вышла


def test_only_in_library_filter(client):
    session_id = create_session(
        client,
        filters={"released_only": True, "include_watched": False, "only_in_library": True},
    )
    cards = generate(client, session_id)["cards"]
    assert cards
    assert all(card["in_library"] for card in cards)


def test_similar_mode(client):
    session_id = create_session(client, mode="similar", genres=[], seed_tmdb_id=545611)
    cards = generate(client, session_id)["cards"]
    assert len(cards) == 3
    assert all(card["tmdb_id"] != 545611 for card in cards)


def test_select_and_invalid_select(client):
    session_id = create_session(client)
    cards = generate(client, session_id)["cards"]

    response = client.post(f"/api/sessions/{session_id}/select", json={"title_id": cards[0]["title_id"]})
    assert response.status_code == 200
    assert response.json()["selected_title_id"] == cards[0]["title_id"]
    assert response.json()["status"] == "selected"

    invalid = client.post(f"/api/sessions/{session_id}/select", json={"title_id": "nope"})
    assert invalid.status_code == 400


def test_more_three_behind_flag(client):
    from app.feature_flags import flags

    session_id = create_session(client)
    first = generate(client, session_id)["cards"]

    assert client.post(f"/api/sessions/{session_id}/more").status_code == 404

    flags.overrides["more_three"] = True
    try:
        response = client.post(f"/api/sessions/{session_id}/more")
        assert response.status_code == 200, response.text
        second = response.json()["cards"]
        assert second
        assert {card["tmdb_id"] for card in first}.isdisjoint(
            {card["tmdb_id"] for card in second}
        )
    finally:
        flags.overrides.pop("more_three", None)


def test_session_content_types_are_stored(client):
    response = client.post(
        "/api/sessions",
        json={
            "mode": "genre",
            "genres": [],
            "content_types": ["series", "cartoons"],
            "quality_profile": "1080p_ru",
        },
    )
    assert response.status_code == 201, response.text
    payload = response.json()
    assert payload["content_types"] == ["series", "cartoons"]

    broken = client.post(
        "/api/sessions",
        json={"mode": "genre", "genres": [], "content_types": []},
    )
    assert broken.status_code == 422


def test_session_defaults_to_movies(client):
    response = client.post(
        "/api/sessions",
        json={"mode": "genre", "genres": [], "quality_profile": "1080p_ru"},
    )
    assert response.status_code == 201
    assert response.json()["content_types"] == ["movies"]


def test_series_and_cartoons_generation(client):
    for content_type, expected_media_type in (("series", "tv"), ("cartoons", "movie")):
        session_id = create_session(
            client, genres=[], content_types=[content_type]
        )
        payload = generate(client, session_id)
        assert payload["cards"], content_type
        assert all(
            card["media_type"] == expected_media_type for card in payload["cards"]
        ), content_type


def test_request_flow_is_idempotent_and_progresses(client):
    results = client.get("/api/search", params={"q": "Оппенгеймер", "scope": "all"}).json()["results"]
    title_id = results[0]["title_id"]

    first = client.post("/api/requests", json={"title_id": title_id})
    assert first.status_code == 201, first.text
    second = client.post("/api/requests", json={"title_id": title_id})
    assert second.status_code == 201
    assert first.json()["id"] == second.json()["id"]
    request_id = first.json()["id"]

    with SessionLocal() as db:
        row = db.get(MediaRequest, request_id)
        row.created_at = utcnow() - timedelta(seconds=200)
        db.commit()

    updated = client.get(f"/api/requests/{request_id}")
    assert updated.status_code == 200
    assert updated.json()["status"] == "available"
    assert updated.json()["progress"] == 1.0

    events = client.get(f"/api/requests/{request_id}/events").json()
    assert events


def test_arr_webhook_updates_status(client):
    results = client.get("/api/search", params={"q": "Начало", "scope": "all"}).json()["results"]
    title_id = results[0]["title_id"]
    created = client.post("/api/requests", json={"title_id": title_id}).json()
    request_id = created["id"]

    with SessionLocal() as db:
        row = db.get(MediaRequest, request_id)
        row.created_at = utcnow() - timedelta(seconds=200)
        db.commit()

    hook = client.post(
        "/api/webhooks/arr?token=test-token",
        json={"eventType": "MovieFileImported", "movie": {"tmdbId": 27205}},
    )
    assert hook.status_code == 200
    assert hook.json()["status"] == "available"

    assert client.get(f"/api/requests/{request_id}").json()["status"] == "available"


def test_unknown_title_request_fails(client):
    response = client.post("/api/requests", json={"title_id": "missing"})
    assert response.status_code == 400


def test_include_watched_flag_brings_watched_back(client):
    session_id = create_session(
        client,
        filters={"released_only": True, "include_watched": True, "only_in_library": False},
    )
    generate(client, session_id)
    with SessionLocal() as db:
        tmdb_ids = {
            row[0]
            for row in db.execute(
                select(Title.tmdb_id)
                .join(SessionCandidate, SessionCandidate.title_id == Title.id)
                .where(SessionCandidate.session_id == session_id)
            ).all()
        }
    assert 329865 in tmdb_ids or 49047 in tmdb_ids


def test_watched_survives_jellyfin_forgetting(client, monkeypatch):
    from app.models import WatchedTitle
    from app.services.jellyfin import JellyfinClient

    first = create_session(client)
    generate(client, first)
    with SessionLocal() as db:
        stored = set(db.scalars(select(WatchedTitle.tmdb_id)).all())
    assert {329865, 49047} <= stored

    # Jellyfin больше не помнит просмотренное — CinePick должен помнить.
    monkeypatch.setattr(JellyfinClient, "history", lambda self: set())
    second = create_session(client)
    generate(client, second)
    with SessionLocal() as db:
        tmdb_ids = {
            row[0]
            for row in db.execute(
                select(Title.tmdb_id)
                .join(SessionCandidate, SessionCandidate.title_id == Title.id)
                .where(SessionCandidate.session_id == second)
            ).all()
        }
    assert 329865 not in tmdb_ids
    assert 49047 not in tmdb_ids


def test_history_keeps_only_sessions_with_selection(client):
    session_id = create_session(client)
    payload = generate(client, session_id)
    assert client.get("/api/history").json() == []

    title_id = payload["cards"][0]["title_id"]
    selected = client.post(f"/api/sessions/{session_id}/select", json={"title_id": title_id})
    assert selected.status_code == 200, selected.text

    history = client.get("/api/history").json()
    assert [item["id"] for item in history] == [session_id]
    assert history[0]["selected"]["title_id"] == title_id
