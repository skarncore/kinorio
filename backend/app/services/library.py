from __future__ import annotations

import logging
import re
import threading
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import date, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..cache import cache, make_key
from ..config import get_settings
from ..http import UpstreamError
from ..models import MediaRequest, Title
from ..quality import library_matches_profile
from ..rating import weighted_rating
from ..schemas import (
    Card,
    CastMember,
    CollectionOut,
    PersonExtras,
    PersonFilmography,
    PersonOut,
    PersonPage,
    SearchResponse,
    TitleDetail,
    TrailerCandidate,
    UniverseOut,
)
from ..status import decide_status
from ..utils import utcnow
from . import previews
from .base import cached_call, image_url, poster_url, poster_url_small
from .genres import for_ids as genres_for_ids
from .jellyfin import jellyfin, library_item
from .radarr import radarr
from .release_checks import cached_check, ensure_check_async
from .tmdb import TV_TO_MOVIE_GENRE, TMDbClient, release_status_for, tmdb, universe_for
from .wikipedia import biography as wikipedia_biography
from .wikidata import person_extras as wikidata_person_extras

log = logging.getLogger(__name__)

# сколько секунд поиск готов ждать детали TMDb ради рейтингов
SEARCH_ENRICH_BUDGET = 2.5

# Метаданные TMDb за сутки не меняются заметно, а поиск иначе перезаписывает
# каждую карточку выдачи. Свежие записи не трогаем; страница тайтла обновляет
# их принудительно (force=True).
TITLE_REFRESH_TTL = timedelta(hours=24)


def _is_fresh(title: Title) -> bool:
    if not title.updated_at or not title.poster_path or title.overview is None:
        return False
    return utcnow() - title.updated_at < TITLE_REFRESH_TTL


def _localized_title(movie: dict[str, Any]) -> tuple[str, str | None]:
    """Название для показа и поиска: ru → en → оригинал.

    TMDb с языком ru-RU отдаёт русское название, если перевод есть. Если
    его нет и оригинал не на кириллице (японский, тамильский, индонезийский),
    берём английское из /translations — по нему индексаторы находят релиз.
    """
    value = movie.get("title") or ""
    original = movie.get("original_title")
    language = (movie.get("original_language") or "").lower()
    if (
        value
        and language
        and language not in ("ru", "en")
        and not re.search(r"[А-Яа-яЁё]", value)
    ):
        english = tmdb().english_title(
            movie["tmdb_id"], movie.get("media_type", "movie")
        )
        if english:
            return english, original or value
    return value, original


def _anime_flag(movie: dict[str, Any]) -> bool:
    """Аниме = жанр 16 и (язык оригинала `ja` или ключевое слово `anime`)."""
    genre_ids = {int(g) for g in (movie.get("genre_ids") or [])}
    if 16 not in genre_ids:
        return False
    if str(movie.get("original_language") or "").lower() == "ja":
        return True
    try:
        from .tmdb import tmdb

        return bool(
            tmdb().anime_keyword(
                int(movie["tmdb_id"]), str(movie.get("media_type") or "movie")
            )
        )
    except Exception:
        return False


def sync_title(db: Session, movie: dict[str, Any], *, force: bool = False) -> Title:
    """Upsert TMDb metadata into the local titles table.

    Свежую запись не перезаписываем: выдача поиска иначе делает лишние
    записи в SQLite на каждую карточку. force=True нужен там, где метаданные
    обновляются осознанно (страница тайтла).
    """
    existing = db.scalar(
        select(Title).where(
            Title.tmdb_id == movie["tmdb_id"], Title.media_type == movie.get("media_type", "movie")
        )
    )
    if existing is not None and not force and _is_fresh(existing):
        return existing
    genre_ids = movie.get("genre_ids") or []
    title_value, original_value = _localized_title(movie)
    payload = {
        "title": title_value,
        "original_title": original_value,
        "year": movie.get("year"),
        "overview": movie.get("overview"),
        "poster_path": movie.get("poster_path"),
        "genres_json": [{"id": int(g)} for g in genre_ids],
        # пустая строка вместо NULL: «уже считали», TMDb язык не дал
        "original_language": str(movie.get("original_language") or "").lower(),
        "is_anime": _anime_flag(movie),
        "runtime": movie.get("runtime"),
        "release_date": movie.get("release_date"),
        "digital_release_date": movie.get("digital_release_date"),
        "vote_average": float(movie.get("vote_average") or 0.0),
        "popularity": float(movie.get("popularity") or 0.0),
        "collection_id": movie.get("collection_id"),
        "collection_name": movie.get("collection_name"),
        "updated_at": utcnow(),
    }
    if existing is None:
        candidate = Title(
            tmdb_id=movie["tmdb_id"],
            media_type=movie.get("media_type", "movie"),
            **payload,
        )
        try:
            # savepoint: два параллельных поиска могут вставить один и тот же
            # тайтл; проигравший откатывает только вставку, а не весь поиск
            with db.begin_nested():
                db.add(candidate)
                db.flush()
        except IntegrityError:
            existing = db.scalar(
                select(Title).where(
                    Title.tmdb_id == movie["tmdb_id"],
                    Title.media_type == movie.get("media_type", "movie"),
                )
            )
            if existing is None:
                raise
            for key, value in payload.items():
                setattr(existing, key, value)
        else:
            existing = candidate
    else:
        for key, value in payload.items():
            setattr(existing, key, value)
    return existing


