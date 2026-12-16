from __future__ import annotations

from types import SimpleNamespace

from app.db import SessionLocal
from app.models import Rating, User
from app.services import taste


class FakeTmdb:
    def genres(self):
        return [{"id": 1, "name": "Драма"}]

    def title_bundle(self, tmdb_id, media_type="movie"):
        if tmdb_id == 990001:
            return {
                "crew": [{"id": 10, "job": "Director"}],
                "cast": [{"id": 20}, {"id": 21}],
                "keywords": [{"id": 30, "name": "heist"}],
                "recommendations": [
                    {
                        "tmdb_id": 990002,
                        "media_type": "movie",
                        "title": "Похожий",
                        "release_date": "2020-01-01",
                        "poster_path": "/p.jpg",
                        "genre_ids": [1],
                        "vote_average": 7.5,
                        "similarity": 0.9,
                    }
                ],
            }
        if tmdb_id == 990002:
            return {
                "crew": [{"id": 10, "job": "Director"}],
                "cast": [{"id": 20}],
                "keywords": [{"id": 30}],
            }
        raise ValueError("unknown")


class FakeJellyfin:
    mock = False

    def library(self):
        return {}


def test_for_you_builds_feed_without_rated_or_library(monkeypatch):
    with SessionLocal() as db:
        user = User(name="taste-user")
        db.add(user)
        db.commit()
        watch_history_user = db.get(User, "local")
        if watch_history_user is None:
            db.add(User(id="local", name="local", role="admin"))
            db.commit()
        db.add(
            Rating(
                user_id="local",
                tmdb_id=990001,
                media_type="movie",
                season=0,
                value=10,
            )
        )
        db.commit()

        monkeypatch.setattr(taste, "tmdb", lambda: FakeTmdb())
        monkeypatch.setattr(taste, "jellyfin", lambda: FakeJellyfin())

        cards = taste.for_you(db)

    assert [card["tmdb_id"] for card in cards] == [990002]
    assert cards[0]["reason"]
