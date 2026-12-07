from __future__ import annotations

from app.services.tmdb import _normalize_movie, normalize_trailer_candidates, rerank_search


def video(
    key: str,
    type_: str = "Trailer",
    language: str = "en",
    official: bool = True,
    site: str = "YouTube",
) -> dict:
    return {
        "key": key,
        "type": type_,
        "iso_639_1": language,
        "official": official,
        "site": site,
    }


def test_unofficial_ru_dub_is_used_when_no_official_ru():
    videos = [
        video("fan-ru", language="ru", official=False),
        video("official-en-trailer", language="en"),
    ]
    result = normalize_trailer_candidates(videos)
    assert [item["youtube_key"] for item in result] == ["fan-ru", "official-en-trailer"]
    assert result[0]["official"] is False


def test_official_ru_wins_over_unofficial_ru():
    videos = [
        video("fan-ru", language="ru", official=False),
        video("official-ru", language="ru"),
    ]
    result = normalize_trailer_candidates(videos)
    assert [item["youtube_key"] for item in result] == ["official-ru", "fan-ru"]


def test_priority_trailer_ru_then_teaser_and_limit():
    videos = [video(f"teaser-{index}", type_="Teaser") for index in range(20)]
    videos.append(video("trailer-ru", language="ru"))
    result = normalize_trailer_candidates(videos)
    assert result[0]["youtube_key"] == "trailer-ru"
    assert len(result) == 6


def test_unofficial_clips_are_ignored():
    assert normalize_trailer_candidates(
        [video("fan-clip", type_="Clip", official=False)]
    ) == []


def test_non_youtube_videos_are_ignored():
    assert normalize_trailer_candidates([video("vimeo", site="Vimeo")]) == []


def test_search_relevance_prefers_main_films_over_cartoons():
    movies = [
        {
            "title": "Финес и Ферб: Звездные войны",
            "original_title": "Phineas and Ferb: Star Wars",
            "vote_count": 233,
            "popularity": 2,
        },
        {
            "title": "LEGO Звёздные Войны: Поиск R2-D2",
            "original_title": "LEGO Star Wars: The Quest for R2-D2",
            "vote_count": 43,
            "popularity": 1,
        },
        {
            "title": "Звёздные войны: Эпизод 4 - Новая надежда",
            "original_title": "Star Wars",
            "vote_count": 23144,
            "popularity": 32,
        },
    ]
    result = rerank_search("звездные войны", movies)
    assert result[0]["title"].startswith("Звёздные войны: Эпизод 4")


def test_search_relevance_exact_title_wins():
    movies = [
        {"title": "Дюна: Часть вторая", "vote_count": 9000, "popularity": 900},
        {"title": "Дюна", "vote_count": 1000, "popularity": 100},
    ]
    result = rerank_search("Дюна", movies)
    assert result[0]["title"] == "Дюна"


def test_normalize_tv_uses_name_and_maps_genres():
    tv = _normalize_movie(
        {
            "id": 95396,
            "name": "Разделение",
            "original_name": "Severance",
            "first_air_date": "2022-02-18",
            "genre_ids": [18, 9648, 10765],
            "vote_average": 8.4,
        },
        media_type="tv",
    )
    assert tv["media_type"] == "tv"
    assert tv["title"] == "Разделение"
    assert tv["original_title"] == "Severance"
    assert tv["year"] == 2022
    assert tv["score_genres"] == [18, 9648, 878]


def test_content_types_split_movies_series_cartoons_anime():
    from app.services.tmdb import TMDbClient

    client = TMDbClient()
    movies = client.discover_content([], ["movies"], limit=10)
    cartoons = client.discover_content([], ["cartoons"], limit=10)
    series = client.discover_content([], ["series"], limit=10)
    anime = client.discover_content([], ["anime"], limit=10)
    assert movies and all(item["media_type"] == "movie" for item in movies)
    assert all(16 not in item["genre_ids"] for item in movies)
    assert cartoons and all(16 in item["genre_ids"] for item in cartoons)
    assert series and all(item["media_type"] == "tv" for item in series)
    assert anime == []