def title_to_movie(title: Title) -> dict[str, Any]:
    return {
        "tmdb_id": title.tmdb_id,
        "media_type": title.media_type,
        "title": title.title,
        "original_title": title.original_title,
        "year": title.year,
        "overview": title.overview,
        "poster_path": title.poster_path,
        "genre_ids": [int(g.get("id")) for g in (title.genres_json or [])],
        "runtime": title.runtime,
        "release_date": title.release_date,
        "digital_release_date": title.digital_release_date,
        "vote_average": title.vote_average,
        "popularity": title.popularity,
        "collection_id": title.collection_id,
        "collection_name": title.collection_name,
    }


def active_request_state(db: Session, title_id: str) -> str | None:
    row = db.scalar(
        select(MediaRequest)
        .where(MediaRequest.title_id == title_id)
        .order_by(MediaRequest.created_at.desc())
        .limit(1)
    )
    if row is None:
        return None
    return row.status


def build_card(
    db: Session,
    title: Title,
    *,
    quality_profile: str,
    library: dict[int, dict[str, Any]] | None = None,
    request_state: str | None = None,
    reason: str = "",
    preflight: str = "not_checked",
    warning: str | None = None,
    source: str = "tmdb",
    include_trailers: bool = False,
    score: float | None = None,
    client: TMDbClient | None = None,
) -> Card:
    client = client or tmdb()
    library = library or {}
    lib = library_item(library, title.tmdb_id, title.media_type)
    in_library = lib is not None
    quality_ok = None
    jellyfin_url = None
    if lib:
        quality_ok = library_matches_profile(
            lib.get("resolution") or lib.get("height"),
            quality_profile,
            bool(lib.get("hdr")),
        )
        jellyfin_url = jellyfin().deep_link(lib.get("item_id")) if lib.get("item_id") else None

    release_status = release_status_for(title_to_movie(title))
    decision = decide_status(
        in_library=in_library,
        library_quality_ok=quality_ok,
        request_state=request_state if request_state is not None else active_request_state(db, title.id),
        release_status=release_status,
        preflight=preflight,
        released_only=True,
    )

    trailers: list[TrailerCandidate] = []
    if include_trailers:
        try:
            trailers = [TrailerCandidate(**c) for c in client.videos(title.tmdb_id)]
        except Exception:
            trailers = []

    return Card(
        title_id=title.id,
        tmdb_id=title.tmdb_id,
        title=title.title,
        original_title=title.original_title,
        media_type=title.media_type,
        year=title.year,
        poster_url=client.poster(title.tmdb_id, title.poster_path),
        overview=title.overview,
        reason=reason,
        in_library=in_library,
        library_quality=lib.get("quality") if lib else None,
        audio_tracks=lib.get("audio_tracks", []) if lib else [],
        quality_matches_profile=quality_ok,
        release_status=release_status,
        request_state=request_state if request_state is not None else active_request_state(db, title.id),
        status=decision.status,  # type: ignore[arg-type]
        action=decision.action,  # type: ignore[arg-type]
        warning=warning or decision.warning,
        source=source,
        jellyfin_url=jellyfin_url,
        jellyfin_item_id=lib.get("item_id") if lib else None,
        score=score,
        rating=round(title.vote_average, 1) if (title.vote_average or 0) > 0 else None,
        genre_names=genres_for_ids([g.get("id") for g in (title.genres_json or [])]),
        trailer_candidates=trailers,
    )


