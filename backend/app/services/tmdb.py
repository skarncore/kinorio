from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from ..cache import make_key
from ..config import get_settings
from ..http import UpstreamError, get_http
from ..mocks import fixtures
from ..rating import weighted_rating
from .base import cached_call, image_url, poster_url


_TOKEN_RE = re.compile(r"[0-9a-zа-я]+")

CATALOG_KINDS = ("movies", "series", "cartoons", "anime")

# окно «свежести» для каталога: 24 месяца назад
RECENT_CATALOG_DAYS = 730

# TMDb has no single "franchise" entity: Marvel is tagged with a keyword,
# Star Wars with a collection plus standalone spin-offs. Each universe
# points at whichever source TMDb actually maintains.
UNIVERSE_MIN_RUNTIME = 65
# ключевое слово TMDb «anime» — единственный способ отличить аниме от анимации
ANIME_KEYWORD_ID = 210024


@dataclass(frozen=True)
class Universe:
    name: str
    keyword_id: int | None = None
    collection_id: int | None = None
    extra_ids: tuple[int, ...] = ()


UNIVERSES: tuple[Universe, ...] = (
    Universe("Marvel", keyword_id=180547),
    # Rogue One, Solo и анимационный The Clone Wars не входят в коллекцию.
    Universe("Star Wars", collection_id=10, extra_ids=(330459, 348350, 12180)),
)


def universe_for(
    collection_id: int | None,
    keywords: list[dict[str, Any]],
) -> Universe | None:
    """Match the title against a known universe (keyword or collection)."""
    keyword_ids = {int(keyword.get("id") or 0) for keyword in keywords}
    for universe in UNIVERSES:
        if universe.keyword_id is not None and universe.keyword_id in keyword_ids:
            return universe
        if universe.collection_id is not None and collection_id == universe.collection_id:
            return universe
    return None

# Movie genre → TMDb TV genre (TV has its own taxonomy).
MOVIE_TO_TV_GENRES: dict[int, list[int]] = {
    28: [10759],
    12: [10759],
    14: [10765],
    878: [10765],
    10752: [10768],
    35: [35],
    80: [80],
    99: [99],
    18: [18],
    10751: [10751],
    9648: [9648],
    37: [37],
}

TV_TO_MOVIE_GENRE: dict[int, int] = {
    10759: 28,
    10765: 878,
    10768: 10752,
    35: 35,
    80: 80,
    99: 99,
    18: 18,
    10751: 10751,
    9648: 9648,
    37: 37,
}


def _normalize_text(value: str | None) -> str:
    return (value or "").lower().replace("ё", "е").strip()


def _tokens(value: str | None) -> list[str]:
    return _TOKEN_RE.findall(_normalize_text(value))


def search_relevance(query: str, movie: dict[str, Any]) -> float:
    """How well a TMDb result matches the typed query (0..1.2)."""
    normalized_query = _normalize_text(query)
    query_tokens = _tokens(query)
    if not query_tokens:
        return 0.0
    best = 0.0
    for text in (movie.get("title"), movie.get("original_title")):
        normalized = _normalize_text(text)
        if not normalized:
            continue
        if normalized == normalized_query:
            best = max(best, 1.2)
        elif normalized_query in normalized:
            best = max(best, 1.0)
        else:
            title_tokens = set(_tokens(text))
            matched = sum(1 for token in query_tokens if token in title_tokens)
            best = max(best, 0.7 * matched / len(query_tokens))
    return best


