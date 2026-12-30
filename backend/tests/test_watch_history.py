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


def test_progress_uses_explicit_played_at_and_keeps_updated_at():
    with SessionLocal() as db:
        user = User(name="watch-test-explicit")
        db.add(user)
        db.commit()
        item = {
            "Type": "Movie",
            "Name": "Без даты в Jellyfin",
            "RunTimeTicks": 100 * TICKS,
            "ProviderIds": {"Tmdb": "777021"},
            "UserData": {"Played": True, "PlaybackPositionTicks": 0},
        }
        played_at = datetime(2026, 12, 29, 10, 5, 0)
        watch._progress(db, user.id, item, played_at=played_at)
        db.commit()
        row = db.query(WatchProgress).filter_by(tmdb_id=777021).one()
        assert row.last_played_at == played_at
        assert row.watched_at == played_at
        first_updated = row.updated_at

        # повторный синк без изменений не должен сдвигать updated_at
        watch._progress(db, user.id, item)
        db.commit()
        row = db.query(WatchProgress).filter_by(tmdb_id=777021).one()
        assert row.updated_at == first_updated


def test_partially_watched_season_without_dates_is_shown(monkeypatch):
    from app.services import watch_history

    with SessionLocal() as db:
        user = User(name="watch-test-partial")
        db.add(user)
        db.commit()
        rows = []
        for episode in range(1, 7):
            rows.append(
                WatchProgress(
                    user_id=user.id,
                    tmdb_id=777020,
                    media_type="tv",
                    season=1,
                    episode=episode,
                    position_seconds=0 if episode <= 2 else 95,
                    duration_seconds=100,
                    watched=True,
                    play_count=0,
                    title="Гордость",
                    year=2026,
                    poster_path="/pride.jpg",
                    last_played_at=None,
                    watched_at=None,
                )
            )
        db.add_all(rows)
        db.commit()

        monkeypatch.setattr(watch_history, "_season_total", lambda *_: 8)
        page = watch_history.page(db, 0, 30)

        item = next(
            row
            for row in page["items"]
            if row["tmdb_id"] == 777020 and row["media_type"] == "tv"
        )
        assert item["episodes_watched"] == 6
        assert item["episodes_total"] == 8
        assert item["watched"] is False
        assert item["progress"] == 0.75
        assert item["last_activity_at"] is not None


def test_resume_progress_without_dates_is_shown():
    from app.services import watch_history

    with SessionLocal() as db:
        user = User(name="watch-test-resume-no-date")
        db.add(user)
        db.commit()
        db.add(
            WatchProgress(
                user_id=user.id,
                tmdb_id=777022,
                media_type="movie",
                season=0,
                episode=0,
                position_seconds=50,
                duration_seconds=100,
                watched=False,
                play_count=0,
                title="Старый прогресс",
                year=2026,
                poster_path="/old.jpg",
                last_played_at=None,
                watched_at=None,
            )
        )
        db.commit()

        page = watch_history.page(db, 0, 30)
        item = next(
            row
            for row in page["items"]
            if row["tmdb_id"] == 777022 and row["media_type"] == "movie"
        )
        assert item["progress"] == 0.5
        assert item["last_activity_at"] is not None


def test_all_items_paginates_resume_list(monkeypatch):
    calls: list[dict] = []

    def fake_items(_client, _user_id, _path, params):
        calls.append(dict(params))
        if params["StartIndex"] == 0:
            return [{"Id": "1"}, {"Id": "2"}]
        return [{"Id": "3"}]

    monkeypatch.setattr(watch, "_items", fake_items)
    rows = watch._all_items(object(), "u", "/resume", {"Recursive": "true"}, batch=2)

    assert [row["Id"] for row in rows] == ["1", "2", "3"]
    assert [call["StartIndex"] for call in calls] == [0, 2]


def test_record_progress_updates_history_immediately(monkeypatch):
    from app.services.jellyfin import TICKS

    with SessionLocal() as db:
        user = User(name="watch-test-record", jellyfin_user_id="jf-user-record")
        title = Title(
            tmdb_id=777010,
            media_type="movie",
            title="Почти досмотрен",
            year=2023,
            poster_path="/boy.jpg",
        )
        db.add_all([user, title])
        db.commit()

    item = {
        "Id": "item-record",
        "Type": "Movie",
        "Name": "Почти досмотрен",
        "RunTimeTicks": 100 * TICKS,
        "ProviderIds": {"Tmdb": "777010"},
        "UserData": {
            "Played": False,
            "PlaybackPositionTicks": 95 * TICKS,
        },
    }

    class FakeJellyfin:
        mock = False
        enabled = True
        _headers = {"Authorization": 'MediaBrowser Token="test"'}

        def _resolve_user(self):
            return "jf-user-record"

        def _url(self, path):
            return f"http://jellyfin{path}"

    class FakeHttp:
        def get_json(self, _service, _url, **_kwargs):
            return item

    monkeypatch.setattr(watch, "jellyfin", lambda: FakeJellyfin())
    monkeypatch.setattr(watch, "get_http", lambda: FakeHttp())

    assert watch.record_progress("item-record") is True

    with SessionLocal() as db:
        row = db.query(WatchProgress).filter_by(tmdb_id=777010).one()
        assert row.watched is True
        assert row.position_seconds == 95
        assert row.last_played_at is not None
        assert row.watched_at is not None
        from app.services import watch_history

        prompts = watch_history.pending_prompts(db, 777010, "movie")
        assert len(prompts) == 1
        assert prompts[0]["title"] == "Почти досмотрен"


def test_record_progress_invalidates_episode_cache(monkeypatch):
    """После сохранения позиции серии кэш статусов сериала сбрасывается."""
    from app.cache import make_key
    from app.services import watch as watch_module

    item = {
        "Id": "item-episode",
        "Type": "Episode",
        "Name": "Серия 4",
        "SeriesProviderIds": {"Tmdb": "777011"},
        "ParentIndexNumber": 1,
        "IndexNumber": 4,
    }

    class FakeJellyfin:
        mock = False
        enabled = True
        _headers = {"Authorization": 'MediaBrowser Token="test"'}

        def _resolve_user(self):
            return "jf-user-episode"

        def _url(self, path):
            return f"http://jellyfin{path}"

    class FakeHttp:
        def get_json(self, _service, _url, **_kwargs):
            return item

    deleted: list[str] = []
    monkeypatch.setattr(watch_module, "jellyfin", lambda: FakeJellyfin())
    monkeypatch.setattr(watch_module, "get_http", lambda: FakeHttp())
    monkeypatch.setattr(watch_module, "_progress", lambda *a, **k: True)
    monkeypatch.setattr(watch_module.cache, "delete", lambda key: deleted.append(key))

    assert watch_module.record_progress("item-episode") is True
    assert deleted == [make_key("jellyfin", "series-episodes", 777011)]
