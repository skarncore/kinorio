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

    calls: list[float] = []

    def slow_build(*_args, **_kwargs):
        calls.append(time.monotonic())
        time.sleep(1.5)
        return {"tmdb_id": tmdb_id, "full": True}

    monkeypatch.setattr(title_feed, "_build", slow_build)

    started = time.monotonic()
    with SessionLocal() as db:
        payload = title_feed.detail_cached(db, tmdb_id, "1080p_ru", "movie")
    elapsed = time.monotonic() - started

    assert payload["tmdb_id"] == tmdb_id
    assert payload["partial"] is True
    # не ждём сборку вообще: ни 2 с, ни 1.5 с
    assert elapsed < 0.5
    assert calls, "фоновая пересборка должна была запуститься"
    # быстрая карточка не подменяет место полной в кэше
    assert cache.contains(title_feed._key("title", tmdb_id, "movie", "1080p_ru")) is False


def test_builds_of_different_titles_do_not_queue(monkeypatch):
    """Сборки разных тайтлов идут параллельно: общего build-лока больше нет."""
    import threading

    gate = threading.Barrier(2, timeout=5)
    seen: list[int] = []

    def build(_db, tmdb_id, _profile, _media_type):
        seen.append(int(tmdb_id))
        # если сборки сериализованы, второй не дойдёт и барьер упадёт
        gate.wait()
        return {"tmdb_id": tmdb_id, "in_library": False}

    monkeypatch.setattr(title_feed, "_build", build)

    threads = [
        threading.Thread(target=title_feed.refresh, args=(tmdb_id, "1080p_ru", "movie"))
        for tmdb_id in (555001, 555002)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(10)

    assert sorted(seen) == [555001, 555002]


def test_live_state_patches_cached_card(db, monkeypatch):
    """Живое состояние считается заново: удалили из медиатеки — карточка знает."""
    tmdb_id = 424244
    _seed_title(tmdb_id)
    snapshot = {
        tmdb_id: {
            "media_type": "movie",
            "type": "Movie",
            "item_id": "jf-item",
            "quality": "Bluray-1080p",
            "resolution": None,
            "height": 1080,
            "audio_tracks": [],
        }
    }
    monkeypatch.setattr(title_feed, "_library_snapshot", lambda: snapshot)
    cached = {
        "tmdb_id": tmdb_id,
        "media_type": "movie",
        "title": "Тестовый фильм",
        "in_library": False,
        "status": "no_release",
        "action": "none",
        "release_status": "released",
        "source": "tmdb",
    }

    patched = title_feed._apply_live(db, cached, "1080p_ru", "movie")

    assert patched["in_library"] is True
    assert patched["action"] == "play"
    assert patched["source"] == "library"
    # сам кэш не переписываем: живое состояние не сохраняется
    assert cached["in_library"] is False


def test_library_card_is_stored_for_long(monkeypatch):
    """Карточка тайтла из медиатеки живёт неделю, а не две минуты."""
    calls: list[tuple[str, int]] = []
    monkeypatch.setattr(
        title_feed.cache,
        "set",
        lambda service, key, value, ttl: calls.append((key, ttl)),
    )

    title_feed._store(424245, "movie", "1080p_ru", {"in_library": True})

    assert calls[0][1] == title_feed.LIBRARY_TTL
    assert title_feed.LIBRARY_TTL >= 7 * 86400


def test_warm_library_builds_only_missing_cards(monkeypatch):
    """Ночной прогрев собирает карточки медиатеки, уже собранные пропускает."""

    class FakeJellyfin:
        def library(self):
            return {
                900001: {"type": "Movie"},
                900002: {"type": "Series"},
            }

    built: list[tuple[int, str]] = []
    monkeypatch.setattr(
        title_feed,
        "refresh",
        lambda tmdb_id, _profile, media_type: built.append((int(tmdb_id), media_type)),
    )
    import app.services.jellyfin as jellyfin_module

    monkeypatch.setattr(jellyfin_module, "jellyfin", lambda: FakeJellyfin())
    cache.set(
        title_feed.SERVICE,
        title_feed._key("title", 900001, "movie", "1080p_ru"),
        {"tmdb_id": 900001},
        title_feed.FRESH_TTL,
    )

    assert title_feed.warm_library(pause=0) == 1
    assert built == [(900002, "tv")]