def test_collection_expansion_adds_missing_franchise_parts():
    from app.services.tmdb import TMDbClient

    client = TMDbClient.__new__(TMDbClient)
    client.details = lambda _tmdb_id: {"collection_id": 10}  # type: ignore[method-assign]
    client.collection = lambda _collection_id: {  # type: ignore[method-assign]
        "name": "Звёздные войны (Коллекция)",
        "parts": [
            {"tmdb_id": 11, "media_type": "movie", "title": "Эпизод 4", "release_date": "1977-05-25"},
            {"tmdb_id": 140607, "media_type": "movie", "title": "Эпизод 7", "release_date": "2015-12-15"},
            {"tmdb_id": 181808, "media_type": "movie", "title": "Эпизод 8", "release_date": "2017-12-13"},
        ],
    }
    movies = [
        {"tmdb_id": 11, "media_type": "movie", "title": "Эпизод 4", "release_date": "1977-05-25"},
        {"tmdb_id": 181808, "media_type": "movie", "title": "Эпизод 8", "release_date": "2017-12-13"},
    ]
    result = client._expand_collection("звездные войны", movies, 20)
    assert [item["tmdb_id"] for item in result] == [11, 140607, 181808]


def test_universe_for_detects_marvel_keyword_and_star_wars_collection():
    from app.services.tmdb import universe_for

    mcu = universe_for(None, [{"id": 9715}, {"id": 180547}])
    assert mcu is not None and mcu.name == "Marvel"

    star_wars = universe_for(10, [])
    assert star_wars is not None and star_wars.name == "Star Wars"

    assert universe_for(131292, [{"id": 9715}]) is None
    assert universe_for(None, []) is None


def test_universe_parts_merges_collection_and_spin_offs():
    from app.config import Settings
    from app.services.tmdb import TMDbClient, Universe

    client = TMDbClient.__new__(TMDbClient)
    client.settings = Settings(mock_mode="false")
    client.mock = False
    client.collection = lambda _id: {  # type: ignore[method-assign]
        "parts": [
            {"tmdb_id": 11, "title": "Эпизод 4", "release_date": "1977-05-25"},
            {"tmdb_id": 1891, "title": "Эпизод 5", "release_date": "1980-05-20"},
        ]
    }
    client.details = lambda _id: {  # type: ignore[method-assign]
        "tmdb_id": 330459,
        "title": "Изгой-один",
        "release_date": "2016-12-14",
    }
    universe = Universe("Star Wars", collection_id=10, extra_ids=(330459,))

    parts = client.universe_parts(universe, limit=10)

    assert [part["tmdb_id"] for part in parts] == [11, 1891, 330459]


def test_universe_movies_requests_feature_films_in_release_order():
    from app.config import Settings
    from app.services.tmdb import TMDbClient

    client = TMDbClient.__new__(TMDbClient)
    client.settings = Settings(mock_mode="false")
    client.mock = False
    calls: list[dict] = []
    pages = {
        1: {
            "results": [{"id": 1726, "title": "Iron Man", "release_date": "2008-05-01"}],
            "total_pages": 2,
        },
        2: {
            "results": [{"id": 10138, "title": "Iron Man 2", "release_date": "2010-05-07"}],
            "total_pages": 2,
        },
    }

    def fake_get(path: str, params: dict | None = None) -> dict:
        calls.append({"path": path, **(params or {})})
        return pages[params["page"]]

    client._get = fake_get  # type: ignore[method-assign]
    movies = client.universe_movies(180547, limit=40)

    assert calls[0]["path"] == "/discover/movie"
    assert calls[0]["with_keywords"] == 180547
    assert calls[0]["with_runtime.gte"] == 65
    assert calls[0]["sort_by"] == "primary_release_date.asc"
    assert [page["page"] for page in calls] == [1, 2]
    assert [movie["tmdb_id"] for movie in movies] == [1726, 10138]
