from __future__ import annotations

from app.models import Notification
from app.services import notify


def _payload(tmdb_id: int = 291507, season: int = 1, episodes: list[int] | None = None):
    return {
        "tmdb_id": tmdb_id,
        "media_type": "tv",
        "season": season,
        "episodes": episodes or [1, 2, 3],
    }


def test_episode_notification_is_not_duplicated(db):
    notify.send(
        db,
        user_id="u-test",
        kind="download_done",
        text="Добавлено",
        payload=_payload(),
        telegram=False,
    )
    notify.send(
        db,
        user_id="u-test",
        kind="download_done",
        text="Добавлено ещё раз",
        payload=_payload(),
        telegram=False,
    )
    rows = db.query(Notification).all()
    assert len(rows) == 1


def test_notification_for_other_episodes_is_sent(db):
    notify.send(
        db,
        user_id="u-test",
        kind="download_done",
        text="S01E01-E03",
        payload=_payload(episodes=[1, 2, 3]),
        telegram=False,
    )
    notify.send(
        db,
        user_id="u-test",
        kind="download_done",
        text="S01E04",
        payload=_payload(episodes=[4]),
        telegram=False,
    )
    assert db.query(Notification).count() == 2


def test_movie_notification_is_not_blocked_by_tv_dedupe(db):
    notify.send(
        db,
        user_id="u-test",
        kind="download_done",
        text="Фильм",
        payload={"tmdb_id": 291507, "media_type": "movie"},
        telegram=False,
    )
    notify.send(
        db,
        user_id="u-test",
        kind="download_done",
        text="Фильм",
        payload={"tmdb_id": 291507, "media_type": "movie"},
        telegram=False,
    )
    assert db.query(Notification).count() == 2


def test_notification_without_episode_numbers_is_not_deduped(db):
    payload = {"tmdb_id": 111, "media_type": "tv", "season": 0, "episodes": []}
    notify.send(db, user_id="u-test", kind="download_done", text="a", payload=payload, telegram=False)
    notify.send(db, user_id="u-test", kind="download_done", text="b", payload=payload, telegram=False)
    assert db.query(Notification).count() == 2
