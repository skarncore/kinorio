from __future__ import annotations

from datetime import timedelta

from app.services import library
from app.utils import utcnow


def _movie(**overrides) -> dict:
    movie = {
        "tmdb_id": 777,
        "media_type": "movie",
        "title": "Старое название",
        "original_title": "Old title",
        "year": 2001,
        "overview": "Описание",
        "poster_path": "/old.jpg",
        "genre_ids": [18],
        "vote_average": 7.0,
        "popularity": 1.0,
    }
    movie.update(overrides)
    return movie


def test_fresh_title_is_not_rewritten(db):
    title = library.sync_title(db, _movie())
    db.commit()
    stamp = title.updated_at

    again = library.sync_title(db, _movie(title="Новое название", poster_path="/new.jpg"))

    assert again.id == title.id
    assert again.title == "Старое название"
    assert again.poster_path == "/old.jpg"
    assert again.updated_at == stamp


def test_stale_title_is_updated(db):
    title = library.sync_title(db, _movie())
    title.updated_at = utcnow() - timedelta(days=2)
    db.commit()

    again = library.sync_title(db, _movie(title="Новое название"))

    assert again.title == "Новое название"


def test_incomplete_title_is_refreshed(db):
    title = library.sync_title(db, _movie(poster_path=None))
    db.commit()

    again = library.sync_title(db, _movie(poster_path="/new.jpg"))

    assert again.poster_path == "/new.jpg"


def test_force_updates_fresh_title(db):
    title = library.sync_title(db, _movie())
    db.commit()

    again = library.sync_title(db, _movie(title="Новое название"), force=True)

    assert again.id == title.id
    assert again.title == "Новое название"
