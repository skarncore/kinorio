"""Вкусовой профиль по оценкам и лента «Для вас»."""

from __future__ import annotations

import hashlib
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..cache import make_key
from ..models import Rating, WatchProgress
from .base import cached_call, poster_url, poster_url_small
from .genres import names as genre_names
from .jellyfin import jellyfin, library_item
from .tmdb import release_status_for, tmdb

HIGH = 8
LOW = 4
MAX_SEEDS = 10
MAX_CANDIDATES = 40
CANDIDATE_TTL = 6 * 3600


def _fingerprint(db: Session) -> str:
    rows = db.scalars(select(Rating).order_by(Rating.id)).all()
    raw = "|".join(
        f"{row.tmdb_id}:{row.media_type}:{row.season}:{row.value}:{row.updated_at}"
        for row in rows
    )
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def _person_weight(job: str | None) -> float:
    return 1.2 if job == "Director" else 1.0


def _seed(client: Any, tmdb_id: int, media_type: str, weight: float) -> dict[str, Any]:
    bundle = client.title_bundle(int(tmdb_id), media_type)
    people: dict[int, float] = {}
    for member in bundle.get("crew") or []:
        if member.get("job") == "Director" and member.get("id"):
            people[int(member["id"])] = max(
                people.get(int(member["id"]), 0.0),
                weight * _person_weight("Director"),
            )
    for member in (bundle.get("cast") or [])[:8]:
        if not member.get("id"):
            continue
        people[int(member["id"])] = max(
            people.get(int(member["id"]), 0.0), weight
        )
    keywords = {
        int(item["id"]): weight
        for item in bundle.get("keywords") or []
        if item.get("id")
    }
    return {
        "people": people,
        "keywords": keywords,
        "recommendations": list(bundle.get("recommendations") or []),
    }


def _profile(db: Session) -> dict[str, Any]:
    ratings = db.scalars(select(Rating)).all()
    high = sorted(
        (row for row in ratings if int(row.value) >= HIGH),
        key=lambda row: (int(row.value), row.updated_at),
        reverse=True,
    )[:MAX_SEEDS]
    if not high:
        return {"people": {}, "keywords": {}, "seeds": [], "negative": set()}
    client = tmdb()
    people: dict[int, float] = {}
    keywords: dict[int, float] = {}
    seeds: list[dict[str, Any]] = []
    for row in high:
        weight = max(0.3, (int(row.value) - HIGH + 1) / 3)
        try:
            info = _seed(client, row.tmdb_id, row.media_type, weight)
        except Exception:
            continue
        seeds.append(
            {"tmdb_id": row.tmdb_id, "media_type": row.media_type, "weight": weight}
        )
        for key, value in info["people"].items():
            people[key] = people.get(key, 0.0) + value
        for key, value in info["keywords"].items():
            keywords[key] = keywords.get(key, 0.0) + value
    negative = {
        int(row.tmdb_id) for row in ratings if int(row.value) <= LOW
    }
    return {"people": people, "keywords": keywords, "seeds": seeds, "negative": negative}


def _candidate_bundle(client: Any, item: dict[str, Any]) -> dict[str, Any] | None:
    try:
        return client.title_bundle(int(item["tmdb_id"]), str(item["media_type"]))
    except Exception:
        return None


def _score_candidate(
    client: Any,
    item: dict[str, Any],
    profile: dict[str, Any],
) -> dict[str, Any] | None:
    bundle = _candidate_bundle(client, item)
    if bundle is None:
        return None
    people_score = 0.0
    for member in bundle.get("crew") or []:
        if member.get("job") == "Director" and member.get("id"):
            people_score += profile["people"].get(int(member["id"]), 0.0) * 1.2
    for member in (bundle.get("cast") or [])[:8]:
        if member.get("id"):
            people_score += profile["people"].get(int(member["id"]), 0.0)
    keyword_score = sum(
        profile["keywords"].get(int(item["id"]), 0.0)
        for item in bundle.get("keywords") or []
        if item.get("id")
    )
    people_ids = [
        int(member["id"])
        for member in (bundle.get("crew") or []) + (bundle.get("cast") or [])[:8]
        if member.get("id")
    ]
    return {"people": people_score, "keywords": keyword_score, "ids": people_ids}


