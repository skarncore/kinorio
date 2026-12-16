from __future__ import annotations


def _episode(item_id: str, number: int, position_ms: int = 0) -> dict:
    return {
        "Id": item_id,
        "SeriesName": "Шоу",
        "ParentIndexNumber": 1,
        "IndexNumber": number,
        "RunTimeTicks": 10_000_000,
        "UserData": {"PlaybackPositionTicks": position_ms * 10_000},
    }


def test_adjacent_returns_neighbours(client, monkeypatch):
    from app.routers import playback

    class Fake:
        def episode_neighbors(self, item_id: str):
            assert item_id == "cur-1"
            return _episode("prev-1", 2), _episode("next-1", 4, position_ms=500)

    monkeypatch.setattr(playback, "jellyfin", lambda: Fake())
    data = client.get("/api/play/cur-1/adjacent").json()

    assert data["prev"]["item_id"] == "prev-1"
    assert data["prev"]["title"].startswith("Шоу · S01E02")
    assert data["next"]["item_id"] == "next-1"
    assert data["next"]["position_ms"] == 500


def test_adjacent_for_movie_is_empty(client, monkeypatch):
    from app.routers import playback

    class Fake:
        def episode_neighbors(self, item_id: str):
            return None

    monkeypatch.setattr(playback, "jellyfin", lambda: Fake())
    assert client.get("/api/play/movie-1/adjacent").json() == {
        "prev": None,
        "next": None,
    }
