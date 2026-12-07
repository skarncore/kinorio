from __future__ import annotations


class _Card:
    def __init__(self, tmdb_id: int) -> None:
        self.tmdb_id = tmdb_id

    def model_dump(self) -> dict:
        return {"tmdb_id": self.tmdb_id, "title": f"Title {self.tmdb_id}"}


def test_trending_reads_cache_without_rebuilding(monkeypatch):
    from app.services import home_feed

    calls = {"count": 0}

    def fake_trending(*args, **kwargs):
        calls["count"] += 1
        return [_Card(1)]

    monkeypatch.setattr(home_feed.library, "trending", fake_trending)
    home_feed._store("movie", 21, 0, [{"tmdb_id": 1}])

    payload = home_feed.trending_cached(None, 21, 0, "movie")

    assert payload == [{"tmdb_id": 1}]
    assert calls["count"] == 0  # TMDb и сборка карточек не вызывались


def test_stale_feed_is_served_while_refresh_queued(monkeypatch):
    from app.services import home_feed

    queued: list[tuple] = []
    monkeypatch.setattr(
        home_feed, "_refresh_async", lambda *args: queued.append(args)
    )

    home_feed.cache.set(
        home_feed.SERVICE,
        home_feed._key("trending-last", "movie", 21, 0),
        [{"tmdb_id": 2}],
        60,
    )

    payload = home_feed.trending_cached(None, 21, 0, "movie")

    assert payload == [{"tmdb_id": 2}]
    assert queued == [("movie", 21, 0)]


def test_cold_start_builds_and_stores_feed(monkeypatch):
    from app.services import home_feed

    monkeypatch.setattr(home_feed, "_refresh_async", lambda *args: None)
    built: list[int] = []

    def fake_trending(db, limit, offset, media_type):
        built.append(limit)
        return [_Card(5)]

    monkeypatch.setattr(home_feed.library, "trending", fake_trending)

    first = home_feed.trending_cached(None, 21, 0, "movie")
    second = home_feed.trending_cached(None, 21, 0, "movie")

    assert first == [{"tmdb_id": 5, "title": "Title 5"}]
    assert second == first
    assert built == [21]  # собрали один раз, второй раз — из кэша


def test_trending_endpoint_serves_cached_feed(client):
    first = client.get("/api/trending?limit=21&offset=0&media_type=movie")
    assert first.status_code == 200
    second = client.get("/api/trending?limit=21&offset=0&media_type=movie")
    assert second.status_code == 200
    assert second.json() == first.json()
