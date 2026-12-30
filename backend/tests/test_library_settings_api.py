from __future__ import annotations


def test_library_items_lists_jellyfin_films(client):
    payload = client.get("/api/library/items").json()

    assert payload["total"] > 0
    assert payload["items"]
    assert all(item["in_library"] for item in payload["items"])
    # сетки просят уменьшенный постер, страница тайтла — полный
    assert all(item["poster_url_small"] for item in payload["items"])
    assert all(item["action"] == "play" for item in payload["items"])
    assert all(item["source"] == "library" for item in payload["items"])


def test_library_items_pagination_and_search(client):
    first = client.get("/api/library/items?limit=2&page=1").json()
    assert len(first["items"]) <= 2
    assert first["has_more"] is True

    query = first["items"][0]["title"].split()[0]
    found = client.get(f"/api/library/items?q={query}").json()
    assert found["total"] >= 1
    assert all(query.casefold() in item["title"].casefold() or
               query.casefold() in (item["original_title"] or "").casefold()
               for item in found["items"])


def test_library_items_sort_by_year(client):
    payload = client.get("/api/library/items?sort=year&limit=60").json()
    years = [item["year"] or 0 for item in payload["items"]]
    assert years == sorted(years, reverse=True)


def test_settings_masks_keys(client):
    payload = client.get("/api/settings").json()
    services = {item["id"]: item for item in payload["services"]}

    assert {"tmdb", "jellyfin", "prowlarr", "radarr", "sonarr"} <= set(services)
    for service in services.values():
        mask = service["key_masked"]
        assert not mask or mask.startswith("••••")
        assert service["key_set"] is (bool(mask))


def test_settings_patch_updates_runtime_and_persists(client, monkeypatch):
    from app.config import get_settings
    from app.http import UpstreamError

    # адрес заведомо недоступен: пути медиатеки не должны тормозить тест
    class FakeHttp:
        def get_json(self, service, url, **kwargs):
            raise UpstreamError(service, "unreachable", status=502)

    monkeypatch.setattr("app.routers.settings.get_http", lambda: FakeHttp())

    response = client.patch(
        "/api/settings/services/jellyfin",
        json={"url": "http://jellyfin.local:8096", "api_key": "test-key-1234"},
    )
    assert response.status_code == 200
    service = response.json()["service"]
    assert service["url"] == "http://jellyfin.local:8096"
    assert service["key_masked"] == "••••1234"

    assert get_settings().jellyfin_url == "http://jellyfin.local:8096"
    assert get_settings().jellyfin_api_key == "test-key-1234"

    view = client.get("/api/settings").json()
    jellyfin = next(item for item in view["services"] if item["id"] == "jellyfin")
    assert jellyfin["url"] == "http://jellyfin.local:8096"
    assert jellyfin["key_masked"] == "••••1234"


def test_settings_patch_tmdb_detects_v3_key(client):
    from app.config import get_settings

    client.patch(
        "/api/settings/services/tmdb",
        json={"api_key": "0123456789abcdef0123456789abcdef"},
    )
    settings = get_settings()
    assert settings.tmdb_api_key == "0123456789abcdef0123456789abcdef"
    assert settings.tmdb_access_token == ""


def test_settings_unknown_service(client):
    assert client.patch("/api/settings/services/nope", json={}).status_code == 404


def test_library_recent_returns_last_seven_and_caches(client):
    response = client.get("/api/library/recent?limit=7")
    assert response.status_code == 200
    assert len(response.json()) <= 7
    assert response.headers["cache-control"] == "private, max-age=60"


def test_library_items_sets_short_cache(client):
    response = client.get("/api/library/items?limit=2")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "private, max-age=60"


def test_library_refresh_is_accepted(client):
    response = client.post("/api/library/refresh")
    assert response.status_code == 200
    assert response.json()["ok"] is True


def test_library_media_type_filter(client):
    everything = client.get("/api/library/items?limit=60").json()["items"]
    movies = client.get("/api/library/items?limit=60&media_type=movie").json()["items"]
    series = client.get("/api/library/items?limit=60&media_type=tv").json()["items"]

    assert all(item["media_type"] == "movie" for item in movies)
    assert all(item["media_type"] == "tv" for item in series)
    assert len(movies) + len(series) == len(everything)


def _fake_library(monkeypatch):
    from app.routers import library as library_module

    class FakeJellyfin:
        def library(self):
            return {
                1: {
                    "item_id": "a",
                    "type": "Movie",
                    "media_type": "movie",
                    "name": "Фильм",
                    "year": 2020,
                    "genres": ["Драма"],
                    "added_at": "2026-01-01T00:00:00Z",
                },
                2: {
                    "item_id": "b",
                    "type": "Movie",
                    "media_type": "movie",
                    "name": "Мультфильм",
                    "year": 2019,
                    "genres": ["Animation"],
                    "added_at": "2026-02-01T00:00:00Z",
                },
                3: {
                    "item_id": "c",
                    "type": "Series",
                    "media_type": "tv",
                    "name": "Аниме",
                    "year": 2021,
                    "genres": ["Animation", "Anime"],
                    "added_at": "2026-03-01T00:00:00Z",
                },
                4: {
                    "item_id": "d",
                    "type": "Series",
                    "media_type": "tv",
                    "name": "Сериал",
                    "year": 2018,
                    "genres": [],
                    "added_at": "2025-12-01T00:00:00Z",
                },
            }

        def deep_link(self, item_id):
            return f"http://jellyfin/{item_id}"

    monkeypatch.setattr(library_module, "jellyfin", lambda: FakeJellyfin())


