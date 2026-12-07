from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..models import MediaRequest, SessionCandidate, Title, Trailer, ViewingSession
from ..preflight import PreflightResult, run_preflight
from ..schemas import Card, SessionCreate, SessionFilters, TrailerCandidate
from ..scoring import ScoreContext, apply_diversity_penalty, choose_top3, score_candidate
from ..status import is_top3_eligible
from .library import build_card, sync_title
from .jellyfin import jellyfin, library_item
from .watched import sync_from_jellyfin, watched_ids
from .tmdb import release_status_for, tmdb

ACTIVE_REQUEST = ("requested", "searching", "downloading")
_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


def _session_lock(session_id: str) -> threading.Lock:
    with _locks_guard:
        lock = _locks.get(session_id)
        if lock is None:
            lock = threading.Lock()
            _locks[session_id] = lock
        return lock


def create_session(db: Session, payload: SessionCreate, user_id: str) -> ViewingSession:
    seed_title_id = None
    if payload.mode == "similar" and payload.seed_tmdb_id:
        movie = tmdb().details(payload.seed_tmdb_id)
        title = sync_title(db, movie)
        seed_title_id = title.id

    filters = payload.filters.model_dump()
    filters["content_types"] = payload.content_types
    session = ViewingSession(
        user_id=user_id,
        mode=payload.mode,
        seed_title_id=seed_title_id,
        genres_json=list(payload.genres),
        quality_profile=payload.quality_profile,
        filters_json=filters,
        status="draft",
    )
    db.add(session)
    db.commit()
    db.refresh(session)
    return session


CONTENT_TYPES = {"movies", "series", "cartoons", "anime"}


def session_content_types(session: ViewingSession) -> list[str]:
    values = (session.filters_json or {}).get("content_types") or ["movies"]
    selected = [value for value in values if value in CONTENT_TYPES]
    return selected or ["movies"]


def session_filters(session: ViewingSession) -> SessionFilters:
    return SessionFilters(**(session.filters_json or {}))


def _pool(db: Session, session: ViewingSession) -> tuple[list[dict[str, Any]], str | None]:
    client = tmdb()
    if session.mode == "similar":
        seed_title = db.get(Title, session.seed_title_id) if session.seed_title_id else None
        if seed_title is None:
            raise ValueError("seed title not found")
        return client.similar(seed_title.tmdb_id, 40), seed_title.title
    return (
        client.discover_content(
            list(session.genres_json or []),
            session_content_types(session),
            limit=40,
            released_only=session_filters(session).released_only,
        ),
        None,
    )


def _requested_tmdb_ids(db: Session) -> set[int]:
    rows = db.execute(
        select(Title.tmdb_id)
        .join(MediaRequest, MediaRequest.title_id == Title.id)
        .where(MediaRequest.status.in_(ACTIVE_REQUEST))
    ).all()
    return {int(row[0]) for row in rows}


def _filter_pool(
    db: Session,
    pool: list[dict[str, Any]],
    session: ViewingSession,
) -> tuple[list[dict[str, Any]], list[str]]:
    filters = session_filters(session)
    library = jellyfin().library()
    watched: set[int] = set()
    if not filters.include_watched:
        watched = sync_from_jellyfin(db, session.user_id) | watched_ids(
            db, session.user_id
        )
    requested = _requested_tmdb_ids(db)
    warnings: list[str] = []

    seen_ids: set[int] = set()
    seen_collections: set[int] = set()
    result: list[dict[str, Any]] = []
    for movie in pool:
        tmdb_id = int(movie["tmdb_id"])
        if tmdb_id in seen_ids:
            continue
        seen_ids.add(tmdb_id)
        if tmdb_id in watched:
            continue
        if tmdb_id in requested:
            continue
        release = release_status_for(movie)
        if filters.released_only and release != "released":
            continue
        if filters.only_in_library and not library_item(library, tmdb_id, "movie"):
            continue
        collection = movie.get("collection_id")
        if collection and collection in seen_collections:
            continue
        if collection:
            seen_collections.add(collection)
        result.append(movie)

    if not result:
        warnings.append("Под фильтры не подошёл ни один кандидат")
    return result, warnings