def search(
    db: Session,
    query: str,
    *,
    scope: str = "all",
    limit: int = 20,
    quality_profile: str = "1080p_ru",
    page: int = 1,
    enrich: bool = False,
) -> SearchResponse:
    """Global search: independent of recommendation sessions (FR-0)."""
    query = query.strip()
    if len(query) < 2:
        return SearchResponse(query=query, scope=scope, results=[])

    jf = jellyfin()
    library = jf.library()
    warnings: list[str] = []
    degraded = False

    library_hits: list[dict[str, Any]] = []
    if page == 1:
        try:
            library_hits = jf.search(query, limit)
        except Exception:
            degraded = True
            warnings.append("Jellyfin недоступен — поиск по медиатеке ограничен")

    external_hits: list[dict[str, Any]] = []
    total_pages = 1
    total_results = len(library_hits)
    if scope == "all":
        try:
            external = tmdb().search_page(query, limit, page, expand=enrich)
            external_hits = external["results"]
            total_pages = int(external["total_pages"])
            total_results = int(external["total_results"])
        except Exception:
            degraded = True
            warnings.append("TMDb недоступен — показаны только результаты медиатеки")

    ordered = library_hits + external_hits
    seen: set[tuple[str, int]] = set()
    results: list[Card] = []
    candidates: list[dict[str, Any]] = []
    for hit in ordered:
        media_type = str(hit.get("media_type") or "movie")
        key = (media_type, int(hit["tmdb_id"]))
        if key in seen:
            continue
        seen.add(key)
        candidates.append(hit)
        if len(candidates) >= limit:
            break

    # Jellyfin не отдаёт рейтинг TMDb — дозапрашиваем детали. Делаем это
    # параллельно: последовательные запросы на 20 карточек растягивали
    # поиск на десятки секунд.
    missing = [hit for hit in candidates if not hit.get("vote_average")]

    def _enrich(hit: dict[str, Any]) -> dict[str, Any]:
        try:
            return tmdb().details(
                int(hit["tmdb_id"]),
                media_type=str(hit.get("media_type") or "movie"),
            )
        except Exception:
            return hit

    filled: dict[tuple[str, int], dict[str, Any]] = {}
    if missing and enrich:
        # Ждём детали не дольше пары секунд: при медленном TMDb поиск
        # должен вернуться без рейтингов, а не висеть минуту.
        pool = ThreadPoolExecutor(max_workers=8)
        futures = {pool.submit(_enrich, hit): hit for hit in missing}
        done, _pending = wait(futures, timeout=SEARCH_ENRICH_BUDGET)
        for future in done:
            hit = futures[future]
            try:
                detail = future.result()
            except Exception:
                continue
            key = (str(hit.get("media_type") or "movie"), int(hit["tmdb_id"]))
            filled[key] = detail
        # оставшиеся запросы доигрывают фоном — их результат попадёт в кэш
        pool.shutdown(wait=False)

    # Первая фаза: метаданные и одна запись в БД на весь поиск.
    # Раньше здесь был commit на каждую карточку — на HDD это N синхронизаций.
    planned: list[dict[str, Any]] = []
    for original in candidates:
        media_type = str(original.get("media_type") or "movie")
        key = (media_type, int(original["tmdb_id"]))
        hit = filled.get(key, original)
        if not hit.get("vote_average"):
            # Быстрая фаза не ждёт details: хит Jellyfin без рейтинга не
            # должен затирать уже сохранённые метаданные тайтла.
            existing = db.scalar(
                select(Title).where(
                    Title.tmdb_id == int(hit["tmdb_id"]),
                    Title.media_type == media_type,
                )
            )
            if existing is None:
                sync_title(db, hit)
        else:
            sync_title(db, hit)
        in_library = library_item(library, hit["tmdb_id"], media_type) is not None
        if in_library:
            preflight = "ok"
            source = "library"
        else:
            status = release_status_for(hit)
            preflight = "ok" if status == "released" else "not_checked"
            source = "tmdb"
        planned.append(
            {
                "tmdb_id": int(hit["tmdb_id"]),
                "media_type": media_type,
                "in_library": in_library,
                "preflight": preflight,
                "source": source,
            }
        )
        if len(planned) >= limit:
            break

    if planned:
        db.commit()  # release SQLite write lock before network/card building
        # после коммита объекты истекли — забираем все одним запросом
        ids = [item["tmdb_id"] for item in planned]
        rows = db.scalars(select(Title).where(Title.tmdb_id.in_(ids))).all()
        by_key = {(row.media_type, row.tmdb_id): row for row in rows}
        for item in planned:
            title = by_key.get((item["media_type"], item["tmdb_id"]))
            if title is None:
                continue
            results.append(
                build_card(
                    db,
                    title,
                    quality_profile=quality_profile,
                    library=library,
                    preflight=item["preflight"],
                    reason="",
                    source=item["source"],
                    include_trailers=False,
                )
            )

    return SearchResponse(
        query=query,
        scope=scope,
        results=results,
        degraded=degraded,
        warning="; ".join(warnings) if warnings else None,
        page=page,
        total_pages=total_pages,
        total_results=total_results,
        has_more=scope == "all" and page < total_pages,
    )


def trailers_for(
    db: Session, tmdb_id: int, media_type: str = "movie"
) -> list[TrailerCandidate]:
    title = db.scalar(
        select(Title).where(Title.tmdb_id == tmdb_id, Title.media_type == media_type)
    )
    if title is None:
        movie = tmdb().details(tmdb_id, media_type=media_type)
        title = sync_title(db, movie)
        db.commit()
    return [TrailerCandidate(**item) for item in tmdb().videos(tmdb_id, media_type)]


def _summary_card(
    db: Session,
    movie: dict[str, Any],
    library: dict[int, dict[str, Any]],
    quality_profile: str = "1080p_ru",
    reason: str = "",
    *,
    commit: bool = True,
) -> Card:
    title = sync_title(db, movie)
    # короткая транзакция: не держим блокировку записи во время сетевых вызовов.
    # В списках (фильмография) commit=False и один общий коммит на пачку:
    # каждый коммит в Postgres — это fsync WAL, на NAS ~110 мс на карточку.
    if commit:
        db.commit()
    release = release_status_for(movie)
    return build_card(
        db,
        title,
        quality_profile=quality_profile,
        library=library,
        preflight="ok" if release == "released" else "not_checked",
        include_trailers=False,
        reason=reason,
        source="library"
        if library_item(library, title.tmdb_id, title.media_type)
        else "tmdb",
    )


