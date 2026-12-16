from __future__ import annotations

from app.models import Title
from app.services import library_artwork as artwork


def _seed(db, tmdb_id: int = 777) -> None:
    db.add(
        Title(
            id=f"t-art-{tmdb_id}",
            tmdb_id=tmdb_id,
            media_type="movie",
            title="Обложка",
            poster_path="/poster.jpg",
            genres_json=[],
        )
    )
    db.commit()


def test_sync_saves_poster_and_removes_orphans(db, monkeypatch):
    _seed(db, 777)
    monkeypatch.setattr(artwork, "_poster_bytes", lambda _path: b"jpeg-bytes")

    assert artwork.sync(db, {777: {"type": "Movie"}}, pause=0) == 1
    assert artwork.exists("movie", 777)

    stray = artwork.path_for("movie", 999)
    stray.parent.mkdir(parents=True, exist_ok=True)
    stray.write_bytes(b"old")

    artwork.sync(db, {777: {"type": "Movie"}}, pause=0)

    assert artwork.exists("movie", 777)
    assert not stray.exists()


def test_artwork_endpoint_serves_file(client, db, monkeypatch):
    _seed(db, 778)
    monkeypatch.setattr(artwork, "_poster_bytes", lambda _path: b"image-data")
    artwork.sync(db, {778: {"type": "Movie"}}, pause=0)

    response = client.get("/api/library/artwork/movie/778")

    assert response.status_code == 200
    assert response.content == b"image-data"
    assert "immutable" in response.headers["cache-control"]


def test_library_card_prefers_local_artwork(client, db, monkeypatch):
    from app.routers import library as library_router

    class FakeJellyfin:
        def library(self):
            return {
                778: {
                    "item_id": "jf-778",
                    "type": "Movie",
                    "media_type": "movie",
                    "name": "Обложка",
                    "year": 2024,
                    "genres": [],
                    "added_at": "2026-01-01T00:00:00Z",
                }
            }

        def deep_link(self, item_id):
            return f"http://jellyfin/{item_id}"

    monkeypatch.setattr(library_router, "jellyfin", lambda: FakeJellyfin())
    # не mock-режим: иначе карточка отдаёт сгенерированный постер
    monkeypatch.setattr(
        library_router,
        "get_settings",
        lambda: type("S", (), {"is_mock": False})(),
    )
    monkeypatch.setattr(artwork, "_poster_bytes", lambda _path: b"image-data")
    artwork.sync(db, {778: {"type": "Movie"}}, pause=0)

    payload = client.get("/api/library/items?kind=all").json()

    assert payload["items"][0]["poster_url"] == "/api/library/artwork/movie/778"