def _enrich(pool: list[dict[str, Any]], limit: int = 9) -> list[dict[str, Any]]:
    """Fetch details for the top of the pool to get collection / release dates."""
    if not pool:
        return pool
    client = tmdb()
    targets = [
        movie for movie in pool[:limit] if movie.get("collection_id") is None
    ]
    if not targets:
        return pool

    def fetch(movie: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any] | None]:
        if movie.get("media_type") == "tv":
            return movie, None
        try:
            return movie, client.details(movie["tmdb_id"])
        except Exception:
            return movie, None

    with ThreadPoolExecutor(max_workers=3) as executor:
        for movie, details in executor.map(fetch, targets):
            if not details:
                continue
            for key in (
                "collection_id",
                "collection_name",
                "runtime",
                "digital_release_date",
                "release_date",
            ):
                if details.get(key):
                    movie[key] = details[key]
            if not movie.get("genre_ids") and details.get("genre_ids"):
                movie["genre_ids"] = details["genre_ids"]
    return pool


def _score_pool(
    db: Session, pool: list[dict[str, Any]], session: ViewingSession, seed_title: str | None
) -> list[dict[str, Any]]:
    from ..config import get_settings

    settings = get_settings()
    genre_counts: dict[int, int] = {}
    for movie in pool:
        for genre in set(movie.get("score_genres") or movie.get("genre_ids") or []):
            genre_counts[int(genre)] = genre_counts.get(int(genre), 0) + 1

    ctx = ScoreContext(
        requested_genres=list(session.genres_json or []),
        seed_genres=_seed_genres(db, session),
        seed_title=seed_title,
        weights=settings.weights,
        genre_counts=genre_counts,
        pool_size=max(1, len(pool)),
    )

    scored: list[dict[str, Any]] = []
    for movie in pool:
        result = score_candidate(movie, ctx)
        scored.append(
            {
                "movie": movie,
                "score": result.total,
                "components": result.components,
                "reason": result.reason,
            }
        )
    scored.sort(key=lambda item: item["score"], reverse=True)
    return scored


def _seed_genres(db: Session, session: ViewingSession) -> list[int]:
    if not session.seed_title_id:
        return []
    seed = db.get(Title, session.seed_title_id)
    if seed is None:
        return []
    return [int(g.get("id")) for g in (seed.genres_json or [])]