def test_library_filters_by_kind(client, monkeypatch):
    _fake_library(monkeypatch)

    def titles(query: str) -> list[str]:
        return [item["title"] for item in client.get(query).json()["items"]]

    assert titles("/api/library/items?kind=all") == [
        "Аниме",
        "Мультфильм",
        "Фильм",
        "Сериал",
    ]
    assert titles("/api/library/items?kind=movie") == ["Фильм"]
    assert titles("/api/library/items?kind=tv") == ["Сериал"]
    assert titles("/api/library/items?kind=cartoon") == ["Мультфильм"]
    assert titles("/api/library/items?kind=anime") == ["Аниме"]


def test_library_filter_by_year_and_years_list(client, monkeypatch):
    _fake_library(monkeypatch)

    payload = client.get("/api/library/items?kind=all").json()
    assert payload["years"] == [2021, 2020, 2019, 2018]

    cartoons = client.get("/api/library/items?kind=cartoon").json()
    assert cartoons["years"] == [2019]

    found = client.get("/api/library/items?year=2019").json()
    assert [item["title"] for item in found["items"]] == ["Мультфильм"]


def test_library_sort_orders(client, monkeypatch):
    _fake_library(monkeypatch)

    def titles(query: str) -> list[str]:
        return [item["title"] for item in client.get(query).json()["items"]]

    # по умолчанию — по дате добавления, свежие сверху
    assert titles("/api/library/items?sort=added") == [
        "Аниме",
        "Мультфильм",
        "Фильм",
        "Сериал",
    ]
    assert titles("/api/library/items?sort=title") == [
        "Аниме",
        "Мультфильм",
        "Сериал",
        "Фильм",
    ]
    assert titles("/api/library/items?sort=year") == [
        "Аниме",
        "Фильм",
        "Мультфильм",
        "Сериал",
    ]


def test_kind_trusts_tmdb_genres_over_jellyfin(monkeypatch):
    from app.models import Title
    from app.routers.library import _kind

    live_movie = Title(
        tmdb_id=910001,
        media_type="movie",
        title="Игровое кино",
        genres_json=[{"id": 28}],
        original_language="en",
        is_anime=False,
    )
    # Jellyfin ошибочно пометил игровой фильм «мультфильмом» — не верим
    assert _kind({"type": "Movie", "genres": ["мультфильм"]}, live_movie) == "movie"

    live_anime_flag = Title(
        tmdb_id=910002,
        media_type="movie",
        title="Не мультфильм",
        genres_json=[{"id": 28}],
        original_language="ja",
        is_anime=True,
    )
    assert _kind({"type": "Movie", "genres": ["Animation"]}, live_anime_flag) == "movie"


def test_library_watched_map_has_no_tmdb_calls(monkeypatch):
    from app.db import SessionLocal
    from app.models import User, WatchProgress
    from app.routers import library as library_module

    def fail_tmdb():
        raise AssertionError("library filters must not call TMDb")

    monkeypatch.setattr("app.services.tmdb.tmdb", fail_tmdb)

    with SessionLocal() as db:
        user = User(name="library-watched-test")
        db.add(user)
        db.flush()
        db.add_all(
            [
                WatchProgress(
                    user_id=user.id,
                    tmdb_id=910010,
                    media_type="movie",
                    season=0,
                    episode=0,
                    play_count=1,
                ),
                WatchProgress(
                    user_id=user.id,
                    tmdb_id=910011,
                    media_type="tv",
                    season=1,
                    episode=1,
                    play_count=1,
                ),
            ]
        )
        db.commit()
        watched = library_module._watched_map(db)

    assert (910010, "movie") in watched
    # сериалы не ходят в TMDb за числом сезонов; их «просмотрено» даёт Jellyfin
    assert all(media != "tv" for _id, media in watched)


def test_library_search_ignores_yo_and_case(client, monkeypatch):
    from app.routers import library as library_module

    class FakeJellyfin:
        def library(self):
            return {
                1: {
                    "item_id": "a",
                    "type": "Movie",
                    "media_type": "movie",
                    "name": "Звёздные войны: Эпизод 4",
                    "original_title": "Star Wars",
                    "year": 1977,
                    "genres": ["Science Fiction"],
                    "added_at": "2026-03-01T00:00:00Z",
                },
                2: {
                    "item_id": "b",
                    "type": "Movie",
                    "media_type": "movie",
                    "name": "Звездные бойцы",
                    "original_title": "Star Fighters",
                    "year": 2020,
                    "genres": [],
                    "added_at": "2026-02-01T00:00:00Z",
                },
            }

        def deep_link(self, item_id):
            return f"http://jellyfin/{item_id}"

    monkeypatch.setattr(library_module, "jellyfin", lambda: FakeJellyfin())

    no_yo = client.get("/api/library/items?q=звездные войны").json()
    assert [item["title"] for item in no_yo["items"]] == ["Звёздные войны: Эпизод 4"]

    with_yo = client.get("/api/library/items?q=звёздные").json()
    assert {item["title"] for item in with_yo["items"]} == {
        "Звёздные войны: Эпизод 4",
        "Звездные бойцы",
    }
