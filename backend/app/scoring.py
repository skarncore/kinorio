from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from .rating import weighted_rating
from .status import is_top3_eligible

# «Дюна: Часть вторая» / «Шрек 2» без collection_id — та же франшиза
_FRANCHISE_SPLIT = re.compile(r"\s*:\s*|\s+[—–-]\s+")
_FRANCHISE_SUFFIX = re.compile(
    r"\s+(?:часть|part|глава|chapter|эпизод|episode)\s+\w+$|\s+\d+$|\s+[ivx]+$"
)


def franchise_key(item: dict[str, Any]) -> str | None:
    """Ключ франшизы: collection_id, а если его нет — базовое название.

    TMDb проставляет коллекции не всем фильмам, поэтому «Дюна» и «Дюна:
    Часть вторая» без collection_id раньше считались разными франшизами.
    """
    collection = item.get("collection_id")
    if collection is not None:
        return f"c:{collection}"
    title = str(item.get("title") or "").strip().casefold().replace("ё", "е")
    if not title:
        return None
    base = _FRANCHISE_SPLIT.split(title)[0]
    base = _FRANCHISE_SUFFIX.sub("", base).strip()
    base = re.sub(r"[^\w\s]", "", base).strip()
    if len(base) < 3:
        return None
    return f"t:{base}"


DEFAULT_WEIGHTS = {
    "similarity": 0.35,
    "genre": 0.25,
    "novelty": 0.20,
    "rating": 0.10,
    "diversity": 0.10,
}

STATUS_PRIORITY = {
    "in_library": 3,
    "requestable": 3,
    "library_low_quality": 2,
    "imported": 2,
    "failed": 2,
    "quality_unknown": 1,
    "upcoming": 0,
    "requested": 0,
    "downloading": 0,
    "no_release": 0,
}


@dataclass
class ScoreContext:
    requested_genres: list[int] = field(default_factory=list)
    seed_genres: list[int] = field(default_factory=list)
    seed_title: str | None = None
    current_year: int = 2026
    weights: dict[str, float] = field(default_factory=lambda: dict(DEFAULT_WEIGHTS))
    genre_counts: dict[int, int] = field(default_factory=dict)
    pool_size: int = 1


@dataclass
class ScoreResult:
    total: float
    components: dict[str, float]
    reason: str


def _clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, value))


def genre_component(candidate_genres: list[int], target: list[int]) -> float:
    if not target:
        return 0.5
    matched = len(set(candidate_genres) & set(target))
    return _clamp(matched / len(set(target)))


def novelty_component(year: int | None, current_year: int) -> float:
    if not year:
        return 0.3
    return _clamp(1 - (current_year - year) / 15)


def rating_component(
    vote: float | None,
    votes: int | None = None,
    media_type: str = "movie",
) -> float:
    """Weighted rating: few votes cannot outrank a widely rated title."""
    if vote is None:
        return 0.0
    return _clamp(weighted_rating(vote, votes, media_type=media_type) / 10)


def diversity_component(
    candidate_genres: list[int], genre_counts: dict[int, int], pool_size: int
) -> float:
    if not candidate_genres or pool_size <= 1:
        return 0.5
    rarity = [
        1 - (genre_counts.get(genre, 1) / pool_size) for genre in set(candidate_genres)
    ]
    return _clamp(sum(rarity) / len(rarity))


def score_candidate(candidate: dict[str, Any], ctx: ScoreContext) -> ScoreResult:
    genres = [
        int(g)
        for g in (candidate.get("score_genres") or candidate.get("genre_ids") or [])
    ]
    target_genres = ctx.requested_genres or ctx.seed_genres

    components = {
        "similarity": _clamp(float(candidate.get("similarity") or 0.0)),
        "genre": genre_component(genres, target_genres),
        "novelty": novelty_component(candidate.get("year"), ctx.current_year),
        "rating": rating_component(
            candidate.get("vote_average"),
            candidate.get("vote_count"),
            str(candidate.get("media_type") or "movie"),
        ),
        "diversity": diversity_component(genres, ctx.genre_counts, ctx.pool_size),
    }

    weights = ctx.weights or DEFAULT_WEIGHTS
    total_weight = sum(weights.values()) or 1.0
    total = sum(components[k] * weights.get(k, 0.0) for k in components) / total_weight

    reason = build_reason(components, weights, ctx.seed_title)
    return ScoreResult(total=total, components=components, reason=reason)


