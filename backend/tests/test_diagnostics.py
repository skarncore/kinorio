from __future__ import annotations

from app.db import SessionLocal
from app.models import IndexerEvent
from app.services import diagnostics


def test_event_upsert_and_resolve():
    with SessionLocal() as db:
        diagnostics.record_release_outcome(
            db,
            tmdb_id=42,
            media_type="movie",
            title_name="Demo",
            state="no_release",
            warning="нет русской озвучки",
            profile="1080p_ru",
            indexer=None,
            release_count=3,
        )
        diagnostics.record_release_outcome(
            db,
            tmdb_id=42,
            media_type="movie",
            title_name="Demo",
            state="no_release",
            warning="нет русской озвучки",
            profile="1080p_ru",
            indexer=None,
            release_count=4,
        )
        rows = db.query(IndexerEvent).all()
        assert len(rows) == 1
        assert rows[0].occurrences == 2
        assert rows[0].reason_code == "audio_not_found"

        diagnostics.resolve_title(db, 42, "movie", stage="search")
        assert db.query(IndexerEvent).one().resolved_at is not None


def test_recommendation_is_specific():
    rec = diagnostics.recommend("quality_mismatch", "movie")
    assert "качеств" in rec["title"].lower()
    assert any(item["name"] == "Целевое качество" for item in rec["settings"])
    assert rec["actions"]


def test_diagnostics_api_and_title_endpoint(client):
    with SessionLocal() as db:
        diagnostics.record_event(
            db,
            tmdb_id=42,
            media_type="movie",
            title_name="Demo",
            stage="search",
            reason_code="no_results",
            message="empty",
        )

    listing = client.get("/api/settings/indexers/diagnostics")
    assert listing.status_code == 200
    events = listing.json()["events"]
    assert len(events) == 1
    assert events[0]["recommendation"]["title"]
    event_id = events[0]["id"]

    title = client.get("/api/titles/42/diagnostics?media_type=movie")
    assert title.status_code == 200
    assert title.json()["events"][0]["tmdb_id"] == 42

    resolved = client.patch(f"/api/settings/indexers/diagnostics/{event_id}/resolve")
    assert resolved.status_code == 200
    assert client.get("/api/settings/indexers/diagnostics").json()["events"] == []


def test_webhook_download_failure_is_recorded():
    with SessionLocal() as db:
        diagnostics.record_webhook_failure(
            db,
            tmdb_id=43,
            media_type="movie",
            title_name="Demo",
            event_type="downloadfailed",
            payload={"message": "disk full"},
        )
        row = db.query(IndexerEvent).filter_by(tmdb_id=43).one()
        assert row.stage == "download"
        assert row.reason_code == "download_failed"
        assert "disk full" in (row.message or "")


def test_title_and_import_mismatch_reasons():
    assert (
        diagnostics._reason_from_warning(
            "Релизы есть (12), но название не сопоставилось", "no_release"
        )
        == "title_mismatch"
    )
    rec = diagnostics.recommend("title_mismatch", "movie")
    assert rec["actions"]
    assert "Индексаторы" in rec["actions"][0]
    assert diagnostics.recommend("import_mismatch", "movie")["actions"]


def _proxy(**kwargs):
    from app.torznab_config import TorznabIndexer

    data = {
        "slug": "movies",
        "indexer_id": 7,
        "media": "movie",
        "profile": "movie_q_only",
        "prowlarr_name": "Demo Indexer",
    }
    data.update(kwargs)
    return TorznabIndexer.model_validate(data)


def test_recommend_names_concrete_indexer_profile(monkeypatch):
    proxy = _proxy()
    monkeypatch.setattr(diagnostics, "_configured_indexers", lambda: [proxy])
    rec = diagnostics.recommend(
        "title_mismatch",
        "movie",
        indexer="Demo Indexer",
        dropped=[{"title": "Эбенезер (2025) BDRip"}],
    )
    rows = {item["name"]: item["value"] for item in rec["settings"]}
    assert rows["«Demo Indexer» профиль"] == "сейчас movie_q_only → нужно movie_title"