def _apply_cached_check(
    media_type: str, tmdb_id: int, payload: dict[str, Any]
) -> None:
    """Открыли карточку — применить готовый кэш preflight к заявке."""
    try:
        from . import auto_search

        auto_search.consider(
            media_type=media_type,
            tmdb_id=tmdb_id,
            release_title=str(payload.get("title") or ""),
            releases=payload.get("releases") or [],
        )
    except Exception:
        log.warning("auto search from cached check failed", exc_info=True)


def title_detail(
    db: Session,
    tmdb_id: int,
    quality_profile: str = "1080p_ru",
    media_type: str = "movie",
) -> TitleDetail:
    """Full card for the title page opened from search."""
    title = db.scalar(
        select(Title).where(Title.tmdb_id == tmdb_id, Title.media_type == media_type)
    )
    bundle: dict[str, Any] | None = None
    warning: str | None = None
    try:
        bundle = tmdb().title_bundle(tmdb_id, media_type=media_type)
    except UpstreamError:
        if title is None:
            raise
        warning = "TMDb недоступен — показаны сохранённые данные"
        # Best effort: reuse previously cached details/credits/collection.
        try:
            title = sync_title(
                db, tmdb().details(tmdb_id, media_type=media_type), force=True
            )
        except UpstreamError:
            pass
    if bundle is not None:
        # страницу открыли осознанно — обновляем метаданные, даже если поиск
        # только что положил их в кэш
        title = sync_title(db, bundle["movie"], force=True)
    db.commit()  # don't hold a SQLite write transaction during TMDb calls

    try:
        library = jellyfin().library()
    except UpstreamError:
        library = {}
    release = release_status_for(title_to_movie(title))
    card = build_card(
        db,
        title,
        quality_profile=quality_profile,
        library=library,
        preflight="ok" if release == "released" else "not_checked",
        include_trailers=False,
        warning=warning,
        source="library"
        if library_item(library, title.tmdb_id, title.media_type)
        else "tmdb",
    )

    # результат берём из суточного кэша; если записи нет — запускаем
    # фоновую проверку, чтобы бейдж на главной заполнился
    release_check = None
    if release == "released" and not card.in_library:
        release_check = cached_check(card.media_type, card.tmdb_id)
        if release_check is not None:
            if release_check.get("state") in ("ok", "quality_unknown") and release_check.get(
                "title"
            ):
                threading.Thread(
                    target=_apply_cached_check,
                    args=(card.media_type, card.tmdb_id, release_check),
                    daemon=True,
                    name=f"auto-search-{card.tmdb_id}",
                ).start()
        if release_check is None:
            ensure_check_async(
                media_type=card.media_type,
                tmdb_id=card.tmdb_id,
                title=card.title,
                year=card.year,
                original_title=card.original_title,
                in_library=card.in_library,
                quality_profile=quality_profile,
            )

    # Radarr не ищет релиз, пока фильм идёт в прокате: вместо «Запросить»
    # честнее предложить «Напомнить» и сказать, чего ждём
    availability = None
    if card.media_type == "movie" and not card.in_library:
        try:
            info = radarr().movie_info(card.tmdb_id)
        except Exception:
            info = None
        if info and not info.get("hasFile"):
            radarr_status = str(info.get("status") or "").lower()
            if radarr_status in ("incinemas", "announced", "tba"):
                availability = (
                    "in_cinemas" if radarr_status == "incinemas" else radarr_status
                )
                if card.action == "request":
                    card.status = "upcoming"
                    card.action = "remind"
                    if not card.warning:
                        card.warning = (
                            "Фильм идёт в прокате — цифровой релиз ещё не вышел, "
                            "поэтому загрузка начнётся позже"
                            if availability == "in_cinemas"
                            else "Дата релиза ещё не объявлена — загрузка начнётся позже"
                        )

    if bundle is not None:
        card.trailer_candidates = [
            TrailerCandidate(**item) for item in bundle["videos"]
        ]
        cast_members = bundle["cast"]
        crew = bundle["crew"]
        recommendation_source = bundle["recommendations"]
    else:
        try:
            credits_data = tmdb().credits(tmdb_id)
            cast_members = credits_data["cast"]
            crew = credits_data["crew"]
        except UpstreamError:
            cast_members = []
            crew = []
        try:
            recommendation_source = tmdb().similar(tmdb_id, 12)
        except UpstreamError:
            recommendation_source = []
        try:
            card.trailer_candidates = [
                TrailerCandidate(**item) for item in tmdb().videos(tmdb_id)
            ]
        except UpstreamError:
            pass

    names: dict[int, str] = {}
    try:
        names = {int(genre["id"]): genre["name"] for genre in tmdb().genres()}
    except Exception:
        pass
    genres = []
    for genre in title.genres_json or []:
        genre_id = int(genre.get("id"))
        # у сериалов свои id жанров: 10765 — «фантастика», а не число
        lookup_id = TV_TO_MOVIE_GENRE.get(genre_id, genre_id) if media_type == "tv" else genre_id
        genres.append({"id": genre_id, "name": names.get(lookup_id, str(genre_id))})

    cast = [
        CastMember(
            id=member.get("id"),
            name=member.get("name") or "",
            character=member.get("character"),
            profile_url=image_url(member.get("profile_path"), "w185"),
        )
        for member in cast_members
        if member.get("name")
    ]

    directors = _people_from_crew(crew, {"Director"})
    producers = _people_from_crew(crew, {"Producer", "Executive Producer"})

    collection_out = None
    collection_ids: set[int] = set()
    if title.collection_id:
        try:
            collection_data = tmdb().collection(title.collection_id)
        except UpstreamError:
            collection_data = None
            card.warning = card.warning or "TMDb недоступен — коллекция не загружена"
        if collection_data:
            collection_name = (
                collection_data.get("name") or title.collection_name or "Серия"
            )
            parts: list[Card] = []
            for part in collection_data.get("parts", []):
                part_id = int(part["tmdb_id"])
                if part_id == tmdb_id:
                    continue
                collection_ids.add(part_id)
                parts.append(
                    _summary_card(
                        db,
                        part,
                        library,
                        quality_profile,
                        reason=f"из серии «{collection_name}»",
                    )
                )
            if parts:
                collection_out = CollectionOut(
                    id=int(title.collection_id), name=collection_name, parts=parts
                )

    universe_out = None
    universe_ids: set[int] = set()
    universe = universe_for(
        title.collection_id, bundle.get("keywords", []) if bundle else []
    )
    if universe is not None:
        try:
            universe_movies = tmdb().universe_parts(universe)
        except UpstreamError:
            universe_movies = []
        parts = []
        for movie in universe_movies:
            if int(movie["tmdb_id"]) == tmdb_id:
                continue
            universe_ids.add(int(movie["tmdb_id"]))
            parts.append(
                _summary_card(
                    db,
                    movie,
                    library,
                    quality_profile,
                    reason=f"из вселенной «{universe.name}»",
                )
            )
        if parts:
            universe_out = UniverseOut(
                id=universe.keyword_id or universe.collection_id or 0,
                name=universe.name,
                parts=parts,
            )

    recommendations: list[Card] = []
    for movie in recommendation_source:
        candidate_id = int(movie["tmdb_id"])
        if candidate_id == tmdb_id or candidate_id in collection_ids:
            continue
        if candidate_id in universe_ids:
            continue
        recommendations.append(
            _summary_card(
                db,
                movie,
                library,
                quality_profile,
                reason=f"похоже на «{title.title}»",
            )
        )
        if len(recommendations) >= 8:
            break

    tv_meta = (bundle or {}).get("movie") or {}
    next_episode = tv_meta.get("next_episode_to_air") or {}
    next_label = None
    if next_episode.get("season_number") and next_episode.get("episode_number"):
        next_label = (
            f"S{int(next_episode['season_number'])}E{int(next_episode['episode_number'])}"
        )

    db.commit()
    card.preview_url = (
        previews.ready_url(db, card.tmdb_id, card.media_type)
        if card.in_library
        else None
    )
    return TitleDetail(
        **card.model_dump(exclude={"genre_names"}),
        runtime=title.runtime,
        genres=genres,
        cast=cast,
        directors=directors,
        producers=producers,
        collection=collection_out,
        universe=universe_out,
        recommendations=recommendations,
        release=release_check,
        availability=availability,
        seasons=int(tv_meta.get("number_of_seasons") or 0) or None,
        episodes=int(tv_meta.get("number_of_episodes") or 0) or None,
        last_air_date=tv_meta.get("last_air_date"),
        next_air_date=next_episode.get("air_date"),
        next_episode_label=next_label,
        tv_status=tv_meta.get("tv_status"),
        seasons_detail=[
            {
                "number": season["number"],
                "name": season.get("name"),
                "episodes": season.get("episodes"),
                "air_date": season.get("air_date"),
            }
            for season in tv_meta.get("seasons_info") or []
            if season.get("number") is not None
        ],
    )


