from __future__ import annotations

from datetime import datetime

from app.db import SessionLocal
from app.models import Title, User, WatchProgress
from app.services import watch

TICKS = 10_000_000


def test_watched_ratio_boundary():
    assert not watch._is_watched(False, 89, 100)
    assert watch._is_watched(False, 90, 100)
    assert watch._is_watched(True, 10, 100)
    assert not watch._is_watched(False, 0, 0)


def test_progress_saves_play_count_and_snapshot():
    with SessionLocal() as db:
        user = User(name="watch-test-1")
        title = Title(
            tmdb_id=777001,
            media_type="movie",
            title="Демо",
            year=2020,
            poster_path="/demo.jpg",
        )
        db.add_all([user, title])
        db.commit()

        saved = watch._progress(
            db,
            user.id,
            {
                "Type": "Movie",
                "Name": "Демо",
                "RunTimeTicks": 100 * TICKS,
                "ProviderIds": {"Tmdb": "777001"},
                "UserData": {
                    "Played": False,
                    "PlaybackPositionTicks": 90 * TICKS,
                    "PlayCount": 2,
                    "LastPlayedDate": "2026-12-07T21:00:00Z",
                },
            },
        )

        assert saved is True
        db.commit()
        row = db.query(WatchProgress).filter_by(tmdb_id=777001).one()
        assert row.watched is True
        assert row.play_count == 2
        assert row.title == "Демо"
        assert row.year == 2020
        assert row.poster_path == "/demo.jpg"
        assert row.watched_at == datetime(2026, 12, 7, 21, 0, 0)


def test_rewatch_updates_last_date_and_count():
    with SessionLocal() as db:
        user = User(name="watch-test-2")
        db.add(user)
        db.commit()
        db.add(
            WatchProgress(
                user_id=user.id,
                tmdb_id=777002,
                media_type="movie",
                season=0,
                episode=0,
                watched=True,
                play_count=1,
                watched_at=datetime(2026, 1, 1, 12, 0, 0),
            )
        )
        db.commit()

        watch._progress(
            db,
            user.id,
            {
                "Type": "Movie",
                "Name": "Демо 2",
                "RunTimeTicks": 100 * TICKS,
                "ProviderIds": {"Tmdb": "777002"},
                "UserData": {
                    "Played": True,
                    "PlaybackPositionTicks": 0,
                    "PlayCount": 2,
                    "LastPlayedDate": "2026-12-08T10:30:00Z",
                },
            },
        )

        row = db.query(WatchProgress).filter_by(tmdb_id=777002).one()
        assert row.play_count == 2
        assert row.watched_at == datetime(2026, 12, 8, 10, 30, 0)
