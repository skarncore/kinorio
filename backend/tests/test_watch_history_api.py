from __future__ import annotations

from datetime import datetime

from app.db import SessionLocal
from app.models import Rating, User, WatchProgress
from app.services import watch_history


def _user(name: str) -> User:
    with SessionLocal() as db:
        row = User(name=name)
        db.add(row)
        db.commit()
        db.refresh(row)
        return row


def _movie_row(user_id: str, tmdb_id: int, **kwargs) -> None:
    if kwargs.get("watched") and "play_count" not in kwargs:
        kwargs["play_count"] = 1
    if not kwargs.get("watched") and "last_played_at" not in kwargs:
        kwargs["last_played_at"] = datetime(2026, 12, 1, 10, 0, 0)
    with SessionLocal() as db:
        db.add(
            WatchProgress(
                user_id=user_id,
                tmdb_id=tmdb_id,
                media_type="movie",
                season=0,
                episode=0,
                title=kwargs.pop("title", f"Movie {tmdb_id}"),
                year=kwargs.pop("year", 2020),
                **kwargs,
            )
        )
        db.commit()


def test_movie_history_watched_and_in_progress(monkeypatch):
    user = _user("hist-user-1")
    _movie_row(
        user.id,
        880001,
        position_seconds=90,
        duration_seconds=100,
        watched=False,
        play_count=2,
        watched_at=datetime(2026, 12, 1, 10, 0, 0),
    )
    _movie_row(
        user.id,
        880002,
        position_seconds=50,
        duration_seconds=100,
        watched=False,
    )

    with SessionLocal() as db:
        page = watch_history.page(db)

    by_id = {item["tmdb_id"]: item for item in page["items"]}
    watched = by_id[880001]
    assert watched["watched"] is True
    assert watched["progress"] == 1.0
    assert watched["play_count"] == 2
    started = by_id[880002]
    assert started["watched"] is False
    assert started["progress"] == 0.5


def test_season_history_and_play_count(monkeypatch):
    monkeypatch.setattr(watch_history, "_season_total", lambda *args: 2)
    user = _user("hist-user-2")
    with SessionLocal() as db:
        db.add_all(
            [
                WatchProgress(
                    user_id=user.id,
                    tmdb_id=880010,
                    media_type="tv",
                    season=1,
                    episode=1,
                    title="Сериал",
                    watched=True,
                    watched_at=datetime(2026, 12, 2, 10, 0, 0),
                    play_count=2,
                ),
                WatchProgress(
                    user_id=user.id,
                    tmdb_id=880010,
                    media_type="tv",
                    season=1,
                    episode=2,
                    title="Сериал",
                    watched=True,
                    watched_at=datetime(2026, 12, 2, 11, 0, 0),
                    play_count=2,
                ),
            ]
        )
        db.commit()

    with SessionLocal() as db:
        items = watch_history.title_items(db, 880010, "tv")

    assert len(items) == 1
    season = items[0]
    assert season["season"] == 1
    assert season["watched"] is True
    assert season["episodes_total"] == 2
    assert season["episodes_watched"] == 2
    assert season["play_count"] == 2


def test_rating_save_and_delete():
    user = _user("hist-user-3")
    _movie_row(user.id, 880020, watched=True, position_seconds=0, duration_seconds=100)
    with SessionLocal() as db:
        watch_history.save_rating(db, 880020, "movie", 0, 9)
    with SessionLocal() as db:
        assert watch_history._rating(db, 880020, "movie", 0) == 9
        watch_history.save_rating(db, 880020, "movie", 0, None)
    with SessionLocal() as db:
        assert watch_history._rating(db, 880020, "movie", 0) is None
        assert db.query(Rating).filter_by(tmdb_id=880020).count() == 0


def test_prompts_snooze_forever_and_rating(monkeypatch):
    user = _user("hist-user-4")
    _movie_row(user.id, 880030, watched=True, position_seconds=0, duration_seconds=100)

    with SessionLocal() as db:
        assert len(watch_history.pending_prompts(db, 880030, "movie")) == 1
        watch_history.dismiss_prompt(db, 880030, "movie", 0, forever=False)
    with SessionLocal() as db:
        assert watch_history.pending_prompts(db, 880030, "movie") == []
        watch_history.save_rating(db, 880030, "movie", 0, 7)
        assert watch_history.pending_prompts(db, 880030, "movie") == []

    _movie_row(user.id, 880031, watched=True, position_seconds=0, duration_seconds=100)
    with SessionLocal() as db:
        watch_history.dismiss_prompt(db, 880031, "movie", 0, forever=True)
    with SessionLocal() as db:
        assert watch_history.pending_prompts(db, 880031, "movie") == []


def test_history_api(client):
    user = _user("hist-user-5")
    _movie_row(user.id, 880040, watched=True, position_seconds=0, duration_seconds=100)

    response = client.get("/api/history")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] >= 1
    assert any(item["tmdb_id"] == 880040 for item in payload["items"])

    rating = client.put(
        "/api/watch/rating",
        json={"tmdb_id": 880040, "media_type": "movie", "season": 0, "value": 8},
    )
    assert rating.status_code == 200

    prompts = client.get("/api/watch/prompts?tmdb_id=880040&media_type=movie")
    assert prompts.status_code == 200
    assert prompts.json() == []


def test_history_hides_tiny_progress(monkeypatch):
    user = _user("hist-user-tiny")
    _movie_row(
        user.id,
        880050,
        position_seconds=1,
        duration_seconds=100,
        watched=False,
    )
    _movie_row(
        user.id,
        880051,
        position_seconds=4,
        duration_seconds=100,
        watched=False,
    )

    with SessionLocal() as db:
        page = watch_history.page(db)

    ids = {item["tmdb_id"] for item in page["items"]}
    assert 880050 not in ids
    assert 880051 in ids


def test_completed_rewatch_date_uses_last_played():
    user = _user("hist-user-rewatch-date")
    _movie_row(
        user.id,
        880060,
        position_seconds=15,
        duration_seconds=100,
        watched=False,
        play_count=1,
        last_played_at=datetime(2026, 11, 22, 21, 46, 30),
    )

    with SessionLocal() as db:
        page = watch_history.page(db)

    item = next(row for row in page["items"] if row["tmdb_id"] == 880060)
    assert item["watched"] is True
    assert item["progress"] == 0.15
    assert item["watched_at"] == datetime(2026, 11, 22, 21, 46, 30)


def test_rewatch_sorted_by_last_activity():
    user = _user("hist-user-sort")
    _movie_row(
        user.id,
        880070,
        position_seconds=95,
        duration_seconds=100,
        watched=True,
        play_count=1,
        watched_at=datetime(2026, 1, 1, 10, 0, 0),
        last_played_at=datetime(2026, 12, 7, 10, 0, 0),
    )
    _movie_row(
        user.id,
        880071,
        position_seconds=95,
        duration_seconds=100,
        watched=True,
        play_count=1,
        watched_at=datetime(2026, 12, 1, 10, 0, 0),
    )

    with SessionLocal() as db:
        page = watch_history.page(db)

    ids = [item["tmdb_id"] for item in page["items"]]
    assert ids.index(880070) < ids.index(880071)
