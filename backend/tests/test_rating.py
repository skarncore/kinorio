from __future__ import annotations

from app.rating import weighted_rating


def test_weighted_rating_penalizes_small_vote_counts():
    ten_votes = weighted_rating(9.0, 10)
    many_votes = weighted_rating(7.8, 5000)
    popular_high = weighted_rating(9.0, 5000)

    assert ten_votes < many_votes < popular_high


def test_weighted_rating_without_votes_returns_prior():
    assert weighted_rating(9.9, 0) == 6.8
    assert weighted_rating(None, None) == 6.8


def test_tv_threshold_is_lower_than_movies():
    # При одинаковых данных сериалу нужно меньше оценок для того же score.
    movie = weighted_rating(8.0, 150, media_type="movie")
    series = weighted_rating(8.0, 150, media_type="tv")
    assert series > movie
