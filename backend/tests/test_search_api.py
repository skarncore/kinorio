from __future__ import annotations

import time


def test_health_and_config(client):
    health = client.get("/api/health").json()
    assert health["status"] == "ok"
    assert health["mock_mode"] is True
    assert health["upstreams"]["tmdb"] == "mock"

    config = client.get("/api/config").json()
    assert config["mock_mode"] is True
    assert any(genre["name"] == "Фантастика" for genre in config["genres"])
    assert config["preflight_budget"] == 6
    assert "more_three" in config["feature_flags"]


def test_metrics_endpoint(client):
    client.get("/api/health")
    text = client.get("/api/metrics").text
    assert "api_calls_total" in text


def test_search_library_first_and_play(client):
    response = client.get(
        "/api/search", params={"q": "Дюна", "scope": "all", "enrich": "1"}
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["results"]
    first = payload["results"][0]
    assert first["in_library"] is True
    assert first["status"] == "in_library"
    assert first["action"] == "play"
    assert first["rating"] is not None and first["rating"] > 0
    assert first["jellyfin_url"]
    assert first["source"] == "library"


def test_search_fast_returns_list_before_enrich(client):
    fast = client.get("/api/search", params={"q": "Дюна", "scope": "all"}).json()
    first = fast["results"][0]
    assert first["in_library"] is True
    assert first["action"] == "play"
    # быстрая фаза не ждёт details ради рейтинга медиатеки
    assert first["rating"] is None

    full = client.get(
        "/api/search", params={"q": "Дюна", "scope": "all", "enrich": "1"}
    ).json()
    assert full["results"][0]["rating"] > 0


def test_search_enrich_query_param(client, monkeypatch):
    from app.routers import search as router_module
    from app.schemas import SearchResponse

    calls: list[dict] = []

    def fake_search(db, q, **kwargs):
        calls.append(kwargs)
        return SearchResponse(query=q, scope=kwargs.get("scope", "all"), results=[])

    monkeypatch.setattr(router_module, "search", fake_search)
    assert client.get("/api/search", params={"q": "тест"}).status_code == 200
    assert (
        client.get("/api/search", params={"q": "тест", "enrich": "1"}).status_code
        == 200
    )
    assert calls[0]["enrich"] is False
    assert calls[1]["enrich"] is True


def test_tmdb_search_expand_is_lazy_and_reuses_base(monkeypatch):
    from app.services.tmdb import TMDbClient

    client = TMDbClient()
    client.mock = False
    calls: list[str] = []

    def fake_get(path, params=None, **kwargs):
        calls.append(path)
        if path == "/search/movie":
            return {
                "results": [
                    {
                        "id": 101,
                        "title": "Тестовый фильм",
                        "popularity": 10,
                        "vote_average": 7.1,
                        "vote_count": 100,
                        "genre_ids": [],
                    }
                ],
                "total_results": 1,
                "total_pages": 1,
            }
        if path == "/search/tv":
            return {"results": [], "total_results": 0, "total_pages": 1}
        raise AssertionError(f"unexpected TMDb call: {path}")

    expanded: list[str] = []

    def fake_expand(query, results, limit):
        expanded.append(query)
        return results

    monkeypatch.setattr(client, "_get", fake_get)
    monkeypatch.setattr(client, "_expand_collection", fake_expand)

    fast = client.search_page("тестовый запрос", 20, 1, expand=False)
    assert fast["results"][0]["tmdb_id"] == 101
    assert expanded == []
    assert calls == ["/search/movie", "/search/tv"]

    full = client.search_page("тестовый запрос", 20, 1, expand=True)
    assert full["results"][0]["tmdb_id"] == 101
    assert expanded == ["тестовый запрос"]
    # базовая выдача закэширована — повторных запросов к TMDb нет
    assert calls == ["/search/movie", "/search/tv"]


def test_search_external_gives_request(client):
    response = client.get("/api/search", params={"q": "Оппенгеймер", "scope": "all"})
    results = response.json()["results"]
    assert results
    assert results[0]["in_library"] is False
    assert results[0]["action"] == "request"
    assert results[0]["status"] in ("requestable", "quality_unknown")


def test_search_library_scope(client):
    response = client.get("/api/search", params={"q": "Оппенгеймер", "scope": "library"})
    assert response.json()["results"] == []


def test_search_requires_two_chars(client):
    assert client.get("/api/search", params={"q": "Д"}).json()["results"] == []


def test_search_response_has_pagination_fields(client):
    payload = client.get("/api/search", params={"q": "Дюна", "scope": "all"}).json()
    assert payload["page"] == 1
    assert "total_pages" in payload
    assert "total_results" in payload
    assert "has_more" in payload


def test_trailers_endpoint(client):
    response = client.get("/api/trailers/872585")
    assert response.status_code == 200
    trailers = response.json()
    assert trailers[0]["type"] == "Trailer"
    assert trailers[0]["official"] is True


def test_title_page_from_search(client):
    response = client.get("/api/titles/872585")
    assert response.status_code == 200
    detail = response.json()
    assert detail["title"] == "Оппенгеймер"
    assert detail["overview"]
    assert detail["rating"] == 8.2
    assert detail["runtime"] == 181
    assert any(genre["name"] == "Драма" for genre in detail["genres"])
    assert detail["action"] == "request"
    assert detail["trailer_candidates"]
    assert len(detail["cast"]) >= 3
    assert detail["directors"] and detail["directors"][0]["name"] == "Кристофер Нолан"
    assert detail["producers"]
    assert detail["collection"] is None
    assert detail["recommendations"]


def test_title_page_in_library_has_play(client):
    response = client.get("/api/titles/693134")
    assert response.status_code == 200
    detail = response.json()
    assert detail["status"] == "in_library"
    assert detail["action"] == "play"
    assert detail["jellyfin_url"]
    assert detail["cast"]
    assert detail["directors"] and detail["directors"][0]["name"] == "Дени Вильнёв"
    assert detail["producers"]
    assert detail["collection"] is not None
    part_ids = {part["tmdb_id"] for part in detail["collection"]["parts"]}
    assert 438631 in part_ids
    assert 693134 not in part_ids
    recommendation_ids = {rec["tmdb_id"] for rec in detail["recommendations"]}
    assert part_ids.isdisjoint(recommendation_ids)


def test_title_page_unknown_returns_404(client):
    assert client.get("/api/titles/999999").status_code == 404


def test_title_page_falls_back_to_cached_data(client, monkeypatch):
    assert client.get("/api/titles/872585").status_code == 200

    # карточка кэшируется — сбрасываем кэш, чтобы проверить сам fallback
    from app.services import title_feed

    title_feed.invalidate(872585, "movie")

    import app.services.library as library_module
    from app.http import UpstreamError

    class BrokenTMDb:
        def title_bundle(self, *_args, **_kwargs):
            raise UpstreamError("tmdb", "network error", status=None)

        def details(self, *_args, **_kwargs):
            raise UpstreamError("tmdb", "network error", status=None)

        def credits(self, *_args, **_kwargs):
            raise UpstreamError("tmdb", "network error", status=None)

        def similar(self, *_args, **_kwargs):
            raise UpstreamError("tmdb", "network error", status=None)

        def videos(self, *_args, **_kwargs):
            raise UpstreamError("tmdb", "network error", status=None)

        def collection(self, *_args, **_kwargs):
            raise UpstreamError("tmdb", "network error", status=None)

        def genres(self):
            return []

        def poster(self, _tmdb_id, _path):
            return None

    monkeypatch.setattr(library_module, "tmdb", lambda: BrokenTMDb())
    response = client.get("/api/titles/872585")
    assert response.status_code == 200
    payload = response.json()
    # карточка из БД отдаётся сразу, полная версия догружается в фоне —
    # страница сама перечитывает partial, повторяем это здесь
    deadline = time.monotonic() + 5
    while payload.get("partial") and time.monotonic() < deadline:
        time.sleep(0.2)
        payload = client.get("/api/titles/872585").json()
    assert payload["title"] == "Оппенгеймер"
    assert "сохранённые данные" in (payload["warning"] or "")
    assert payload["cast"] == []
    assert payload["recommendations"] == []


def test_trending_returns_five_cards(client):
    response = client.get("/api/trending")
    assert response.status_code == 200
    cards = response.json()
    assert len(cards) == 5
    assert cards[0]["title"] == "Дюна: Часть вторая"
    assert all(card["rating"] and card["rating"] > 0 for card in cards)
    assert all(card["poster_url"] for card in cards)
    assert len({card["tmdb_id"] for card in cards}) == 5


def test_trending_limit(client):
    assert len(client.get("/api/trending?limit=2").json()) == 2
    assert client.get("/api/trending?limit=0").status_code == 422


def test_trending_offset_for_infinite_scroll(client):
    first = client.get("/api/trending?limit=3&offset=0").json()
    second = client.get("/api/trending?limit=3&offset=3").json()
    assert len(first) == 3
    assert len(second) == 3
    assert {card["tmdb_id"] for card in first}.isdisjoint(
        {card["tmdb_id"] for card in second}
    )
    assert client.get("/api/trending?limit=5&offset=20").json() == []


def test_person_filmography_pagination(client):
    head = client.get("/api/people/137427/head")
    assert head.status_code == 200
    assert head.json()["name"] == "Дени Вильнёв"

    first = client.get("/api/people/137427/filmography?limit=1&page=1").json()
    assert first["total"] == 2
    assert first["has_more"] is True
    assert first["items"][0]["title"] == "Дюна: Часть вторая"

    second = client.get("/api/people/137427/filmography?limit=1&page=2").json()
    assert second["has_more"] is False
    assert second["items"][0]["title"] == "Дюна"


def test_actor_filmography_and_unknown_person(client):
    head = client.get("/api/people/1190668/head")
    assert head.json()["name"] == "Тимоти Шаламе"
    payload = client.get("/api/people/1190668/filmography").json()
    assert payload["total"] == 1
    assert payload["items"][0]["reason"] == "актёр"
    assert client.get("/api/people/999999/head").status_code == 404


def test_person_filmography_sorted_by_rating(client):
    payload = client.get("/api/people/525/filmography?limit=2").json()
    assert [item["title"] for item in payload["items"]] == [
        "Интерстеллар",
        "Оппенгеймер",
    ]
    ratings = [item["rating"] for item in payload["items"]]
    assert ratings == sorted(ratings, reverse=True)


def test_legacy_person_endpoint_is_deprecated(client):
    # Эндпоинт оставлен для старых клиентов, но страница ходит тремя частями.
    response = client.get("/api/people/137427?limit=1")
    assert response.status_code == 200
    assert response.json()["person"]["name"] == "Дени Вильнёв"
    spec = client.get("/openapi.json").json()
    assert spec["paths"]["/api/people/{person_id}"]["get"]["deprecated"] is True


def test_person_head_is_separate_from_slow_data(client):
    response = client.get("/api/people/137427/head")
    assert response.status_code == 200
    payload = response.json()
    assert payload["name"] == "Дени Вильнёв"
    # шапка без Wikidata: блоки приходят отдельным запросом
    assert payload["relations"] == []
    assert payload["awards"] == []


def test_person_filmography_endpoint_is_separate(client):
    payload = client.get("/api/people/137427/filmography?limit=1").json()
    assert payload["total"] == 2
    assert payload["has_more"] is True
    assert payload["items"][0]["title"] == "Дюна: Часть вторая"
    assert "person" not in payload
    assert client.get("/api/people/999999/filmography").status_code == 404


def test_person_extras_endpoint_returns_slow_block(client):
    payload = client.get("/api/people/137427/extras").json()
    assert set(payload) == {"biography", "biography_url", "relations", "awards"}
    # в mock-режиме внешних Wikidata-данных нет, но страница остаётся рабочей
    assert payload["relations"] == []
    assert payload["awards"] == []


def test_mock_poster_svg(client):
    response = client.get("/api/mock/poster/693134.svg")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("image/svg+xml")
    assert "<svg" in response.text


def test_filmography_puts_documentaries_and_music_last():
    from app.services.library import _filmography_key

    entries = [
        {"movie": {"title": "Documentary", "genre_ids": [99], "vote_average": 9.9, "vote_count": 5000}},
        {"movie": {"title": "Musical", "genre_ids": [10402], "vote_average": 9.8, "vote_count": 5000}},
        {"movie": {"title": "Drama", "genre_ids": [18], "vote_average": 7.0, "vote_count": 5000}},
        {"movie": {"title": "Action", "genre_ids": [28], "vote_average": 8.0, "vote_count": 5000}},
    ]
    ordered = [item["movie"]["title"] for item in sorted(entries, key=_filmography_key, reverse=True)]
    assert ordered == ["Action", "Drama", "Documentary", "Musical"]


def test_trending_can_be_limited_to_series(client):
    response = client.get("/api/trending", params={"media_type": "tv", "limit": 5})
    assert response.status_code == 200
    cards = response.json()
    assert cards
    assert all(card["media_type"] == "tv" for card in cards)


def test_calendar_merges_movies_and_series_by_date(client):
    response = client.get("/api/calendar", params={"days": 400, "limit": 20})
    assert response.status_code == 200
    items = response.json()
    assert items
    assert {item["media_type"] for item in items} == {"movie", "tv"}
    dates = [item["release_date"] for item in items]
    assert dates == sorted(dates)
    assert all(item["poster_url"] for item in items)
    assert all(isinstance(item["can_request"], bool) for item in items)
    # в мок-фикстурах все премьеры ещё впереди — запрашивать нечего
    assert all(item["can_request"] is False for item in items)


def test_calendar_can_filter_series(client):
    items = client.get("/api/calendar", params={"media_type": "tv", "days": 400}).json()
    assert items
    assert all(item["media_type"] == "tv" for item in items)
    assert client.get("/api/calendar?media_type=book").status_code == 422


def test_title_page_respects_media_type(client):
    series = client.get("/api/titles/95396", params={"media_type": "tv"})
    assert series.status_code == 200, series.text
    payload = series.json()
    assert payload["media_type"] == "tv"
    assert payload["title"] == "Разделение"

    # в мок-режиме id уникальны, поэтому проверяем только тип из фикстуры
    assert client.get("/api/titles/95396?media_type=book").status_code == 422


def test_series_seasons_and_episodes(client):
    payload = client.get("/api/titles/95396", params={"media_type": "tv"}).json()
    seasons = payload["seasons_detail"]
    assert [season["number"] for season in seasons] == [1, 2]
    assert seasons[0]["episodes"] == 3

    episodes = client.get("/api/titles/95396/season/2").json()
    assert [item["number"] for item in episodes] == [1, 2]
    assert episodes[0]["air_date"] == "2025-01-17"

    assert client.get("/api/titles/95396/season/9").json() == []


def test_global_search_finds_series(client):
    payload = client.get("/api/search", params={"q": "Разделение"}).json()
    found = {(item["title"], item["media_type"]) for item in payload["results"]}
    assert ("Разделение", "tv") in found


def test_global_search_keeps_movies(client):
    payload = client.get("/api/search", params={"q": "Оппенгеймер"}).json()
    found = {(item["title"], item["media_type"]) for item in payload["results"]}
    assert ("Оппенгеймер", "movie") in found


def test_episode_without_jellyfin_item_links_to_series(client, monkeypatch):
    """Файл есть в Sonarr, но Jellyfin не сопоставил серию — ведём на сериал."""
    from app.routers import search as search_router

    class FakeTMDb:
        def season(self, tmdb_id, season_number):
            return [
                {
                    "number": 1,
                    "name": "Pilot",
                    "air_date": "2022-09-01",
                    "overview": None,
                }
            ]

    class FakeJellyfin:
        def series_episodes(self, tmdb_id):
            return {}

        def library(self):
            return {84773: {"item_id": "series-1"}}

        def deep_link(self, item_id):
            return f"http://jellyfin/home/web/index.html#/details?id={item_id}"

    monkeypatch.setattr(search_router, "tmdb", lambda: FakeTMDb())
    monkeypatch.setattr(search_router, "jellyfin", lambda: FakeJellyfin())
    monkeypatch.setattr(
        search_router.series,
        "sonarr_episodes",
        lambda db, tmdb_id: [
            {
                "season": 1,
                "episode": 1,
                "title": "Pilot",
                "air_date": "2022-09-01",
                "has_file": True,
            }
        ],
    )

    payload = client.get("/api/titles/84773/season/1").json()

    assert payload[0]["in_library"] is True
    assert payload[0]["item_id"] is None
    assert payload[0]["jellyfin_url"].endswith("id=series-1")


def test_library_item_respects_media_type():
    """Одинаковый tmdb_id у фильма и сериала не даёт ложный in_library."""
    from app.services.jellyfin import library_item

    library = {4242: {"tmdb_id": 4242, "media_type": "tv", "item_id": "abc"}}

    assert library_item(library, 4242, "movie") is None
    assert library_item(library, 4242, "tv") is not None
    assert library_item(library, 0, "tv") is None


def test_trending_reports_release_state(db, monkeypatch):
    from types import SimpleNamespace

    from app.schemas import Card
    from app.services import library

    titles = [
        {"tmdb_id": 1, "release_date": "2020-01-01"},
        {"tmdb_id": 2, "release_date": "2020-01-01"},
        {"tmdb_id": 3, "release_date": "2020-01-01"},
        {"tmdb_id": 4, "release_date": "2020-01-01"},
    ]
    checks = {
        1: {"state": "ok", "title": "Rus release", "audio_language": "ru"},
        2: {"state": "ok", "title": "Eng release", "audio_language": "other"},
        3: {"state": "no_release", "title": None},
    }
    monkeypatch.setattr(library, "trending_titles", lambda media_type, limit: titles)
    monkeypatch.setattr(library, "_trending_released", lambda title, media_type: True)
    monkeypatch.setattr(library, "jellyfin", lambda: SimpleNamespace(library=lambda: {}))
    monkeypatch.setattr(
        library, "cached_check", lambda media_type, tmdb_id: checks.get(tmdb_id)
    )
    monkeypatch.setattr(
        library,
        "_summary_card",
        lambda db, movie, library_map, quality_profile="1080p_ru", reason="": Card(
            title_id=f"t{movie['tmdb_id']}",
            tmdb_id=movie["tmdb_id"],
            title=f"Title {movie['tmdb_id']}",
        ),
    )

    cards = {card.tmdb_id: card for card in library.trending(db, limit=10)}

    assert (cards[1].audio_verified, cards[1].source_found) == (True, True)
    assert cards[1].release_state == "ok"
    assert (cards[2].audio_verified, cards[2].source_found) == (False, True)
    assert cards[3].audio_verified is False
    assert cards[3].source_found is False
    assert cards[3].release_state == "no_release"
    assert cards[4].release_state is None


def test_trending_library_series_uses_cached_check(db, monkeypatch):
    from types import SimpleNamespace

    from app.schemas import Card
    from app.services import library

    monkeypatch.setattr(
        library, "trending_titles", lambda media_type, limit: [{"tmdb_id": 1}]
    )
    monkeypatch.setattr(library, "_trending_released", lambda title, media_type: True)
    monkeypatch.setattr(
        library,
        "jellyfin",
        lambda: SimpleNamespace(
            library=lambda: {
                1: {"tmdb_id": 1, "media_type": "tv", "audio_tracks": []}
            }
        ),
    )
    monkeypatch.setattr(
        library,
        "cached_check",
        lambda media_type, tmdb_id: {
            "state": "ok",
            "title": "Show.S01E01-E08",
            "audio_language": "ru",
        },
    )
    monkeypatch.setattr(
        library,
        "_summary_card",
        lambda *args, **kwargs: Card(title_id="t1", tmdb_id=1, title="Show"),
    )

    card = library.trending(db, media_type="tv", limit=5)[0]

    assert card.audio_verified is True
    assert card.source_found is False
    assert card.release_state is None


def test_trending_library_without_tracks_has_no_badge(db, monkeypatch):
    from types import SimpleNamespace

    from app.schemas import Card
    from app.services import library

    monkeypatch.setattr(
        library, "trending_titles", lambda media_type, limit: [{"tmdb_id": 1}]
    )
    monkeypatch.setattr(library, "_trending_released", lambda title, media_type: True)
    monkeypatch.setattr(
        library,
        "jellyfin",
        lambda: SimpleNamespace(
            library=lambda: {
                1: {"tmdb_id": 1, "media_type": "tv", "audio_tracks": []}
            }
        ),
    )
    monkeypatch.setattr(library, "cached_check", lambda *args: None)
    monkeypatch.setattr(
        library,
        "_summary_card",
        lambda *args, **kwargs: Card(title_id="t1", tmdb_id=1, title="Show"),
    )

    card = library.trending(db, media_type="tv", limit=5)[0]

    assert card.audio_verified is None
    assert card.release_state is None


def test_season_uses_sonarr_split_when_numbering_differs(client, monkeypatch):
    """Solo Leveling: TMDb склеил два курса в S1, Sonarr делит на S01 и S02."""
    from app.routers import search as search_router

    class FakeTMDb:
        def season(self, tmdb_id, season_number):
            if season_number != 1:
                return []
            return [
                {
                    "number": number,
                    "name": f"Эпизод {number}",
                    "air_date": f"2024-01-{number:02d}",
                    "overview": None,
                }
                for number in range(1, 26)
            ]

    class FakeJellyfin:
        def series_episodes(self, tmdb_id):
            return {}

        def library(self):
            return {127532: {"item_id": "series-1"}}

        def deep_link(self, item_id):
            return f"http://jellyfin/{item_id}"

    sonarr_rows = [
        {
            "season": 1,
            "episode": number,
            "title": f"Курс 1, серия {number}",
            "air_date": f"2024-01-{number:02d}",
            "has_file": False,
        }
        for number in range(1, 13)
    ] + [
        {
            "season": 2,
            "episode": number,
            "title": f"Курс 2, серия {number}",
            "air_date": f"2025-01-{number:02d}",
            "has_file": True,
        }
        for number in range(1, 14)
    ]

    monkeypatch.setattr(search_router, "tmdb", lambda: FakeTMDb())
    monkeypatch.setattr(search_router, "jellyfin", lambda: FakeJellyfin())
    monkeypatch.setattr(
        search_router.series, "sonarr_episodes", lambda db, tmdb_id: sonarr_rows
    )

    first = client.get("/api/titles/127532/season/1").json()
    assert len(first) == 12
    assert all(item["in_library"] is False for item in first)
    assert first[0]["name"] == "Курс 1, серия 1"

    second = client.get("/api/titles/127532/season/2").json()
    assert len(second) == 13
    assert all(item["in_library"] is True for item in second)
    assert second[0]["name"] == "Курс 2, серия 1"


def test_season_fresh_param_refreshes_jellyfin_state(client, monkeypatch):
    """Возврат из плеера передаёт fresh=1: кэш серий на 30 с не мешает."""
    from app.routers import search as search_router

    calls: list[tuple[int, bool]] = []

    class FakeTMDb:
        def season(self, tmdb_id, season_number):
            return []

    class FakeJellyfin:
        def series_episodes(self, tmdb_id, **kwargs):
            calls.append((tmdb_id, bool(kwargs.get("fresh"))))
            return {}

        def library(self):
            return {}

    monkeypatch.setattr(search_router, "tmdb", lambda: FakeTMDb())
    monkeypatch.setattr(search_router, "jellyfin", lambda: FakeJellyfin())
    monkeypatch.setattr(search_router.series, "sonarr_episodes", lambda db, tmdb_id: [])

    assert client.get("/api/titles/424242/season/1").status_code == 200
    assert client.get("/api/titles/424242/season/1?fresh=1").status_code == 200
    assert calls == [(424242, False), (424242, True)]
