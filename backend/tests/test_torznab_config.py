from __future__ import annotations

from types import SimpleNamespace

from app import torznab_config
from app.torznab_config import TorznabIndexer, _parse


def test_parse_fills_caps_from_profile():
    items = _parse(
        '[{"slug":"tv","indexer_id":1,"media":"tv","profile":"tv_ru"}]'
    )
    assert len(items) == 1
    assert items[0].caps == "tv"
    assert items[0].channel_title == "CinePick"


def test_parse_skips_invalid_and_duplicate_entries():
    items = _parse(
        '['
        '{"slug":"Bad Slug","indexer_id":1,"media":"tv","profile":"tv_ru"},'
        '{"slug":"tv","indexer_id":1,"media":"tv","profile":"tv_ru"},'
        '{"slug":"tv","indexer_id":2,"media":"tv","profile":"tv_bilingual"}'
        "]"
    )
    assert [item.slug for item in items] == ["tv"]
    assert items[0].caps == "tv"


def test_parse_broken_json_returns_empty():
    assert _parse("{not json") == []


def test_rank_for_matches_id_and_prowlarr_name(monkeypatch):
    monkeypatch.setattr(
        torznab_config,
        "indexers",
        lambda: [
            TorznabIndexer(
                slug="movies",
                indexer_id=7,
                media="movie",
                profile="movie_title",
                priority=10,
                prowlarr_name="Tracker A",
            )
        ],
    )
    assert torznab_config.rank_for({"indexerId": 7}) == 10
    assert torznab_config.rank_for({"indexer": "Tracker A"}) == 10
    assert torznab_config.rank_for({"indexer": "Other"}) == 100


def test_packs_indexer_prefers_lowest_priority(monkeypatch):
    monkeypatch.setattr(
        torznab_config,
        "indexers",
        lambda: [
            TorznabIndexer(
                slug="movies-b",
                indexer_id=2,
                media="movie",
                profile="movie_title",
                priority=50,
            ),
            TorznabIndexer(
                slug="movies-a",
                indexer_id=1,
                media="movie",
                profile="movie_title",
                priority=10,
            ),
        ],
    )
    assert torznab_config.packs_indexer().slug == "movies-a"


def test_watch_indexer_by_slug_and_flag(monkeypatch):
    first = TorznabIndexer(
        slug="tv-a", indexer_id=1, media="tv", profile="tv_ru", watch=True
    )
    second = TorznabIndexer(
        slug="tv-b", indexer_id=2, media="tv", profile="tv_ru"
    )
    monkeypatch.setattr(torznab_config, "indexers", lambda: [first, second])
    monkeypatch.setattr(
        torznab_config, "get_settings", lambda: SimpleNamespace(torznab_watch_slug="")
    )
    assert torznab_config.watch_indexer().slug == "tv-a"

    monkeypatch.setattr(
        torznab_config, "get_settings", lambda: SimpleNamespace(torznab_watch_slug="tv-b")
    )
    assert torznab_config.watch_indexer().slug == "tv-b"
