from __future__ import annotations

from app.models import MediaRequest, Title


def _seed(db, *, status: str = "searching") -> MediaRequest:
    title = Title(
        tmdb_id=424242,
        media_type="movie",
        title="Тестовый фильм",
        original_title="Test Movie",
        year=2026,
    )
    db.add(title)
    db.flush()
    request = MediaRequest(
        title_id=title.id,
        target="radarr",
        quality="1080p",
        status=status,
        external_id="1",
    )
    db.add(request)
    db.commit()
    return request


def test_targets_lists_open_requests(db):
    from app.backfill import targets

    _seed(db)
    items = targets()
    mine = [item for item in items if item["tmdb_id"] == 424242]
    assert len(mine) == 1
    assert mine[0]["title"] == "Тестовый фильм"
    assert mine[0]["media_type"] == "movie"
    assert mine[0]["target"] == "radarr"


def test_targets_skips_closed_requests(db):
    from app.backfill import targets

    _seed(db, status="available")
    assert not [item for item in targets() if item["tmdb_id"] == 424242]


def test_targets_respects_limit(db):
    from app.backfill import targets

    _seed(db)
    assert len(targets(limit=1)) == 1