def build_reason(
    components: dict[str, float], weights: dict[str, float], seed_title: str | None
) -> str:
    labels: list[tuple[float, str]] = []
    if components.get("similarity", 0) >= 0.55 and seed_title:
        labels.append(
            (components["similarity"] * weights.get("similarity", 0), f"похоже на «{seed_title}»")
        )
    if components.get("novelty", 0) >= 0.6:
        labels.append((components["novelty"] * weights.get("novelty", 0), "новинка"))
    if components.get("genre", 0) >= 0.75:
        labels.append((components["genre"] * weights.get("genre", 0), "ваш жанр"))
    if components.get("rating", 0) >= 0.72:
        labels.append((components["rating"] * weights.get("rating", 0), "высокий рейтинг"))

    labels.sort(key=lambda item: item[0], reverse=True)
    if not labels:
        return "подходит по критериям"
    return ", ".join(label for _, label in labels[:2])


def choose_top3(
    items: list[dict[str, Any]], *, released_only: bool = True, seed_title: str | None = None
) -> list[dict[str, Any]]:
    """Pick safe / novelty / wild-card slots, one title per franchise.

    Each item: {"id", "status", "collection_id", "score", "components", "reason"}.
    Returns items with an added "slot" key (max 3).
    """
    eligible = [item for item in items if is_top3_eligible(str(item.get("status")), released_only)]
    chosen: list[dict[str, Any]] = []
    used_franchises: set[str] = set()
    used_ids: set[str] = set()

    def pick(candidates: list[dict[str, Any]], key) -> dict[str, Any] | None:
        for item in sorted(candidates, key=key, reverse=True):
            franchise = franchise_key(item)
            if item["id"] in used_ids:
                continue
            if franchise is not None and franchise in used_franchises:
                continue
            used_ids.add(item["id"])
            if franchise is not None:
                used_franchises.add(franchise)
            return item
        return None

    def status_priority(item: dict[str, Any]) -> int:
        return STATUS_PRIORITY.get(str(item.get("status")), 0)

    safe = pick(
        eligible,
        key=lambda i: (str(i.get("status")) == "in_library", status_priority(i), i.get("score", 0.0)),
    )
    if safe:
        safe["slot"] = "safe"
        chosen.append(safe)

    novelty = pick(
        eligible,
        key=lambda i: (
            status_priority(i),
            i.get("components", {}).get("novelty", 0.0),
            i.get("score", 0.0),
        ),
    )
    if novelty:
        novelty["slot"] = "novelty"
        chosen.append(novelty)

    wild = pick(
        eligible,
        key=lambda i: (
            status_priority(i),
            i.get("components", {}).get("diversity", 0.0)
            + i.get("components", {}).get("genre", 0.0),
            i.get("score", 0.0),
        ),
    )
    if wild:
        wild["slot"] = "wildcard"
        chosen.append(wild)

    if len(chosen) < 3:
        while len(chosen) < 3:
            extra = pick(
                eligible, key=lambda i: (status_priority(i), i.get("score", 0.0))
            )
            if extra is None:
                break
            extra["slot"] = f"extra{len(chosen) + 1}"
            chosen.append(extra)

    return chosen


def apply_diversity_penalty(items: list[dict[str, Any]]) -> None:
    """Penalize repeated franchises and dominant genres before selection."""
    seen_franchises: set[str] = set()
    for item in sorted(items, key=lambda i: i.get("score", 0), reverse=True):
        franchise = franchise_key(item)
        if franchise is not None and franchise in seen_franchises:
            item["score"] = float(item.get("score", 0)) * 0.6
            item.setdefault("components", {})["diversity"] = 0.0
        if franchise is not None:
            seen_franchises.add(franchise)