def _excluded(db: Session, library: dict[int, dict]) -> set[tuple[int, str]]:
    rated = {
        (int(row.tmdb_id), row.media_type)
        for row in db.scalars(select(Rating)).all()
    }
    watched = {
        (int(row.tmdb_id), row.media_type)
        for row in db.scalars(select(WatchProgress)).all()
    }
    in_library = {
        (int(tmdb_id), "tv" if info.get("type") == "Series" else "movie")
        for tmdb_id, info in (library or {}).items()
    }
    return rated | watched | in_library


def for_you(db: Session, limit: int = 20) -> list[dict[str, Any]]:
    profile = _profile(db)
    if not profile["seeds"]:
        return []
    client = tmdb()
    excluded = _excluded(db, jellyfin().library() if not getattr(jellyfin(), "mock", True) else {})
    excluded |= {(tmdb_id, "movie") for tmdb_id in profile["negative"]}
    excluded |= {(tmdb_id, "tv") for tmdb_id in profile["negative"]}

    candidates: dict[int, dict[str, Any]] = {}
    for seed in profile["seeds"]:
        try:
            bundle = client.title_bundle(int(seed["tmdb_id"]), seed["media_type"])
        except Exception:
            continue
        for item in bundle.get("recommendations") or []:
            tmdb_id = int(item.get("tmdb_id") or 0)
            if not tmdb_id:
                continue
            media = str(item.get("media_type") or seed["media_type"])
            if (tmdb_id, media) in excluded:
                continue
            similarity = float(item.get("similarity") or 0.4) * seed["weight"]
            entry = candidates.setdefault(
                tmdb_id,
                {"item": {**item, "media_type": media}, "union": 0.0},
            )
            entry["union"] = 1 - (1 - entry["union"]) * (1 - min(0.95, similarity))
    ranked = sorted(candidates.values(), key=lambda entry: entry["union"], reverse=True)[
        :MAX_CANDIDATES
    ]

    names = genre_names(client)
    result: list[dict[str, Any]] = []
    for entry in ranked:
        item = entry["item"]
        if release_status_for(item) != "released":
            continue
        score = _score_candidate(client, item, profile)
        if score is None:
            continue
        total = entry["union"] + 0.6 * score["people"] + 0.4 * score["keywords"]
        result.append({"item": item, "score": total, "people": score["ids"]})
    result.sort(key=lambda entry: entry["score"], reverse=True)

    cards: list[dict[str, Any]] = []
    seen_people: dict[int, int] = {}
    for entry in result:
        if len(cards) >= max(1, min(limit, 50)):
            break
        # diversity: не больше двух тайтлов на одного режиссёра/актёра
        if any(seen_people.get(person, 0) >= 2 for person in entry["people"]):
            continue
        item = entry["item"]
        tmdb_id = int(item["tmdb_id"])
        media_type = "tv" if item.get("media_type") == "tv" else "movie"
        title = str(item.get("title") or "")
        for person in entry["people"]:
            seen_people[person] = seen_people.get(person, 0) + 1
        cards.append(
            {
                "title_id": f"tmdb-{tmdb_id}",
                "tmdb_id": tmdb_id,
                "title": title,
                "original_title": item.get("original_title"),
                "media_type": media_type,
                "year": item.get("year"),
                "poster_url": poster_url(tmdb_id, item.get("poster_path")),
                "poster_url_small": poster_url_small(tmdb_id, item.get("poster_path")),
                "overview": item.get("overview"),
                "reason": "Похоже на то, что вам понравилось",
                "in_library": False,
                "release_status": release_status_for(item),
                "rating": round(float(item.get("vote_average") or 0), 1) or None,
                "genre_names": [
                    names[genre_id]
                    for genre_id in (item.get("genre_ids") or [])
                    if genre_id in names
                ][:3],
                "source": "tmdb",
            }
        )
    return cards


def cached_for_you(db: Session, limit: int = 20) -> list[dict[str, Any]]:
    fingerprint = _fingerprint(db)

    def load() -> list[dict[str, Any]]:
        return for_you(db, limit)

    return list(
        cached_call(
            "taste",
            make_key("taste", "for-you", fingerprint, limit),
            CANDIDATE_TTL,
            load,
        )
    )
