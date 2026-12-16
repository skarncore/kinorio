from __future__ import annotations


def test_calendar_reads_cache_without_rebuilding(monkeypatch):
    from app.services import calendar_feed

    calls = {"count": 0}

    def fake_calendar(*args, **kwargs):
        calls["count"] += 1
        return [{"tmdb_id": 99}]

    monkeypatch.setattr(calendar_feed.library, "calendar", fake_calendar)
    calendar_feed._store("all", 365, 60, [{"tmdb_id": 1}])

    payload = calendar_feed.calendar_cached("all", 365, 60)

    assert payload == [{"tmdb_id": 1}]
    assert calls["count"] == 0


def test_calendar_cold_build_is_stored(monkeypatch):
    from app.services import calendar_feed

    monkeypatch.setattr(calendar_feed, "_refresh_async", lambda *args: None)
    built: list[tuple] = []

    def fake_calendar(media_type, days, limit):
        built.append((media_type, days, limit))
        return [{"tmdb_id": 7}]

    monkeypatch.setattr(calendar_feed.library, "calendar", fake_calendar)

    first = calendar_feed.calendar_cached("movie", 365, 60)
    second = calendar_feed.calendar_cached("movie", 365, 60)

    assert first == [{"tmdb_id": 7}]
    assert second == first
    assert built == [("movie", 365, 60)]  # собрали один раз


def test_calendar_stale_served_and_refresh_queued(monkeypatch):
    from app.services import calendar_feed

    queued: list[tuple] = []
    monkeypatch.setattr(
        calendar_feed, "_refresh_async", lambda *args: queued.append(args)
    )
    calendar_feed.cache.set(
        calendar_feed.SERVICE,
        calendar_feed._key("calendar-last", "all", 365, 60),
        [{"tmdb_id": 2}],
        60,
    )

    payload = calendar_feed.calendar_cached("all", 365, 60)

    assert payload == [{"tmdb_id": 2}]
    assert queued == [("all", 365, 60)]


def test_calendar_endpoint_serves_data(client):
    response = client.get("/api/calendar?media_type=all&days=365&limit=60")
    assert response.status_code == 200
    assert isinstance(response.json(), list)
