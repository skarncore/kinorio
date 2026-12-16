from __future__ import annotations

from types import SimpleNamespace

from app.models import Title
from app.routers.library import _card


class FakeJellyfin:
    enabled = True
    _headers = {"Authorization": "MediaBrowser Token=\"test\""}

    def _url(self, path: str) -> str:
        return f"http://jellyfin.test{path}"

    def deep_link(self, item_id: str) -> str:
        return f"http://jellyfin.test/web/#/details?id={item_id}"


class FakeHttp:
    def __init__(self):
        self.calls = 0

    def request(self, service, method, url, **kwargs):
        self.calls += 1

        class Response:
            status_code = 200
            headers = {"Content-Type": "image/jpeg"}
            content = b"jpeg-bytes"

        return Response()


def test_poster_is_cached_and_supports_etag(client, monkeypatch):
    fake = FakeHttp()
    monkeypatch.setattr("app.routers.library.jellyfin", lambda: FakeJellyfin())
    monkeypatch.setattr("app.routers.library.get_http", lambda: fake)

    first = client.get("/api/library/poster/item-42?w=250")
    assert first.status_code == 200
    assert first.content == b"jpeg-bytes"
    etag = first.headers["etag"]

    # второй запрос отдаётся из файлового кэша, Jellyfin не дёргаем
    second = client.get("/api/library/poster/item-42?w=250")
    assert second.status_code == 200
    assert fake.calls == 1

    third = client.get(
        "/api/library/poster/item-42?w=250", headers={"If-None-Match": etag}
    )
    assert third.status_code == 304
    assert fake.calls == 1


def test_poster_rejects_unknown_width(client):
    response = client.get("/api/library/poster/item-1?w=999")
    assert response.status_code == 400


def test_library_card_prefers_saved_tmdb_poster(db, monkeypatch):
    db.add(
        Title(
            tmdb_id=1813355,
            media_type="movie",
            title="История Дерри",
            original_title="A Story of Derry",
            year=2026,
            overview="Описание",
            poster_path="/tmdb-poster.jpg",
            genres_json=[],
        )
    )
    db.commit()
    monkeypatch.setattr(
        "app.routers.library.get_settings",
        lambda: SimpleNamespace(is_mock=False),
    )
    monkeypatch.setattr("app.routers.library.jellyfin", lambda: FakeJellyfin())
    monkeypatch.setattr(
        "app.routers.library.poster_url",
        lambda tmdb_id, path: f"/api/images/{tmdb_id}{path}?size=w500",
    )
    monkeypatch.setattr(
        "app.routers.library.poster_url_small",
        lambda tmdb_id, path: f"/api/images/{tmdb_id}{path}?size=w342",
    )

    card = _card(
        1813355,
        {"item_id": "jellyfin-item", "name": "История Дерри", "type": "Movie"},
        db,
    )

    assert card.poster_url == "/api/images/1813355/tmdb-poster.jpg?size=w500"
    assert card.poster_url_small == "/api/images/1813355/tmdb-poster.jpg?size=w342"


def test_library_card_falls_back_to_jellyfin_without_tmdb_poster(db, monkeypatch):
    monkeypatch.setattr(
        "app.routers.library.get_settings",
        lambda: SimpleNamespace(is_mock=False),
    )
    monkeypatch.setattr("app.routers.library.jellyfin", lambda: FakeJellyfin())

    card = _card(
        999999,
        {"item_id": "jellyfin-only", "name": "Без TMDb постера", "type": "Movie"},
        db,
    )

    assert card.poster_url == "/api/library/poster/jellyfin-only"
    assert card.poster_url_small == "/api/library/poster/jellyfin-only?w=250"


def test_sonarr_path_recovers_tmdb_for_jellyfin_item(monkeypatch):
    from app.services.jellyfin import JellyfinClient

    monkeypatch.setattr(
        "app.services.sonarr.SonarrClient.all_series",
        lambda self: [
            {"path": "/media/TV/Blade Runner 2099", "tmdbId": 171802},
        ],
    )
    raw = {
        "Name": "Blade Runner 2099",
        "Type": "Series",
        "Id": "jf-blade",
        "Path": "/media/TV/Blade Runner 2099",
        "ProviderIds": {},
        "MediaSources": [],
        "UserData": {},
    }
    client = JellyfinClient.__new__(JellyfinClient)
    by_path = client._sonarr_tmdb_by_path()
    normalized = client._normalize(raw, by_path.get("/media/tv/blade runner 2099"))
    assert normalized is not None
    assert normalized["tmdb_id"] == 171802


def test_jellyfin_item_without_any_tmdb_is_still_skipped():
    from app.services.jellyfin import JellyfinClient

    raw = {
        "Name": "Unknown",
        "Type": "Movie",
        "Id": "jf-unknown",
        "ProviderIds": {},
        "MediaSources": [],
        "UserData": {},
    }
    client = JellyfinClient.__new__(JellyfinClient)
    assert client._normalize(raw) is None