def _people_from_crew(
    crew: list[dict[str, Any]], jobs: set[str]
) -> list[PersonOut]:
    people: list[PersonOut] = []
    seen: set[int] = set()
    for member in crew:
        if member.get("job") not in jobs:
            continue
        person_id = member.get("id")
        if not person_id or int(person_id) in seen or not member.get("name"):
            continue
        seen.add(int(person_id))
        people.append(
            PersonOut(
                id=int(person_id),
                name=member["name"],
                profile_url=image_url(member.get("profile_path"), "w185"),
            )
        )
        if len(people) >= 6:
            break
    return people


SPECIAL_FILMOGRAPHY_GENRES = {99, 10402}  # документальное кино, музыка/мюзиклы


def _filmography_key(entry: dict[str, Any]) -> tuple:
    """Документалки и мюзиклы — в конец, остальные по рейтингу."""
    movie = entry.get("movie") or {}
    genres = set(movie.get("genre_ids") or [])
    special = 0 if genres & SPECIAL_FILMOGRAPHY_GENRES else 1
    return (
        special,
        weighted_rating(
            movie.get("vote_average"),
            movie.get("vote_count"),
            media_type=str(movie.get("media_type") or "movie"),
        ),
        movie.get("popularity") or 0,
        movie.get("release_date") or "",
    )


