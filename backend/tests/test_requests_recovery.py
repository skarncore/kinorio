from __future__ import annotations

import pytest

from app.db import SessionLocal
from app.http import UpstreamError
from app.models import MediaRequest, Title
from app.services import requests as service


class FakeSettings:
    is_mock = False
    radarr_quality_profile_id = 1
    radarr_quality_profile_4k_id = 4
    radarr_quality_profile_animation_id = 0
    radarr_quality_profile_animation_4k_id = 0
    sonarr_quality_profile_id = 2
    sonarr_quality_profile_720p_id = 3
    sonarr_quality_profile_4k_id = 5
    jellyseerr_url = ""
    jellyseerr_api_key = ""


def _title(tmdb_id: int, media_type: str = "movie") -> str:
    with SessionLocal() as db:
        row = Title(tmdb_id=tmdb_id, media_type=media_type, title=f"Test {tmdb_id}")
        db.add(row)
        db.commit()
        db.refresh(row)
        return row.id


def _requests_count(title_id: str) -> int:
    with SessionLocal() as db:
        return db.query(MediaRequest).filter_by(title_id=title_id).count()


def test_radarr_lost_response_recovers_existing_movie(monkeypatch):
    """POST упал, но фильм успел добавиться: ошибку не показываем."""
    title_id = _title(990001)
    calls: list[tuple] = []
    state = {"lookups": 0}

    class FakeRadarr:
        enabled = True

        def movie_info(self, tmdb_id):
            state["lookups"] += 1
            # сначала «ещё нет», после ошибки — уже есть
            if state["lookups"] == 1:
                return None
            return {"id": 5, "qualityProfileId": 1}

        def add_movie(self, payload, *, quality_profile_id):
            raise UpstreamError("radarr", "upstream 500", status=500)

        def update_movie(self, movie_id, *, quality_profile_id):
            calls.append(("update", movie_id, quality_profile_id))
            return {}

        def search_movie(self, movie_id):
            calls.append(("search", movie_id))

    monkeypatch.setattr(service, "get_settings", lambda: FakeSettings())
    monkeypatch.setattr(service, "radarr", lambda: FakeRadarr())

    with SessionLocal() as db:
        result = service.create(db, title_id=title_id, target="radarr", quality="4k")

    assert result.external_id == "5"
    assert result.quality == "4k"
    assert result.status == "searching"
    assert calls == [("update", 5, 4), ("search", 5)]
    assert _requests_count(title_id) == 1


def test_sonarr_lost_response_recovers_existing_series(monkeypatch):
    title_id = _title(990002, media_type="tv")
    calls: list[tuple] = []
    state = {"lookups": 0}

    class FakeTmdb:
        def external_ids(self, tmdb_id, media_type):
            return {"tvdb_id": 4242}

    class FakeSonarr:
        enabled = True

        def find_by_tvdb(self, tvdb_id):
            state["lookups"] += 1
            if state["lookups"] == 1:
                return None
            return {"id": 9, "qualityProfileId": 2}

        def add_series(self, payload, *, quality_profile_id):
            raise UpstreamError("sonarr", "network error", status=None)

        def update_series(self, series):
            calls.append(("update", series["id"], series["qualityProfileId"]))
            return series

        def search_series(self, series_id):
            calls.append(("search", series_id))

    monkeypatch.setattr(service, "get_settings", lambda: FakeSettings())
    monkeypatch.setattr(service, "sonarr", lambda: FakeSonarr())
    monkeypatch.setattr(service, "tmdb", lambda: FakeTmdb())

    with SessionLocal() as db:
        result = service.create(db, title_id=title_id, target="sonarr", quality="4k")

    assert result.external_id == "9"
    assert result.status == "searching"
    assert calls == [("update", 9, 5), ("search", 9)]
    assert _requests_count(title_id) == 1


def test_error_without_created_movie_is_still_an_error(monkeypatch):
    title_id = _title(990003)

    class FakeRadarr:
        enabled = True

        def movie_info(self, tmdb_id):
            return None

        def add_movie(self, payload, *, quality_profile_id):
            raise UpstreamError("radarr", "invalid root folder", status=400)

    monkeypatch.setattr(service, "get_settings", lambda: FakeSettings())
    monkeypatch.setattr(service, "radarr", lambda: FakeRadarr())

    with SessionLocal() as db, pytest.raises(UpstreamError):
        service.create(db, title_id=title_id, target="radarr", quality="4k")

    assert _requests_count(title_id) == 0  # резерв снят