def test_recommend_matches_indexer_by_id(monkeypatch):
    proxy = _proxy()
    monkeypatch.setattr(diagnostics, "_configured_indexers", lambda: [proxy])
    rec = diagnostics.recommend(
        "import_mismatch", "movie", indexer_id=7, dropped=[]
    )
    rows = {item["name"]: item["value"] for item in rec["settings"]}
    assert "нужно movie_title" in rows["«Demo Indexer» профиль"]


def test_tv_mismatch_picks_bilingual_profile(monkeypatch):
    proxy = _proxy(
        slug="tv", media="tv", profile="tv_ru", prowlarr_name="Demo TV"
    )
    monkeypatch.setattr(diagnostics, "_configured_indexers", lambda: [proxy])
    rec = diagnostics.recommend(
        "title_mismatch",
        "tv",
        indexer="Demo TV",
        dropped=[{"title": "Хорошая дочь / The Good Daughter [S01] WEB-DL"}],
    )
    rows = {item["name"]: item["value"] for item in rec["settings"]}
    assert rows["«Demo TV» профиль"] == "сейчас tv_ru → нужно tv_bilingual"


def test_preflight_keeps_dropped_releases_and_indexers():
    from app.preflight import _evaluate

    outcome = _evaluate(
        [
            {
                "title": "Совсем другой фильм 2025 BDRip 1080p",
                "indexer": "Demo Indexer",
                "indexerId": 7,
                "seeders": 10,
                "size": 1_000_000,
            }
        ],
        "1080p_ru",
        False,
        candidate={"title": "Эбенезер", "year": 2025, "media_type": "movie"},
    )
    assert outcome.state == "no_release"
    assert outcome.warning and "не сопоставилось" in outcome.warning
    assert outcome.dropped[0]["indexer"] == "Demo Indexer"
    assert outcome.indexers == [{"name": "Demo Indexer", "id": 7}]



def test_api_shows_indexer_specific_profile(monkeypatch, client):
    proxy = _proxy(profile="movie_title", prowlarr_name="Demo Indexer")
    monkeypatch.setattr(diagnostics, "_configured_indexers", lambda: [proxy])
    with SessionLocal() as db:
        diagnostics.record_release_outcome(
            db,
            tmdb_id=44,
            media_type="movie",
            title_name="Эбенезер",
            state="no_release",
            warning="Релизы есть (3), но название не сопоставилось",
            profile="1080p_ru",
            indexer=None,
            release_count=0,
            dropped=[{"title": "Эбенезер 2025 BDRip", "indexer": "Demo Indexer"}],
            indexers=[{"name": "Demo Indexer", "id": 7}],
        )

    events = client.get("/api/settings/indexers/diagnostics").json()["events"]
    event = next(item for item in events if item["tmdb_id"] == 44)
    rows = {item["name"]: item["value"] for item in event["recommendation"]["settings"]}
    assert rows["«Demo Indexer» профиль"] == "movie_title — уже включено"
    assert event["indexer"] == "Demo Indexer"
    assert "Эбенезер 2025 BDRip" in (event["message"] or "")


def test_preflight_drops_release_of_another_year():
    from app.preflight import _evaluate

    outcome = _evaluate(
        [
            {
                "title": "Ebenezer (1998) [AVO]",
                "indexer": "Demo Indexer",
                "indexerId": 7,
                "seeders": 5,
                "size": 700_000_000,
            }
        ],
        "1080p_ru",
        False,
        candidate={
            "title": "Скрудж",
            "original_title": "Ebenezer",
            "year": 2026,
            "media_type": "movie",
        },
    )

    assert outcome.state == "no_release"
    assert outcome.warning and "не сопоставилось" in outcome.warning
    assert outcome.dropped[0]["title"].startswith("Ebenezer (1998)")
