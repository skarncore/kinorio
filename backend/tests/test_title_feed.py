from __future__ import annotations

import time

from app.cache import cache
from app.db import SessionLocal
from app.models import Title
from app.services import title_feed
from app.utils import utcnow


def _seed_title(tmdb_id: int = 424242) -> str:
    with SessionLocal() as db:
        title = Title(
            id=f"t-{tmdb_id}",
            tmdb_id=tmdb_id,
            media_type="movie",
            title="Тестовый фильм",
            original_title="Test Movie",
            year=2024,
            poster_path="/test.jpg",
            genres_json=[],
            vote_average=7.0,
            popularity=1.0,
        )
        db.add(title)
        db.commit()
        return title.id


def test_invalidate_is_per_title():
    """Сброс одной карточки не трогает соседнюю: глобальной версии больше нет."""
    first = title_feed._key("title", 111, "movie", "1080p_ru")
    second = title_feed._key("title", 222, "movie", "1080p_ru")
    assert first != second

    title_feed.invalidate(111, "movie")

    assert title_feed._key("title", 111, "movie", "1080p_ru") != first
    assert title_feed._key("title", 222, "movie", "1080p_ru") == second


def test_cold_card_returns_from_db_without_waiting_for_tmdb(monkeypatch):
    """Тайтл сохранён — карточка отдаётся сразу, TMDb догружается в фоне."""
    tmdb_id = 424243
    _seed_title(tmdb_id)
    title_feed.invalidate(tmdb_id, "movie")
    monkeypatch.setattr(title_feed, "COLD_WAIT", 0.2)

    calls: list[float] = []

    def slow_build(*_args, **_kwargs):
        calls.append(time.monotonic())
        time.sleep(3)
        return {"tmdb_id": tmdb_id, "full": True}

    monkeypatch.setattr(title_feed, "_build", slow_build)

    started = time.monotonic()
    with SessionLocal() as db:
        payload = title_feed.detail_cached(db, tmdb_id, "1080p_ru", "movie")
    elapsed = time.monotonic() - started

    assert payload["tmdb_id"] == tmdb_id
    # не ждём трёхсекундную сборку
    assert elapsed < 1.5
    assert calls, "фоновая пересборка должна была запуститься"
    # быстрая карточка не подменяет место полной в кэше
    assert cache.contains(title_feed._key("title", tmdb_id, "movie", "1080p_ru")) is False
