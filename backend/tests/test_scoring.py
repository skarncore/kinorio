from __future__ import annotations

import copy

from app.scoring import (
    DEFAULT_WEIGHTS,
    ScoreContext,
    build_reason,
    choose_top3,
    genre_component,
    novelty_component,
    score_candidate,
)


def context(**kwargs) -> ScoreContext:
    base = {
        "requested_genres": [878],
        "current_year": 2026,
        "weights": dict(DEFAULT_WEIGHTS),
        "genre_counts": {878: 5, 18: 2},
        "pool_size": 10,
    }
    base.update(kwargs)
    return ScoreContext(**base)


def test_components():
    assert genre_component([878, 18], [878]) == 1.0
    assert genre_component([18], [878]) == 0.0
    assert novelty_component(2026, 2026) == 1.0
    assert novelty_component(2000, 2026) == 0.0


def test_score_bounds_and_reason():
    candidate = {"genre_ids": [878], "year": 2025, "vote_average": 8.6}
    result = score_candidate(candidate, context())
    assert 0.0 <= result.total <= 1.0
    assert "новинка" in result.reason
    assert "ваш жанр" in result.reason


def test_similarity_reason_uses_seed():
    ctx = context(requested_genres=[], seed_genres=[878], seed_title="Прибытие")
    candidate = {"genre_ids": [878], "year": 2024, "vote_average": 8.0, "similarity": 0.9}
    result = score_candidate(candidate, ctx)
    assert "похоже на «Прибытие»" in result.reason


def test_weights_change_ranking():
    old = {"genre_ids": [878], "year": 2001, "vote_average": 9.5, "vote_count": 5000}
    new = {"genre_ids": [878], "year": 2025, "vote_average": 6.0, "vote_count": 300}
    rating_heavy = context(weights={"similarity": 0, "genre": 0, "novelty": 0, "rating": 1, "diversity": 0})
    novelty_heavy = context(weights={"similarity": 0, "genre": 0, "novelty": 1, "rating": 0, "diversity": 0})
    assert score_candidate(old, rating_heavy).total > score_candidate(new, rating_heavy).total
    assert score_candidate(new, novelty_heavy).total > score_candidate(old, novelty_heavy).total


def test_reason_fallback():
    assert build_reason({"similarity": 0, "genre": 0, "novelty": 0, "rating": 0}, {}, None)
    assert build_reason({}, {}, None) == "подходит по критериям"


def _item(id_: str, status: str, score: float, collection=None, novelty=0.5, diversity=0.5):
    return {
        "id": id_,
        "status": status,
        "score": score,
        "collection_id": collection,
        "components": {"novelty": novelty, "diversity": diversity, "genre": 0.8},
    }


def test_choose_top3_slots_and_franchise_uniqueness():
    items = [
        _item("a", "in_library", 0.9, collection=1),
        _item("b", "in_library", 0.8, collection=1),
        _item("c", "requestable", 0.7, novelty=0.9),
        _item("d", "quality_unknown", 0.6, diversity=0.95),
        _item("e", "no_release", 0.95),
    ]
    chosen = choose_top3(items)
    assert len(chosen) == 3
    assert len({item["collection_id"] for item in chosen if item["collection_id"]}) == len(
        [item for item in chosen if item["collection_id"]]
    )
    ids = {item["id"] for item in chosen}
    assert "e" not in ids
    assert {item["slot"] for item in chosen} == {"safe", "novelty", "wildcard"}


def test_choose_top3_prefers_checked_statuses():
    items = [
        _item("lib1", "in_library", 0.9),
        _item("lib2", "in_library", 0.85),
        _item("lib3", "in_library", 0.8),
        _item("unknown", "quality_unknown", 0.99, novelty=0.95, diversity=0.98),
    ]
    chosen = choose_top3(items)
    assert {item["id"] for item in chosen} == {"lib1", "lib2", "lib3"}


def test_released_only_hides_upcoming():
    items = [_item("a", "in_library", 0.9), _item("b", "upcoming", 0.95)]
    chosen = choose_top3(items, released_only=True)
    assert [item["id"] for item in chosen] == ["a"]
    chosen_all = choose_top3(copy.deepcopy(items), released_only=False)
    assert {item["id"] for item in chosen_all} == {"a", "b"}


def test_franchise_without_collection_uses_base_title():
    """У TMDb нет коллекции — «Дюна» и «Дюна: Часть вторая» всё равно одна франшиза."""
    from app.scoring import franchise_key

    assert franchise_key({"title": "Дюна"}) == franchise_key({"title": "Дюна: Часть вторая"})
    assert franchise_key({"title": "Шрек"}) == franchise_key({"title": "Шрек 2"})
    assert franchise_key({"title": "Дюна"}) != franchise_key({"title": "Дюнкерк"})
    # collection_id важнее названия
    assert franchise_key({"title": "Дюна", "collection_id": 7}) == "c:7"


def test_choose_top3_skips_sequel_without_collection():
    items = [
        {**_item("a", "in_library", 0.9), "title": "Дюна"},
        {**_item("b", "in_library", 0.85), "title": "Дюна: Часть вторая"},
        {**_item("c", "requestable", 0.7, novelty=0.9), "title": "Дюнкерк"},
    ]
    chosen = choose_top3(items)
    titles = {item["title"] for item in chosen}
    assert not {"Дюна", "Дюна: Часть вторая"} <= titles
    assert "Дюнкерк" in titles