# Собранная страница персоны: карточки пересобираются на каждый запрос,
# а возврат из фильма в фильмографию не должен ждать TMDb и медиатеку.
PERSON_PAGE_TTL = 900


def _relation_photos(
    client: TMDbClient, relations: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Добавить фото к карточкам родственников, у кого есть TMDb ID.

    Профиль тянем отдельным лёгким запросом (без биографии), кэш 7 дней;
    один запрос на человека, параллельно. Ошибка TMDb не ломает страницу.
    """
    ids = {
        int(item["tmdb_id"])
        for item in relations
        if item.get("tmdb_id")
    }
    if not ids:
        return relations
    paths: dict[int, str | None] = {}
    with ThreadPoolExecutor(max_workers=6) as pool:
        futures = {pool.submit(client.person_photo, pid): pid for pid in ids}
        wait(futures)
        for future, pid in futures.items():
            try:
                paths[pid] = future.result()
            except Exception:
                paths[pid] = None
    result: list[dict[str, Any]] = []
    for item in relations:
        entry = dict(item)
        pid = entry.get("tmdb_id")
        entry["photo_url"] = image_url(
            paths.get(int(pid)) if pid else None, "w185"
        )
        result.append(entry)
    return result


PERSON_HEAD_TTL = 6 * 3600


def person_head(person_id: int) -> PersonOut:
    """Шапка персоны: только TMDb, три запроса параллельно.

    Wikidata и Wikipedia сюда не входят — они медленные и живут в
    `person_extras`, чтобы страница открывалась сразу.
    """
    cache_key = make_key("person", "head1", int(person_id))
    cached = cache.get(cache_key)
    if isinstance(cached, dict):
        try:
            return PersonOut.model_validate(cached)
        except Exception:
            log.debug("person head cache is stale for %s", person_id, exc_info=True)

    client = tmdb()
    with ThreadPoolExecutor(max_workers=3) as pool:
        person_future = pool.submit(client.person, person_id)
        external_future = pool.submit(client.person_external_ids, person_id)
        images_future = pool.submit(client.person_images, person_id)

        try:
            data = person_future.result()
        except UpstreamError:
            # редкий обрыв TLS при параллельном запросе: повторяем по одному
            log.debug("person head person call failed", exc_info=True)
            data = client.person(person_id)
        try:
            external_ids = external_future.result()
        except UpstreamError:
            log.debug("person head external_ids failed", exc_info=True)
            try:
                external_ids = client.person_external_ids(person_id)
            except UpstreamError:
                external_ids = {}
        try:
            paths = images_future.result()
        except UpstreamError:
            log.debug("person head images failed", exc_info=True)
            try:
                paths = client.person_images(person_id)
            except UpstreamError:
                paths = []
        images = [url for path in paths[:6] if (url := image_url(path, "w780"))]

    result = PersonOut(
        id=int(data["id"]),
        name=data.get("name") or "",
        profile_url=image_url(data.get("profile_path"), "w780"),
        biography=str(data.get("biography") or ""),
        biography_url=None,
        birthday=data.get("birthday") or None,
        deathday=data.get("deathday") or None,
        place_of_birth=data.get("place_of_birth") or None,
        also_known_as=[
            str(item) for item in (data.get("also_known_as") or []) if item
        ],
        imdb_id=data.get("imdb_id") or None,
        known_for_department=data.get("known_for_department") or None,
        homepage=data.get("homepage") or None,
        gender=data.get("gender") if data.get("gender") in (1, 2) else None,
        external_ids=external_ids,
        images=images,
    )
    try:
        cache.set(
            "person", cache_key, result.model_dump(mode="json"), PERSON_HEAD_TTL
        )
    except Exception:
        log.debug("person head cache write failed", exc_info=True)
    return result


def person_filmography(
    db: Session, person_id: int, page: int = 1, limit: int = 24
) -> PersonFilmography:
    """Карточки фильмографии: отдельный запрос после шапки."""
    cache_key = make_key("person", "films1", int(person_id), int(page), int(limit))
    cached = cache.get(cache_key)
    if isinstance(cached, dict):
        try:
            return PersonFilmography.model_validate(cached)
        except Exception:
            log.debug(
                "person filmography cache is stale for %s", person_id, exc_info=True
            )

    client = tmdb()
    credits = client.person_credits(person_id)
    if not credits:
        # пустая фильмография бывает и у реальной персоны, но неизвестный id
        # должен давать 404, а не пустую страницу; шапка обычно уже в кэше
        person_head(person_id)
    credits.sort(key=_filmography_key, reverse=True)
    total = len(credits)
    start = max(0, (page - 1) * limit)
    end = start + limit
    library = jellyfin().library()
    items = [
        _summary_card(
            db,
            entry["movie"],
            library,
            reason=", ".join(entry["roles"]),
            commit=False,
        )
        for entry in credits[start:end]
    ]
    known_for = []
    if page == 1:
        today = date.today().isoformat()
        released = [
            entry
            for entry in credits
            if (entry["movie"].get("release_date") or "")
            and str(entry["movie"].get("release_date")) <= today
        ]
        known_for = [
            _summary_card(
                db,
                entry["movie"],
                library,
                reason=", ".join(entry["roles"]),
                commit=False,
            )
            for entry in (released or credits)[:4]
        ]
    # один коммит на всю страницу: карточки создают записи в titles, и
    # отдельный коммит на каждую — это fsync WAL в Postgres, до ~3 с на 28 карточек
    db.commit()
    result = PersonFilmography(
        items=items,
        known_for=known_for,
        page=page,
        limit=limit,
        total=total,
        has_more=end < total,
    )
    try:
        cache.set(
            "person",
            cache_key,
            result.model_dump(mode="json"),
            PERSON_PAGE_TTL,
        )
    except Exception:
        log.debug("person filmography cache write failed", exc_info=True)
    return result


def person_extras(person_id: int) -> PersonExtras:
    """Медленные данные: Wikidata (семья, награды) и Wikipedia-биография.

    Запрашивается отдельно, уже после шапки: если Wikidata отвечает
    медленно или лимитирует (429), страница всё равно остаётся рабочей.
    """
    head = person_head(person_id)
    wikidata_id = head.external_ids.get("wikidata_id")
    relations: list[dict[str, Any]] = []
    awards: list[dict[str, Any]] = []
    if get_settings().person_wikidata_enabled and wikidata_id:
        data = wikidata_person_extras(wikidata_id)
        relations = list(data.get("relations") or [])
        awards = [
            item for item in (data.get("awards") or []) if isinstance(item, dict)
        ]
        if relations:
            relations = _relation_photos(tmdb(), relations)
    biography = ""
    biography_url: str | None = None
    # TMDb не всегда имеет русский текст: добираем вступление из ru.wikipedia
    # по Wikidata sitelink. Только когда биография TMDb пустая.
    if not head.biography.strip() and wikidata_id:
        wiki = wikipedia_biography(str(wikidata_id))
        text = str(wiki.get("text") or "").strip()
        if text:
            biography = text
            biography_url = wiki.get("url")
    return PersonExtras(
        biography=biography,
        biography_url=biography_url,
        relations=relations,
        awards=awards,
    )


def person_page(
    db: Session, person_id: int, page: int = 1, limit: int = 24
) -> PersonPage:
    """Сборка всех трёх частей: для старых клиентов и телевизора."""
    cache_key = make_key("person", "page9", int(person_id), int(page), int(limit))
    cached = cache.get(cache_key)
    if isinstance(cached, dict):
        try:
            return PersonPage.model_validate(cached)
        except Exception:
            log.debug("person page cache is stale for %s", person_id, exc_info=True)

    head = person_head(person_id)
    films = person_filmography(db, person_id, page, limit)
    extras = person_extras(person_id)
    result = PersonPage(
        person=head.model_copy(
            update={
                "biography": head.biography or extras.biography,
                "biography_url": head.biography_url or extras.biography_url,
                "relations": extras.relations,
                "awards": extras.awards,
            }
        ),
        items=films.items,
        known_for=films.known_for,
        page=films.page,
        limit=films.limit,
        total=films.total,
        has_more=films.has_more,
    )
    try:
        cache.set(
            "person", cache_key, result.model_dump(mode="json"), PERSON_PAGE_TTL
        )
    except Exception:
        log.debug("person page cache write failed", exc_info=True)
    return result


def trending_titles(media_type: str = "movie", limit: int = 20) -> list[dict[str, Any]]:
    """Недельные тренды TMDb — сырые нормализованные тайтлы."""
    return tmdb().trending(limit, media_type=media_type)


TRENDING_RECENT_DAYS = 60


def _trending_released(title: dict[str, Any], media_type: str) -> bool:
    """Учитывает цифровую дату: фильм в прокате ещё не «вышел»."""
    status = release_status_for(title)
    recent = (title.get("release_date") or "") >= (
        date.today() - timedelta(days=TRENDING_RECENT_DAYS)
    ).isoformat()
    if status == "released" and recent:
        try:
            details = tmdb().details(int(title["tmdb_id"]), media_type=media_type)
            status = release_status_for(details)
        except UpstreamError:
            pass
    return status == "released"


def trending(
    db: Session, limit: int = 5, offset: int = 0, media_type: str = "movie"
) -> list[Card]:
    """Что смотрят сейчас — только вышедшее и с подтверждённой озвучкой.

    Проверенной считаем русскую дорожку из медиатеки или результат
    суточной проверки (`audio_language == "ru"`). Если проверенных меньше
    четырёх, блок добирается вышедшими без проверки — они помечены
    `audio_verified=false`.
    """
    titles = trending_titles(media_type, limit=30)
    if not titles:
        return []
    # TMDb иногда отдаёт один и тот же тайтл на соседних страницах
    unique: list[dict[str, Any]] = []
    seen: set[int] = set()
    for title in titles:
        tmdb_id = int(title["tmdb_id"])
        if tmdb_id in seen:
            continue
        seen.add(tmdb_id)
        unique.append(title)
    titles = unique
    try:
        library = jellyfin().library()
    except UpstreamError:
        # медиатека недоступна — лента всё равно должна открыться
        library = {}
    verified: list[Card] = []
    unverified: list[Card] = []
    for title in titles:
        if not _trending_released(title, media_type):
            continue
        card = _summary_card(db, title, library)
        lib = library_item(library, int(title["tmdb_id"]), media_type)
        check: dict[str, Any] | None = None
        has_russian = False
        if lib:
            tracks = lib.get("audio_tracks") or []
            has_russian = any(
                str(track.get("language") or "").lower().startswith("ru")
                for track in tracks
            )
            if not has_russian:
                # у сериала в Jellyfin нет дорожек на уровне Series — смотрим
                # готовый результат preflight, а не показываем «не проверена»
                check = cached_check(media_type, int(title["tmdb_id"]))
                if check and check.get("audio_language") == "ru":
                    has_russian = True
            card.audio_verified = True if has_russian else (False if tracks else None)
            # тайтл уже в медиатеке: «нет релиза»/«источник» тут не уместны
            card.source_found = False
            card.release_state = None
        else:
            check = cached_check(media_type, int(title["tmdb_id"]))
            has_russian = bool(check and check.get("audio_language") == "ru")
            card.audio_verified = has_russian
            # релиз найден (даже если не подошёл по качеству) — это «источник
            # есть», а не «озвучка не проверена»
            card.source_found = bool(check and check.get("title"))
            card.release_state = str(check.get("state")) if check else None
        (verified if has_russian else unverified).append(card)
    # проверенные идут первыми, остальные — с пометкой «озвучка не проверена»
    pool = verified + unverified
    return pool[offset : offset + limit]


CALENDAR_LOOKBACK_DAYS = 7


def calendar(media_type: str = "all", days: int = 180, limit: int = 24) -> list[dict]:
    """Премьеры за неделю до и `days` дней после сегодняшнего дня.

    Вместе с признаком `can_request` результат кешируется в общем кэше:
    библиотека Jellyfin и TMDb не опрашиваются на каждый рендер календаря.
    """
    settings = get_settings()

    def load() -> list[dict]:
        client = tmdb()
        types = ["movie", "tv"] if media_type == "all" else [media_type]
        try:
            library = jellyfin().library()
        except UpstreamError:
            library = {}
        items: list[dict] = []
        for kind in types:
            for title in client.upcoming(
                kind,
                limit=limit,
                days=days,
                lookback_days=CALENDAR_LOOKBACK_DAYS,
            ):
                check = cached_check(title["media_type"], int(title["tmdb_id"]))
                found_in_indexers = bool(
                    check
                    and (
                        check.get("state") in ("ok", "quality_unknown")
                        or check.get("title")
                    )
                )
                released = False
                if title["release_date"] <= date.today().isoformat():
                    # discover не отдаёт цифровую дату релиза: без неё фильм
                    # в прокате выглядел бы «вышедшим», хотя кнопки
                    # «Запросить» на его странице нет. Детали кешируются
                    # надолго, поэтому лишних запросов почти не бывает.
                    try:
                        details = client.details(
                            int(title["tmdb_id"]), media_type=title["media_type"]
                        )
                        released = release_status_for(details) == "released"
                    except UpstreamError:
                        released = False
                in_library = (
                    library_item(library, int(title["tmdb_id"]), title["media_type"])
                    is not None
                )
                title_value, original_value = _localized_title(title)
                items.append(
                    {
                        "tmdb_id": title["tmdb_id"],
                        "media_type": title["media_type"],
                        "title": title_value,
                        "original_title": original_value,
                        "year": title.get("year"),
                        "poster_url": poster_url(
                            title["tmdb_id"], title.get("poster_path")
                        ),
                        "poster_url_small": poster_url_small(
                            title["tmdb_id"], title.get("poster_path")
                        ),
                        "overview": title.get("overview") or None,
                        "release_date": title["release_date"],
                        "rating": round(float(title.get("vote_average") or 0), 1)
                        or None,
                        "vote_count": int(title.get("vote_count") or 0),
                        "in_library": in_library,
                        # плашка «Уже вышел» — только если релиз реально
                        # нашёлся в индексаторах (проверка из суточного кэша)
                        "can_request": released and not in_library and found_in_indexers,
                    }
                )
        items.sort(key=lambda item: (item["release_date"], item["title"]))
        return items[:limit]

    return cached_call(
        "tmdb",
        make_key(
            "tmdb",
            "calendar2",
            media_type,
            days,
            limit,
            CALENDAR_LOOKBACK_DAYS,
        ),
        settings.calendar_ttl,
        load,
    )