def rerank_search(query: str, movies: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """TMDb relevance is poor for localized queries; prefer title match then votes."""
    return sorted(
        movies,
        key=lambda movie: (
            search_relevance(query, movie),
            weighted_rating(
                movie.get("vote_average"),
                movie.get("vote_count"),
                media_type=str(movie.get("media_type") or "movie"),
            ),
            float(movie.get("popularity") or 0),
        ),
        reverse=True,
    )


def _normalize_movie(
    raw: dict[str, Any],
    *,
    similarity: float | None = None,
    media_type: str | None = None,
) -> dict[str, Any]:
    raw_genres = raw.get("genres") or []
    if raw_genres and isinstance(raw_genres[0], dict):
        genre_ids = [int(g["id"]) for g in raw_genres]
    elif raw.get("genre_ids"):
        genre_ids = [int(g) for g in raw.get("genre_ids") or []]
    else:
        genre_ids = [int(g) for g in raw_genres]

    resolved_type = (
        media_type
        or raw.get("media_type")
        or (
            "tv"
            if raw.get("first_air_date") or (raw.get("name") and not raw.get("title"))
            else "movie"
        )
    )
    release_date = raw.get("release_date") or raw.get("first_air_date") or ""
    title = raw.get("title") or raw.get("name") or ""
    original_title = raw.get("original_title") or raw.get("original_name") or ""
    collection = raw.get("collection") or raw.get("belongs_to_collection") or None
    if isinstance(collection, dict):
        collection_id = collection.get("id")
        collection_name = collection.get("name")
    else:
        collection_id = collection_name = None

    score_genres = (
        [TV_TO_MOVIE_GENRE.get(genre, genre) for genre in genre_ids]
        if resolved_type == "tv"
        else list(genre_ids)
    )

    return {
        "tmdb_id": int(raw.get("tmdb_id") or raw.get("id")),
        "media_type": resolved_type,
        "title": title,
        "original_title": original_title,
        "original_language": (raw.get("original_language") or "").lower() or None,
        "year": raw.get("year") or (int(release_date[:4]) if release_date[:4].isdigit() else None),
        "overview": raw.get("overview") or "",
        "poster_path": raw.get("poster_path"),
        "genre_ids": genre_ids,
        "score_genres": score_genres,
        "runtime": raw.get("runtime"),
        "release_date": release_date or None,
        "digital_release_date": raw.get("digital_release_date"),
        "vote_average": float(raw.get("vote_average") or 0.0),
        "vote_count": int(raw.get("vote_count") or 0),
        "popularity": float(raw.get("popularity") or 0.0),
        "collection_id": collection_id,
        "collection_name": collection_name,
        "number_of_seasons": raw.get("number_of_seasons"),
        "number_of_episodes": raw.get("number_of_episodes"),
        "last_air_date": raw.get("last_air_date"),
        "next_episode_to_air": raw.get("next_episode_to_air"),
        "tv_status": raw.get("status") if resolved_type == "tv" else None,
        "seasons_info": (
            [
                {
                    "number": int(season["season_number"]),
                    "name": season.get("name"),
                    "episodes": season.get("episode_count"),
                    "air_date": season.get("air_date"),
                }
                for season in raw.get("seasons") or []
                if season.get("season_number") is not None
                and int(season["season_number"]) > 0
            ]
            if resolved_type == "tv"
            else []
        ),
        "similarity": similarity if similarity is not None else float(raw.get("similarity") or 0.0),
    }


def release_status_for(movie: dict[str, Any]) -> str:
    settings = get_settings()
    if settings.is_mock:
        fixture = fixtures.find(movie["tmdb_id"])
        if fixture:
            return fixtures.release_status(fixture)
    digital = movie.get("digital_release_date")
    if digital:
        try:
            return "released" if date.fromisoformat(digital) <= date.today() else "upcoming"
        except ValueError:
            pass
    release = movie.get("release_date")
    if release:
        try:
            return "released" if date.fromisoformat(release) <= date.today() else "upcoming"
        except ValueError:
            pass
    return "unknown"


def normalize_trailer_candidates(videos: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Order YouTube videos for the reel.

    Priority: Trailer ru (official first) → Trailer any → Teaser ru →
    Teaser any → other official → other. Unofficial fan dubs are allowed but
    marked with official=false for the UI.
    """
    candidates = [
        video
        for video in videos
        if video.get("site") in (None, "YouTube") and video.get("key")
    ]
    candidates = [
        video
        for video in candidates
        if video.get("official")
        or video.get("type") in ("Trailer", "Teaser")
    ]

    def rank(video: dict[str, Any]) -> tuple:
        video_type = video.get("type") or "Trailer"
        type_rank = {"Trailer": 0, "Teaser": 1}.get(video_type, 2)
        language = video.get("iso_639_1") or video.get("language")
        language_rank = 0 if language == "ru" else 1
        official_rank = 0 if video.get("official") else 1
        return (type_rank, language_rank, official_rank)

    ordered = sorted(candidates, key=rank)
    result = []
    for video in ordered:
        video_type = video.get("type") or "Trailer"
        result.append(
            {
                "youtube_key": video.get("key"),
                "type": video_type,
                "language": video.get("iso_639_1") or video.get("language"),
                "official": bool(video.get("official")),
                "is_fallback": video_type != "Trailer",
            }
        )
    # больше шести роликов на фильм не помещается в выбор трейлера на ТВ
    return [v for v in result if v.get("youtube_key")][:6]


class TMDbClient:
    def __init__(self) -> None:
        self.settings = get_settings()
        self.mock = self.settings.is_mock

    # -- helpers -----------------------------------------------------------
    @property
    def _headers(self) -> dict[str, str]:
        if self.settings.tmdb_access_token:
            return {"Authorization": f"Bearer {self.settings.tmdb_access_token}"}
        return {}

    def _get(
        self, path: str, params: dict[str, Any] | None = None, *, localize: bool = True
    ) -> dict[str, Any]:
        params = dict(params or {})
        if not self.settings.tmdb_access_token and self.settings.tmdb_api_key:
            params["api_key"] = self.settings.tmdb_api_key
        if localize:
            params.setdefault("language", self.settings.tmdb_language)
        url = f"{self.settings.tmdb_base_url}{path}"
        return get_http().get_json("tmdb", url, params=params, headers=self._headers)

    # -- public ------------------------------------------------------------
    def genres(self) -> list[dict[str, Any]]:
        if self.mock:
            return fixtures.GENRES

        def load() -> list[dict[str, Any]]:
            data = self._get("/genre/movie/list")
            return data.get("genres", [])

        return cached_call(
            "tmdb", make_key("tmdb", "genres"), self.settings.tmdb_genres_ttl, load
        )

    def tv_genres(self) -> list[dict[str, Any]]:
        """Жанры сериалов: у TMDb отдельный список с другими id."""
        if self.mock:
            return fixtures.GENRES

        def load() -> list[dict[str, Any]]:
            data = self._get("/genre/tv/list")
            return data.get("genres", [])

        return cached_call(
            "tmdb", make_key("tmdb", "tv-genres"), self.settings.tmdb_genres_ttl, load
        )

    def search(self, query: str, limit: int = 20) -> list[dict[str, Any]]:
        return self.search_page(query, limit, 1)["results"]

    def _expand_collection(
        self, query: str, results: list[dict[str, Any]], limit: int
    ) -> list[dict[str, Any]]:
        """If a narrow search hits one film of a franchise, add the other parts.

        Сериалы из общего поиска сохраняются: коллекция TMDb есть только
        у фильмов.
        """
        movies = [
            item
            for item in results
            if (item.get("media_type") or "movie") == "movie"
        ]
        if not movies:
            return results
        collection_id = None
        for candidate in movies[:3]:
            if candidate.get("collection_id"):
                collection_id = candidate["collection_id"]
                break
            try:
                details = self.details(candidate["tmdb_id"])
            except Exception:
                continue
            if details.get("collection_id"):
                collection_id = details["collection_id"]
                break
        if not collection_id:
            return results
        try:
            collection_data = self.collection(collection_id)
        except Exception:
            return results
        collection_tokens = set(_tokens(collection_data.get("name") or ""))
        query_tokens = set(_tokens(query))
        if query_tokens and collection_tokens and not (query_tokens & collection_tokens):
            return results

        parts = sorted(
            collection_data.get("parts", []),
            key=lambda part: part.get("release_date") or "",
        )
        merged: list[dict[str, Any]] = []
        seen: set[tuple[str, int]] = set()
        for part in parts + results:
            key = (part.get("media_type") or "movie", int(part["tmdb_id"]))
            if key in seen:
                continue
            seen.add(key)
            merged.append(part)
            if len(merged) >= limit:
                break
        return merged

    def _search_base(self, query: str, limit: int = 20, page: int = 1) -> dict[str, Any]:
        if self.mock:
            movies = [_normalize_movie(item) for item in fixtures.search(query, limit)]
            return {
                "results": rerank_search(query, movies),
                "page": 1,
                "total_pages": 1,
                "total_results": len(movies),
            }

        def load() -> dict[str, Any]:
            # movie и tv — независимые запросы: параллельно экономим один
            # сетевой «раунд» к TMDb (на холодном кэше это заметно).
            with ThreadPoolExecutor(max_workers=2) as pool:
                movie_future = pool.submit(
                    self._get, "/search/movie", {"query": query, "page": page}
                )
                tv_future = pool.submit(
                    self._get, "/search/tv", {"query": query, "page": page}
                )
                movie_data = movie_future.result()
                tv_data = tv_future.result()
            movies = [
                _normalize_movie(item, media_type="movie")
                for item in movie_data.get("results", [])
            ]
            shows = [
                _normalize_movie(item, media_type="tv")
                for item in tv_data.get("results", [])
            ]
            results = rerank_search(query, movies + shows)[:limit]
            total_results = int(
                (movie_data.get("total_results") or 0)
                + (tv_data.get("total_results") or 0)
            )
            return {
                "results": results,
                "page": page,
                "total_pages": max(
                    int(movie_data.get("total_pages") or 1),
                    int(tv_data.get("total_pages") or 1),
                ),
                "total_results": max(total_results, len(results)),
            }

        return cached_call(
            "tmdb",
            make_key("tmdb", "search7", query.lower(), limit, page),
            self.settings.tmdb_search_ttl,
            load,
        )

    def search_page(
        self,
        query: str,
        limit: int = 20,
        page: int = 1,
        *,
        expand: bool = True,
    ) -> dict[str, Any]:
        """Поиск TMDb; expand=True дозапрашивает части коллекции.

        Фаза списка (/api/search) вызывает expand=False: коллекция требует
        ещё до 4 последовательных запросов к TMDb и не должна задерживать
        первую выдачу. Фронт потом просит полный результат с enrich=1.
        """
        base = self._search_base(query, limit, page)
        results = list(base["results"])
        total_results = int(base["total_results"])
        if expand and page == 1 and not self.mock:
            results = self._expand_collection(query, results, limit)
            total_results = max(total_results, len(results))
        return {
            "results": results,
            "page": base["page"],
            "total_pages": base["total_pages"],
            "total_results": total_results,
        }

    def _discover_source(
        self,
        media_type: str,
        genre_ids: list[int],
        *,
        limit: int,
        released_only: bool,
        animation: str | None,
        with_language: str | None,
        without_language: str | None,
    ) -> list[dict[str, Any]]:
        if self.mock:
            base = fixtures.MOVIES if media_type == "movie" else fixtures.SERIES
            items = []
            for item in base:
                genres = set(item.get("genres") or [])
                if genre_ids and not (genres & set(genre_ids)):
                    continue
                if animation == "only" and 16 not in genres:
                    continue
                if animation == "exclude" and 16 in genres:
                    continue
                if with_language == "ja":
                    continue
                items.append(item)
            items.sort(key=lambda item: -(item.get("popularity") or 0))
            return [
                _normalize_movie(item, media_type=media_type)
                for item in items[:limit]
            ]

        def load() -> list[dict[str, Any]]:
            endpoint = "/discover/movie" if media_type == "movie" else "/discover/tv"
            params: dict[str, Any] = {
                "sort_by": "popularity.desc",
                "vote_count.gte": 80,
                "vote_average.gte": 6.0,
                "page": 1,
            }
            genres = list(genre_ids)
            if animation == "only" and 16 not in genres:
                genres.append(16)
            if genres:
                params["with_genres"] = ",".join(str(g) for g in sorted(set(genres)))
            if animation == "exclude":
                params["without_genres"] = "16"
            if with_language:
                params["with_original_language"] = with_language
            if without_language:
                params["without_original_language"] = without_language
            if released_only:
                date_key = (
                    "primary_release_date.lte"
                    if media_type == "movie"
                    else "first_air_date.lte"
                )
                params[date_key] = date.today().isoformat()
            data = self._get(endpoint, params)
            rows = [
                _normalize_movie(item, media_type=media_type)
                for item in data.get("results", [])[:limit]
            ]
            if without_language:
                # without_original_language в discover не работает — режем сами
                rows = [
                    row
                    for row in rows
                    if str(row.get("original_language") or "") != without_language
                ]
            return rows

        return cached_call(
            "tmdb",
            make_key(
                "tmdb",
                "discover-source",
                media_type,
                sorted(genre_ids),
                limit,
                released_only,
                animation or "",
                with_language or "",
                without_language or "",
            ),
            self.settings.tmdb_cache_ttl,
            load,
        )

    def discover_content(
        self,
        genre_ids: list[int],
        content_types: list[str],
        *,
        limit: int = 40,
        released_only: bool = True,
    ) -> list[dict[str, Any]]:
        movie_genres = [genre for genre in genre_ids if genre != 16]
        tv_genres = sorted(
            {
                tv_genre
                for genre in movie_genres
                for tv_genre in MOVIE_TO_TV_GENRES.get(genre, [])
            }
        )
        sources: list[tuple[str, list[int], str | None, str | None, str | None]] = []
        for content_type in content_types:
            if content_type == "movies":
                sources.append(("movie", movie_genres, "exclude", None, None))
            elif content_type == "series":
                if not genre_ids or tv_genres:
                    sources.append(("tv", tv_genres, "exclude", None, None))
            elif content_type == "cartoons":
                sources.append(("movie", movie_genres, "only", None, "ja"))
            elif content_type == "anime":
                sources.append(("movie", movie_genres, "only", "ja", None))
                if not genre_ids or tv_genres:
                    sources.append(("tv", tv_genres, "only", "ja", None))

        results: list[dict[str, Any]] = []
        seen: set[tuple[str, int]] = set()
        for media_type, genres, animation, with_language, without_language in sources:
            for item in self._discover_source(
                media_type,
                genres,
                limit=limit,
                released_only=released_only,
                animation=animation,
                with_language=with_language,
                without_language=without_language,
            ):
                key = (item["media_type"], item["tmdb_id"])
                if key in seen:
                    continue
                seen.add(key)
                results.append(item)
                if len(results) >= limit:
                    return results
        return results

    def discover_catalog(self, kind: str, *, pages: int = 5) -> list[dict[str, Any]]:
        """Популярное по категории каталога: фильмы, сериалы, мультфильмы, аниме.

        Возвращает пул тайтлов TMDb (не больше 10 страниц), уже вышедших по
        дате релиза. Порядок — по популярности; кэш на сутки.
        """
        if kind not in CATALOG_KINDS:
            raise ValueError(f"unknown catalog kind: {kind}")
        pages = max(1, min(int(pages), 10))

        if self.mock:
            pool: list[dict[str, Any]] = []
            for item in [*fixtures.MOVIES, *fixtures.SERIES]:
                genres = set(item.get("genres") or [])
                is_animation = 16 in genres
                language = str(item.get("original_language") or "").lower()
                media_type = str(item.get("media_type") or "movie")
                if kind == "movies" and (media_type != "movie" or is_animation):
                    continue
                if kind == "series" and (media_type != "tv" or is_animation):
                    continue
                if kind == "cartoons" and (media_type != "movie" or not is_animation or language == "ja"):
                    continue
                if kind == "anime" and (not is_animation or language != "ja"):
                    continue
                pool.append(_normalize_movie(item, media_type=media_type))
            pool.sort(key=lambda entry: -(entry.get("popularity") or 0))
            return pool

        # «Популярное сейчас», а не за всё время: ограничиваем окно свежими
        # релизами. Иначе в сериалах и аниме всплывают вечные долгожители.
        today = date.today().isoformat()
        recent = (date.today() - timedelta(days=RECENT_CATALOG_DAYS)).isoformat()
        specs: list[tuple[str, dict[str, str]]] = []
        if kind == "movies":
            specs.append(("movie", {"without_genres": "16"}))
        elif kind == "series":
            specs.append(("tv", {"without_genres": "16"}))
        elif kind == "cartoons":
            specs.append(("movie", {"with_genres": "16"}))
        else:
            specs.append(("movie", {"with_genres": "16"}))
            specs.append(("tv", {"with_genres": "16"}))

        def load() -> list[dict[str, Any]]:
            collected: list[dict[str, Any]] = []
            seen: set[tuple[str, int]] = set()
            for media_type, extra in specs:
                endpoint = "/discover/movie" if media_type == "movie" else "/discover/tv"
                params: dict[str, Any] = {
                    "sort_by": "popularity.desc",
                    "vote_count.gte": 50,
                    "vote_average.gte": 6.0,
                    **extra,
                }
                date_prefix = (
                    "primary_release_date" if media_type == "movie" else "first_air_date"
                )
                params[f"{date_prefix}.lte"] = today
                params[f"{date_prefix}.gte"] = recent
                for page in range(1, pages + 1):
                    data = self._get(endpoint, {**params, "page": page})
                    results = data.get("results") or []
                    if not results:
                        break
                    for raw in results:
                        item = _normalize_movie(raw, media_type=media_type)
                        language = str(item.get("original_language") or "")
                        # without_original_language TMDb не поддерживает —
                        # аниме отсекаем сами
                        if kind == "cartoons" and language == "ja":
                            continue
                        if kind == "anime" and language != "ja":
                            continue
                        key = (item["media_type"], item["tmdb_id"])
                        if key in seen:
                            continue
                        seen.add(key)
                        collected.append(item)
                    if page >= int(data.get("total_pages") or 1):
                        break
            collected.sort(key=lambda entry: -(entry.get("popularity") or 0))
            return collected

        return cached_call(
            "tmdb",
            make_key("tmdb", "catalog-pool2", kind, pages),
            self.settings.catalog_ttl,
            load,
        )

    def discover(
        self, genre_ids: list[int], limit: int = 40, *, released_only: bool = True
    ) -> list[dict[str, Any]]:
        if self.mock:
            return [_normalize_movie(item) for item in fixtures.discover(genre_ids, limit)]

        def load() -> list[dict[str, Any]]:
            today = date.today().isoformat()
            collected: dict[int, dict[str, Any]] = {}
            # Mix popularity (new hits) with rating (classics) for a diverse pool.
            specs = [("popularity.desc", 150), ("vote_average.desc", 800)]
            for sort_by, min_votes in specs:
                params: dict[str, Any] = {
                    "with_genres": ",".join(str(g) for g in genre_ids),
                    "sort_by": sort_by,
                    "vote_count.gte": min_votes,
                    "vote_average.gte": 6.0,
                    "page": 1,
                }
                if released_only:
                    params["primary_release_date.lte"] = today
                data = self._get("/discover/movie", params)
                for item in data.get("results", []):
                    movie = _normalize_movie(item)
                    collected.setdefault(movie["tmdb_id"], movie)
            return list(collected.values())[:limit]

        return cached_call(
            "tmdb",
            make_key("tmdb", "discover2", sorted(genre_ids), limit, released_only),
            self.settings.tmdb_cache_ttl,
            load,
        )

    def title_bundle(self, tmdb_id: int, media_type: str = "movie") -> dict[str, Any]:
        """One TMDb request for the title page: details+credits+videos+recs."""
        if self.mock:
            fixture = fixtures.find(tmdb_id)
            if fixture is None:
                raise UpstreamError("tmdb", "title not found", status=404)
            credits_data = self.credits(tmdb_id)
            return {
                "movie": _normalize_movie(fixture, media_type=fixture.get("media_type")),
                "cast": credits_data["cast"],
                "crew": credits_data["crew"],
                "keywords": [],
                "recommendations": [
                    _normalize_movie(item) for item in fixtures.similar(tmdb_id, 20)
                ],
                "videos": normalize_trailer_candidates(fixture.get("videos", [])),
            }

        is_tv = media_type == "tv"

        def load() -> dict[str, Any]:
            if is_tv:
                data = self._get(
                    f"/tv/{tmdb_id}",
                    {
                        "append_to_response": (
                            "aggregate_credits,recommendations,similar,videos,keywords"
                        ),
                        "include_video_language": "ru,en",
                    },
                )
            else:
                data = self._get(
                    f"/movie/{tmdb_id}",
                    {
                        "append_to_response": (
                            "release_dates,credits,recommendations,similar,videos,keywords"
                        ),
                        "include_video_language": "ru,en",
                    },
                )
            movie = _normalize_movie(data, media_type="tv" if is_tv else "movie")
            if is_tv:
                movie["digital_release_date"] = None
                credits = data.get("aggregate_credits", {})
                cast = [
                    {
                        "id": member.get("id"),
                        "name": member.get("name"),
                        "character": (member.get("roles") or [{}])[0].get("character"),
                        "profile_path": member.get("profile_path"),
                    }
                    for member in credits.get("cast", [])[:30]
                ]
                crew = [
                    {
                        "id": member.get("id"),
                        "name": member.get("name"),
                        "job": (member.get("jobs") or [{}])[0].get("job"),
                        "profile_path": member.get("profile_path"),
                    }
                    for member in credits.get("crew", [])
                    if (member.get("jobs") or [{}])[0].get("job")
                    in ("Director", "Producer", "Executive Producer")
                ]
                keyword_list = data.get("keywords", {}).get("results", [])
            else:
                movie["digital_release_date"] = _extract_release_dates(
                    data.get("release_dates", {})
                )
                credits = data.get("credits", {})
                cast = [
                    {
                        "id": member.get("id"),
                        "name": member.get("name"),
                        "character": member.get("character"),
                        "profile_path": member.get("profile_path"),
                    }
                    for member in credits.get("cast", [])[:30]
                ]
                crew = [
                    {
                        "id": member.get("id"),
                        "name": member.get("name"),
                        "job": member.get("job"),
                        "profile_path": member.get("profile_path"),
                    }
                    for member in credits.get("crew", [])
                    if member.get("job")
                    in ("Director", "Producer", "Executive Producer")
                ]
                keyword_list = data.get("keywords", {}).get("keywords", [])
            recommendations: list[dict[str, Any]] = []
            seen: set[int] = set()
            for source in (
                data.get("recommendations", {}).get("results", []),
                data.get("similar", {}).get("results", []),
            ):
                for index, item in enumerate(source):
                    normalized = _normalize_movie(
                        item, media_type="tv" if is_tv else None
                    )
                    if normalized["tmdb_id"] in seen:
                        continue
                    normalized["similarity"] = max(0.45, 0.95 - index * 0.03)
                    seen.add(normalized["tmdb_id"])
                    recommendations.append(normalized)
            return {
                "movie": movie,
                "cast": cast,
                "crew": crew,
                "recommendations": recommendations[:20],
                "keywords": keyword_list,
                "videos": normalize_trailer_candidates(
                    data.get("videos", {}).get("results", [])
                ),
            }

        return cached_call(
            "tmdb",
            make_key("tmdb", "title-bundle5", media_type, tmdb_id),
            self.settings.tmdb_meta_ttl,
            load,
        )

    def credits(self, tmdb_id: int) -> dict[str, list[dict[str, Any]]]:
        if self.mock:
            crew = fixtures.crew_for(tmdb_id)
            return {
                "cast": fixtures.cast_for(tmdb_id),
                "crew": [
                    {**member, "job": "Director"} for member in crew["directors"]
                ]
                + [{**member, "job": "Producer"} for member in crew["producers"]],
            }

        def load() -> dict[str, list[dict[str, Any]]]:
            data = self._get(f"/movie/{tmdb_id}/credits")
            cast = [
                {
                    "id": member.get("id"),
                    "name": member.get("name"),
                    "character": member.get("character"),
                    "profile_path": member.get("profile_path"),
                }
                for member in data.get("cast", [])[:12]
            ]
            crew = [
                {
                    "id": member.get("id"),
                    "name": member.get("name"),
                    "job": member.get("job"),
                    "profile_path": member.get("profile_path"),
                }
                for member in data.get("crew", [])
                if member.get("job") in ("Director", "Producer", "Executive Producer")
            ]
            return {"cast": cast, "crew": crew}

        return cached_call(
            "tmdb",
            make_key("tmdb", "credits2", tmdb_id),
            self.settings.tmdb_meta_ttl,
            load,
        )

    def person(self, person_id: int) -> dict[str, Any]:
        if self.mock:
            found = fixtures.find_person(person_id)
            if found is None:
                raise UpstreamError("tmdb", "person not found", status=404)
            return {
                "id": int(person_id),
                "name": found["name"],
                "profile_path": found.get("profile_path"),
                "biography": found.get("biography") or "",
                "birthday": found.get("birthday"),
                "deathday": found.get("deathday"),
                "place_of_birth": found.get("place_of_birth"),
                "also_known_as": list(found.get("also_known_as") or []),
                "imdb_id": found.get("imdb_id"),
                "known_for_department": found.get("known_for_department"),
                "homepage": found.get("homepage"),
                "gender": found.get("gender"),
            }

        def load() -> dict[str, Any]:
            data = self._get(f"/person/{person_id}")
            biography = data.get("biography") or ""
            also_known_as = [
                str(item) for item in (data.get("also_known_as") or []) if item
            ]
            place_of_birth = data.get("place_of_birth") or None
            imdb_id = data.get("imdb_id") or None
            birthday = data.get("birthday") or None
            deathday = data.get("deathday") or None
            # TMDb часто не имеет перевода биографии: в ru-RU поле пустое,
            # хотя в en-US текст есть. Английскую биографию НЕ подставляем:
            # страница должна оставаться русской. Из en-US добираем только
            # факты (даты, место, IMDb, альтернативные имена).
            if not biography:
                try:
                    fallback = self._get(
                        f"/person/{person_id}", {"language": "en-US"}
                    )
                except UpstreamError:
                    fallback = {}
                if not also_known_as:
                    also_known_as = [
                        str(item)
                        for item in (fallback.get("also_known_as") or [])
                        if item
                    ]
                place_of_birth = place_of_birth or fallback.get("place_of_birth")
                imdb_id = imdb_id or fallback.get("imdb_id")
                birthday = birthday or fallback.get("birthday")
                deathday = deathday or fallback.get("deathday")
            return {
                "id": int(data.get("id", person_id)),
                "name": data.get("name") or "",
                "profile_path": data.get("profile_path"),
                "biography": biography,
                "birthday": birthday,
                "deathday": deathday,
                "place_of_birth": place_of_birth,
                "also_known_as": also_known_as,
                "imdb_id": imdb_id,
                "known_for_department": data.get("known_for_department") or None,
                "homepage": data.get("homepage") or None,
                "gender": data.get("gender") if data.get("gender") in (1, 2) else None,
            }

        return cached_call(
            "tmdb",
            # person2: старые записи без биографии не должны переживать
            # обновление нормализации
            make_key("tmdb", "person4", person_id),
            self.settings.tmdb_meta_ttl,
            load,
        )

    def person_external_ids(self, person_id: int) -> dict[str, str]:
        """Официальные ссылки персоны из TMDb (IMDb, Wikidata, соцсети)."""
        if self.mock:
            return {}

        def load() -> dict[str, str]:
            data = self._get(f"/person/{person_id}/external_ids")
            keys = (
                "imdb_id",
                "wikidata_id",
                "facebook_id",
                "instagram_id",
                "twitter_id",
                "tiktok_id",
                "youtube_id",
            )
            return {
                key: str(data[key])
                for key in keys
                if data.get(key)
            }

        return cached_call(
            "tmdb",
            make_key("tmdb", "person-external", person_id),
            self.settings.tmdb_meta_ttl,
            load,
        )

    def person_photo(self, person_id: int) -> str | None:
        """Только путь профиля: для карточек родственников, без биографии."""
        if self.mock:
            return None

        def load() -> str | None:
            data = self._get(f"/person/{person_id}")
            return data.get("profile_path") or None

        return cached_call(
            "tmdb",
            make_key("tmdb", "person-photo", person_id),
            self.settings.tmdb_meta_ttl,
            load,
        )

    def person_images(self, person_id: int) -> list[str]:
        """Пути профилей персоны (для галереи); ограничиваем выдачу."""
        if self.mock:
            return []

        def load() -> list[str]:
            data = self._get(f"/person/{person_id}/images")
            profiles = data.get("profiles") or []
            return [
                str(item["file_path"])
                for item in profiles
                if isinstance(item, dict) and item.get("file_path")
            ][:12]

        return cached_call(
            "tmdb",
            make_key("tmdb", "person-images", person_id),
            self.settings.tmdb_meta_ttl,
            load,
        )

    def person_credits(self, person_id: int) -> list[dict[str, Any]]:
        if self.mock:
            return [
                {
                    "movie": _normalize_movie(item["movie"]),
                    "roles": list(item["roles"]),
                }
                for item in fixtures.person_credits(person_id)
            ]

        def load() -> list[dict[str, Any]]:
            data = self._get(f"/person/{person_id}/movie_credits")
            merged: dict[int, dict[str, Any]] = {}
            for credit in data.get("cast", []):
                movie = _normalize_movie(credit)
                merged.setdefault(
                    movie["tmdb_id"], {"movie": movie, "roles": ["актёр"]}
                )
            for credit in data.get("crew", []):
                job = credit.get("job")
                if job not in ("Director", "Producer", "Executive Producer"):
                    continue
                movie = _normalize_movie(credit)
                role = "режиссёр" if job == "Director" else "продюсер"
                entry = merged.setdefault(
                    movie["tmdb_id"], {"movie": movie, "roles": []}
                )
                if role not in entry["roles"]:
                    entry["roles"].append(role)
            return list(merged.values())

        return cached_call(
            "tmdb",
            make_key("tmdb", "person-credits2", person_id),
            self.settings.tmdb_meta_ttl,
            load,
        )

    def collection(self, collection_id: int) -> dict[str, Any]:
        if self.mock:
            data = fixtures.collection(collection_id)
            return {
                "id": data["id"],
                "name": data["name"],
                "parts": [_normalize_movie(part) for part in data["parts"]],
            }

        def load() -> dict[str, Any]:
            data = self._get(f"/collection/{collection_id}")
            return {
                "id": data.get("id", collection_id),
                "name": data.get("name"),
                "parts": [_normalize_movie(part) for part in data.get("parts", [])],
            }

        return cached_call(
            "tmdb",
            make_key("tmdb", "collection", collection_id),
            self.settings.tmdb_cache_ttl,
            load,
        )

    def universe_movies(
        self, keyword_id: int, limit: int = 40
    ) -> list[dict[str, Any]]:
        """All feature films of a universe keyword, oldest first."""
        if self.mock:
            return []

        def load() -> list[dict[str, Any]]:
            movies: list[dict[str, Any]] = []
            page = 1
            while page <= 3 and len(movies) < limit:
                data = self._get(
                    "/discover/movie",
                    {
                        "with_keywords": keyword_id,
                        "with_runtime.gte": UNIVERSE_MIN_RUNTIME,
                        "sort_by": "primary_release_date.asc",
                        "page": page,
                        "include_adult": "false",
                    },
                )
                movies.extend(
                    _normalize_movie(item) for item in data.get("results", [])
                )
                if page >= int(data.get("total_pages") or 1):
                    break
                page += 1
            return movies[:limit]

        return cached_call(
            "tmdb",
            make_key("tmdb", "universe", keyword_id, limit),
            self.settings.tmdb_cache_ttl,
            load,
        )

    def universe_parts(
        self, universe: Universe, limit: int = 40
    ) -> list[dict[str, Any]]:
        """All feature films of a universe, oldest first."""
        if self.mock:
            return []

        def load() -> list[dict[str, Any]]:
            movies: dict[int, dict[str, Any]] = {}
            if universe.keyword_id is not None:
                for movie in self.universe_movies(universe.keyword_id, limit):
                    movies[int(movie["tmdb_id"])] = movie
            if universe.collection_id is not None:
                for movie in self.collection(universe.collection_id)["parts"]:
                    movies[int(movie["tmdb_id"])] = movie
            for extra_id in universe.extra_ids:
                try:
                    movies[extra_id] = self.details(extra_id)
                except UpstreamError:
                    continue
            ordered = sorted(
                movies.values(), key=lambda item: item.get("release_date") or ""
            )
            return ordered[:limit]

        return cached_call(
            "tmdb",
            make_key("tmdb", "universe2", universe.name, limit),
            self.settings.tmdb_cache_ttl,
            load,
        )

    def trending(self, limit: int = 5, media_type: str = "movie") -> list[dict[str, Any]]:
        if self.mock:
            return [
                _normalize_movie(item)
                for item in fixtures.trending(limit, media_type=media_type)
            ]

        def load() -> list[dict[str, Any]]:
            path = f"/trending/{'tv' if media_type == 'tv' else 'movie'}/week"
            items: list[dict[str, Any]] = []
            seen: set[int] = set()
            page = 1
            while len(items) < limit:
                data = self._get(path, {"page": page})
                results = data.get("results") or []
                for item in results:
                    normalized = _normalize_movie(item, media_type=media_type)
                    tmdb_id = int(normalized.get("tmdb_id") or 0)
                    # TMDb отдаёт один и тот же тайтл на соседних страницах
                    if tmdb_id in seen:
                        continue
                    seen.add(tmdb_id)
                    items.append(normalized)
                total_pages = int(data.get("total_pages") or 1)
                if not results or page >= total_pages:
                    break
                page += 1
            return items[:limit]

        return cached_call(
            "tmdb",
            make_key("tmdb", "trending-week4", media_type, self.settings.tmdb_region, limit),
            self.settings.tmdb_trending_ttl,
            load,
        )

    def season(self, tv_id: int, season_number: int) -> list[dict[str, Any]]:
        """Серии сезона: номер, название и дата выхода."""
        if self.mock:
            return [
                {
                    "number": int(item["episode_number"]),
                    "name": item.get("name"),
                    "air_date": item.get("air_date"),
                    "overview": item.get("overview"),
                }
                for item in fixtures.season_episodes(tv_id, season_number)
            ]

        def load() -> list[dict[str, Any]]:
            data = self._get(f"/tv/{tv_id}/season/{season_number}")
            return [
                {
                    "number": int(item.get("episode_number") or 0),
                    "name": item.get("name"),
                    "air_date": item.get("air_date"),
                    "overview": item.get("overview"),
                }
                for item in data.get("episodes", [])
                if item.get("episode_number")
            ]

        return cached_call(
            "tmdb",
            make_key("tmdb", "season", tv_id, season_number),
            self.settings.tmdb_meta_ttl,
            load,
        )

    def upcoming(
        self,
        media_type: str = "movie",
        limit: int = 12,
        days: int = 180,
        lookback_days: int = 7,
    ) -> list[dict[str, Any]]:
        """Премьеры в окне: `lookback_days` назад и `days` вперёд."""
        if self.mock:
            return [
                _normalize_movie(item)
                for item in fixtures.upcoming(media_type, limit, days, lookback_days)
            ]

        today = date.today()
        start = today - timedelta(days=lookback_days)
        horizon = today + timedelta(days=days)
        field = "first_air_date" if media_type == "tv" else "primary_release_date"
        path = "/discover/tv" if media_type == "tv" else "/discover/movie"

        params: dict[str, Any] = {
            "sort_by": "popularity.desc",
            f"{field}.gte": start.isoformat(),
            f"{field}.lte": horizon.isoformat(),
        }
        if media_type == "movie":
            params["region"] = self.settings.tmdb_region
        else:
            # без фильтра по стране в «популярных премьерах» всплывают
            # региональные сериалы с нулевым рейтингом
            params["with_origin_country"] = "US|GB|RU"

        def load() -> list[dict[str, Any]]:
            data = self._get(path, params)
            items = [
                _normalize_movie(item, media_type=media_type)
                for item in data.get("results", [])
            ]
            # сначала самые популярные (TMDb отсортировал по popularity),
            # затем показываем их по дате выхода
            items = [item for item in items if item.get("release_date")][:limit]
            items.sort(key=lambda item: item["release_date"] or "")
            return items

        return cached_call(
            "tmdb",
            make_key("tmdb", "upcoming", media_type, days, lookback_days, limit),
            self.settings.tmdb_calendar_ttl,
            load,
        )

    def similar(self, tmdb_id: int, limit: int = 30) -> list[dict[str, Any]]:
        if self.mock:
            return [_normalize_movie(item) for item in fixtures.similar(tmdb_id, limit)]

        def load() -> list[dict[str, Any]]:
            merged: list[dict[str, Any]] = []
            for path in (f"/movie/{tmdb_id}/recommendations", f"/movie/{tmdb_id}/similar"):
                try:
                    data = self._get(path)
                except UpstreamError:
                    continue
                for item in data.get("results", []):
                    merged.append(_normalize_movie(item))
            # dedupe, rank by position in merged list
            seen: dict[int, dict[str, Any]] = {}
            for index, item in enumerate(merged):
                if item["tmdb_id"] in seen:
                    continue
                item["similarity"] = max(0.45, 0.95 - index * 0.03)
                seen[item["tmdb_id"]] = item
            return list(seen.values())[:limit]

        return cached_call(
            "tmdb",
            make_key("tmdb", "similar", tmdb_id, limit),
            self.settings.tmdb_cache_ttl,
            load,
        )

    def english_title(self, tmdb_id: int, media_type: str = "movie") -> str | None:
        """Английское название из переводов TMDb (для не-русских/не-английских фильмов)."""
        if self.mock:
            return None
        kind = "tv" if media_type == "tv" else "movie"

        def load() -> str | None:
            data = self._get(f"/{kind}/{int(tmdb_id)}/translations", localize=False)
            for item in data.get("translations") or []:
                if str(item.get("iso_639_1") or "").lower() != "en":
                    continue
                payload = item.get("data") or {}
                value = payload.get("title") or payload.get("name")
                if value:
                    return str(value).strip() or None
            return None

        return cached_call(
            "tmdb",
            make_key("tmdb", "title-en", kind, int(tmdb_id)),
            7 * 86400,
            load,
        )

    def anime_keyword(self, tmdb_id: int, media_type: str = "movie") -> bool:
        """Есть ли у тайтла ключевое слово TMDb «anime» (210024).

        Отдельного жанра «аниме» в TMDb нет, поэтому решение принимается по
        жанру 16 и одному из двух сигналов: язык оригинала `ja` или это слово.
        """
        if self.mock:
            return False
        kind = "tv" if media_type == "tv" else "movie"

        def load() -> bool:
            data = self._get(f"/{kind}/{int(tmdb_id)}/keywords", localize=False)
            items = data.get("keywords") or data.get("results") or []
            return any(int(item.get("id") or 0) == ANIME_KEYWORD_ID for item in items)

        return cached_call(
            "tmdb",
            make_key("tmdb", "anime-keyword", kind, int(tmdb_id)),
            7 * 86400,
            load,
        )

    def collection_name(self, collection_id: int, language: str = "en-US") -> str:
        """Название коллекции на английском: трекеры ищут по нему, не по RU."""
        if self.mock or not collection_id:
            return ""

        def load() -> str:
            data = self._get(
                f"/collection/{int(collection_id)}", {"language": language}
            )
            return str(data.get("name") or "")

        try:
            return cached_call(
                "tmdb",
                make_key("tmdb", "collection-name", int(collection_id), language),
                self.settings.tmdb_meta_ttl,
                load,
            )
        except Exception:
            return ""

    def details(self, tmdb_id: int, media_type: str = "movie") -> dict[str, Any]:
        if self.mock:
            fixture = fixtures.find(tmdb_id)
            if not fixture:
                raise UpstreamError("tmdb", f"title {tmdb_id} not found", status=404)
            return _normalize_movie(fixture, media_type=fixture.get("media_type"))

        if media_type == "tv":
            def load_tv() -> dict[str, Any]:
                data = self._get(f"/tv/{tmdb_id}")
                return _normalize_movie(data, media_type="tv")

            return cached_call(
                "tmdb",
                make_key("tmdb", "details", "tv", tmdb_id),
                self.settings.tmdb_meta_ttl,
                load_tv,
            )

        def load() -> dict[str, Any]:
            data = self._get(f"/movie/{tmdb_id}", {"append_to_response": "release_dates"})
            movie = _normalize_movie(data)
            dates = _extract_release_dates(data.get("release_dates", {}))
            movie["digital_release_date"] = dates
            return movie

        return cached_call(
            "tmdb", make_key("tmdb", "details", tmdb_id), self.settings.tmdb_meta_ttl, load
        )

    def english_title(self, tmdb_id: int, media_type: str = "movie") -> str | None:
        """Английское название: нужно для поиска на трекерах с латиницей."""
        if self.mock:
            fixture = fixtures.find(tmdb_id)
            return str(fixture.get("original_title") or "") if fixture else None
        path = f"/{'tv' if media_type == 'tv' else 'movie'}/{int(tmdb_id)}"

        def load() -> str | None:
            data = self._get(path, {"language": "en-US"}, localize=False)
            value = data.get("title") or data.get("name")
            return str(value) if value else None

        return cached_call(
            "tmdb",
            make_key("tmdb", "english-title", media_type, int(tmdb_id)),
            self.settings.tmdb_meta_ttl,
            load,
        )

    def videos(self, tmdb_id: int, media_type: str = "movie") -> list[dict[str, Any]]:
        if self.mock:
            fixture = fixtures.find(tmdb_id)
            return normalize_trailer_candidates((fixture or {}).get("videos", []))

        def load() -> list[dict[str, Any]]:
            # TMDb returns only en by default. Ask for ru + en explicitly:
            # official ru trailers are rare, unofficial ru dubs are common.
            endpoint = "/movie" if media_type == "movie" else "/tv"
            data = self._get(
                f"{endpoint}/{tmdb_id}/videos",
                {"include_video_language": "ru,en"},
                localize=False,
            )
            return normalize_trailer_candidates(data.get("results", []))

        return cached_call(
            "tmdb",
            make_key("tmdb", "videos", "videos3", media_type, tmdb_id),
            self.settings.tmdb_videos_ttl,
            load,
        )

    def external_ids(
        self, tmdb_id: int, media_type: str = "movie"
    ) -> dict[str, Any]:
        """TMDb -> TVDB/IMDB ids. Needed because Sonarr speaks TVDB."""
        if self.mock:
            return {}
        endpoint = "/movie" if media_type == "movie" else "/tv"

        def load() -> dict[str, Any]:
            return self._get(f"{endpoint}/{tmdb_id}/external_ids")

        return cached_call(
            "tmdb",
            make_key("tmdb", "external-ids", media_type, tmdb_id),
            self.settings.tmdb_cache_ttl,
            load,
        )

    def find_by_external(self, external_id: str, source: str = "imdb_id") -> dict[str, Any]:
        """Найти фильм по IMDb id (Radarr иногда присылает только его)."""
        if self.mock or not external_id:
            return {}

        def load() -> dict[str, Any]:
            return self._get(
                f"/find/{external_id}", {"external_source": source}, localize=False
            )

        return cached_call(
            "tmdb",
            make_key("tmdb", "find", source, external_id),
            self.settings.tmdb_cache_ttl,
            load,
        )

    def poster(self, tmdb_id: int, poster_path: str | None) -> str | None:
        return poster_url(tmdb_id, poster_path)

    def image(self, path: str | None, size: str = "w500") -> str | None:
        return image_url(path, size)


def _extract_release_dates(payload: dict[str, Any]) -> str | None:
    results = payload.get("results") or []
    preferred = [r for r in results if r.get("iso_3166_1") in ("RU", "US")] or results
    candidates: list[str] = []
    for entry in preferred:
        for release in entry.get("release_dates", []):
            if release.get("type") in (3, 4, 5) and release.get("release_date"):
                candidates.append(release["release_date"][:10])
    if not candidates:
        return None
    return min(candidates)


def tmdb() -> TMDbClient:
    return TMDbClient()
