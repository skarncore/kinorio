from __future__ import annotations

from .config import get_settings


def weighted_rating(
    rating: float | int | None,
    votes: int | None,
    *,
    media_type: str = "movie",
) -> float:
    """Bayesian weighted rating: a few votes cannot outrank a proven title.

    score = v/(v+m) * R + m/(v+m) * C

    R — TMDb vote_average, v — vote_count, m — confidence threshold,
    C — prior rating (average catalogue rating).
    """
    settings = get_settings()
    prior = float(settings.rating_prior)
    threshold = (
        settings.rating_confidence_votes_tv
        if media_type in ("tv", "series")
        else settings.rating_confidence_votes
    )
    try:
        value = float(rating or 0)
    except (TypeError, ValueError):
        value = 0.0
    count = max(0, int(votes or 0))
    if count <= 0 or value <= 0:
        return prior
    return (count / (count + threshold)) * value + (
        threshold / (count + threshold)
    ) * prior