def generate(
    db: Session,
    session: ViewingSession,
    *,
    round_no: int = 1,
    exclude_tmdb: set[int] | None = None,
) -> list[Card]:
    exclude_tmdb = exclude_tmdb or set()
    with _session_lock(session.id):
        session.status = "generating"
        session.error = None
        db.commit()
        try:
            pool, seed_title = _pool(db, session)
            pool = [m for m in pool if int(m["tmdb_id"]) not in exclude_tmdb]
            pool, warnings = _filter_pool(db, pool, session)
            pool = _enrich(pool)
            scored = _score_pool(db, pool, session, seed_title)
            styled = [
                {
                    "id": str(index),
                    "score": item["score"],
                    "components": item["components"],
                    "collection_id": item["movie"].get("collection_id"),
                }
                for index, item in enumerate(scored)
            ]
            apply_diversity_penalty(styled)
            for item, adjusted in zip(scored, styled):
                item["score"] = adjusted["score"]
            scored.sort(key=lambda item: item["score"], reverse=True)

            pool_shortlist = scored[:12]
            if not pool_shortlist:
                session.status = "empty"
                session.error = warnings[0] if warnings else "Нет кандидатов"
                db.commit()
                return []

            client = tmdb()

            def fetch_trailers(
                item: dict[str, Any],
            ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
                try:
                    return item, client.videos(
                        int(item["movie"]["tmdb_id"]),
                        str(item["movie"].get("media_type") or "movie"),
                    )
                except Exception:
                    return item, []

            with ThreadPoolExecutor(max_workers=4) as executor:
                fetched = list(executor.map(fetch_trailers, pool_shortlist))
            for item, trailers in fetched:
                item["trailers"] = trailers

            with_trailers = [item for item in pool_shortlist if item["trailers"]]
            shortlist = (
                with_trailers if len(with_trailers) >= 3 else pool_shortlist
            )[:9]

            library = jellyfin().library()
            initial_suitable = sum(
                1
                for item in shortlist
                if library_item(library, int(item["movie"]["tmdb_id"]), "movie")
            )
            candidates_for_preflight = [
                {
                    **item["movie"],
                    "in_library": library_item(
                        library, int(item["movie"]["tmdb_id"]), "movie"
                    )
                    is not None,
                }
                for item in shortlist
            ]
            outcomes = run_preflight(
                candidates_for_preflight,
                session.quality_profile,
                initial_suitable=initial_suitable,
            )

            entries: list[dict[str, Any]] = []
            for item in shortlist:
                movie = item["movie"]
                title = sync_title(db, movie)
                outcome = outcomes.get(
                    int(movie["tmdb_id"]), PreflightResult("unavailable", warning="Проверка недоступна")
                )
                card = build_card(
                    db,
                    title,
                    quality_profile=session.quality_profile,
                    library=library,
                    preflight=outcome.preflight_flag,
                    warning=outcome.warning,
                    reason=item["reason"],
                    score=item["score"],
                    include_trailers=False,
                )
                if not is_top3_eligible(card.status, filters_released_only(session)):
                    continue
                entries.append(
                    {
                        "id": title.id,
                        "tmdb_id": int(movie["tmdb_id"]),
                        "status": card.status,
                        "collection_id": movie.get("collection_id"),
                        "score": item["score"],
                        "components": item["components"],
                        "reason": item["reason"],
                        "card": card,
                        "outcome": outcome,
                        "movie": movie,
                        "trailers": item.get("trailers", []),
                    }
                )

            chosen = choose_top3(
                entries, released_only=filters_released_only(session), seed_title=seed_title
            )
            if not chosen:
                session.status = "empty"
                session.error = "Не удалось подобрать три фильма под критерии"
                db.commit()
                return []

            for index, item in enumerate(chosen, start=1):
                item["rank"] = index

            # trailers were fetched in parallel before preflight
            for item in chosen:
                card: Card = item["card"]
                card.trailer_candidates = [
                    TrailerCandidate(**trailer)
                    for trailer in item.get("trailers", [])
                ]
                _store_trailers(db, item["id"], card.trailer_candidates)

            _persist(db, session, round_no, shortlist, entries, chosen)
            session.status = "ready"
            session.error = None
            db.commit()
            return [item["card"] for item in chosen]
        except Exception as exc:
            session.status = "error"
            session.error = str(exc)
            db.commit()
            raise


def filters_released_only(session: ViewingSession) -> bool:
    return bool(session_filters(session).released_only)


def _store_trailers(db: Session, title_id: str, trailers: list[TrailerCandidate]) -> None:
    for trailer in trailers:
        existing = db.scalar(
            select(Trailer).where(
                Trailer.title_id == title_id, Trailer.youtube_key == trailer.youtube_key
            )
        )
        if existing:
            continue
        db.add(
            Trailer(
                title_id=title_id,
                youtube_key=trailer.youtube_key,
                type=trailer.type,
                language=trailer.language,
                official=trailer.official,
                is_fallback=trailer.type != "Trailer",
            )
        )


def _persist(
    db: Session,
    session: ViewingSession,
    round_no: int,
    shortlist: list[dict[str, Any]],
    entries: list[dict[str, Any]],
    chosen: list[dict[str, Any]],
) -> None:
    chosen_by_id = {item["id"]: item for item in chosen}
    entries_by_id = {item["id"]: item for item in entries}

    if round_no == 1:
        db.execute(delete(SessionCandidate).where(SessionCandidate.session_id == session.id))
    else:
        # previous rounds keep their rows but lose the top-3 rank
        previous = db.scalars(
            select(SessionCandidate).where(SessionCandidate.session_id == session.id)
        ).all()
        for row in previous:
            row.rank = None

    for item in shortlist:
        movie = item["movie"]
        title = sync_title(db, movie)
        entry = entries_by_id.get(title.id)
        chosen_item = chosen_by_id.get(title.id)
        outcome = entry["outcome"] if entry else PreflightResult("skipped")
        card = entry["card"] if entry else None
        trailer_json = (
            [t.model_dump() for t in chosen_item["card"].trailer_candidates]
            if chosen_item
            else []
        )
        db.add(
            SessionCandidate(
                session_id=session.id,
                title_id=title.id,
                rank=chosen_item.get("rank") if chosen_item else None,
                score=item["score"],
                reason=item["reason"],
                status=card.status if card else "quality_unknown",
                action=card.action if card else "request",
                release_info_json={
                    "state": outcome.state,
                    "cached": outcome.cached,
                    "parsed": outcome.release_info,
                },
                trailer_json=trailer_json,
                meta_json={
                    "round": round_no,
                    "components": item["components"],
                    "slot": chosen_item.get("slot") if chosen_item else None,
                    "preflight": outcome.preflight_flag,
                    "warning": outcome.warning,
                },
            )
        )
    db.flush()


def candidates(db: Session, session: ViewingSession) -> tuple[list[Card], str | None]:
    rows = db.scalars(
        select(SessionCandidate).where(SessionCandidate.session_id == session.id)
    ).all()
    if not rows:
        return [], None
    latest_round = max(int((row.meta_json or {}).get("round") or 1) for row in rows)
    top = [
        row
        for row in rows
        if row.rank is not None and int((row.meta_json or {}).get("round") or 1) == latest_round
    ]
    top.sort(key=lambda row: row.rank or 99)

    library = jellyfin().library()
    cards: list[Card] = []
    warning = None
    for row in top:
        title = db.get(Title, row.title_id)
        if title is None:
            continue
        meta = row.meta_json or {}
        card = build_card(
            db,
            title,
            quality_profile=session.quality_profile,
            library=library,
            preflight=meta.get("preflight", "not_checked"),
            warning=meta.get("warning"),
            reason=row.reason,
            score=row.score,
            include_trailers=False,
        )
        card.trailer_candidates = [TrailerCandidate(**t) for t in (row.trailer_json or [])]
        cards.append(card)
        if card.warning and "недоступна" in card.warning.lower():
            warning = "Часть проверок релизов недоступна — статусы могут быть неточными"
        if card.status == "quality_unknown":
            warning = warning or "Есть фильмы с непроверенным релизом"

    return cards, warning


def select_title(db: Session, session: ViewingSession, title_id: str) -> ViewingSession:
    session.selected_title_id = title_id
    session.status = "selected"
    db.commit()
    return session


def more(db: Session, session: ViewingSession) -> list[Card]:
    rows = db.scalars(
        select(SessionCandidate).where(SessionCandidate.session_id == session.id)
    ).all()
    shown = {int(tmdb_id) for tmdb_id in (session.shown_title_ids_json or [])}
    for row in rows:
        if row.rank is not None:
            title = db.get(Title, row.title_id)
            if title is not None:
                shown.add(int(title.tmdb_id))
    latest_round = max((int((row.meta_json or {}).get("round") or 1) for row in rows), default=0)
    cards = generate(db, session, round_no=latest_round + 1, exclude_tmdb=shown)
    session.shown_title_ids_json = sorted(shown | {card.tmdb_id for card in cards})
    db.commit()
    return cards
