from __future__ import annotations

import pytest

from app.db import SessionLocal
from app.models import Event, MediaRequest, Title
from app.services import requests as service


class FakeSettings:
    """Настройки без mock-режима, чтобы проверять реальные вызовы."""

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


def _open_request(
    title_id: str,
    *,
    target: str = "radarr",
    quality: str = "1080p",
    external_id: str | None = None,
) -> str:
    with SessionLocal() as db:
        row = MediaRequest(
            title_id=title_id,
            target=target,
            quality=quality,
            external_id=external_id,
            status="requested",
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return row.id


def _forbid(*_args, **_kwargs):
    raise AssertionError("внешний сервис не должен вызываться")


def test_upgrade_movie_changes_profile_and_search(monkeypatch):
    title_id = _title(880001)
    existing_id = _open_request(title_id, target="radarr")
    calls: list[tuple] = []

    class FakeRadarr:
        enabled = True

        def movie_info(self, tmdb_id):
            return {"id": 55, "qualityProfileId": 1}

        def update_movie(self, movie_id, *, quality_profile_id):
            calls.append(("update", movie_id, quality_profile_id))
            return {}

        def search_movie(self, movie_id):
            calls.append(("search", movie_id))

        def add_movie(self, *args, **kwargs):
            raise AssertionError("фильм уже в Radarr — add_movie не нужен")

    monkeypatch.setattr(service, "get_settings", lambda: FakeSettings())
    monkeypatch.setattr(service, "radarr", lambda: FakeRadarr())

    with SessionLocal() as db:
        result = service.create(
            db, title_id=title_id, target="radarr", quality="4k", upgrade=True
        )

    assert result.id == existing_id
    assert result.quality == "4k"
    assert result.status == "searching"
    assert result.external_id == "55"
    assert calls == [("update", 55, 4), ("search", 55)]


def _fake_jellyfin(quality: str | None, tmdb_id: int = 880010):
    class FakeJellyfin:
        def library(self):
            return {tmdb_id: {"quality": quality}} if quality else {}

    return FakeJellyfin()


def test_upgrade_available_request_when_library_lower(monkeypatch):
    """Заявка available, а в медиатеке 720p: «Запросить лучшее» должно искать."""
    title_id = _title(880010)
    existing_id = _open_request(title_id, target="radarr", quality="1080p")
    with SessionLocal() as db:
        db.get(MediaRequest, existing_id).status = "available"
        db.commit()
    calls: list[tuple] = []

    class FakeRadarr:
        enabled = True

        def movie_info(self, tmdb_id):
            return {"id": 77, "qualityProfileId": 1}

        def update_movie(self, movie_id, *, quality_profile_id):
            calls.append(("update", movie_id, quality_profile_id))

        def search_movie(self, movie_id):
            calls.append(("search", movie_id))

    monkeypatch.setattr(service, "get_settings", lambda: FakeSettings())
    monkeypatch.setattr(service, "radarr", lambda: FakeRadarr())
    monkeypatch.setattr(service, "jellyfin", lambda: _fake_jellyfin("720p"))

    with SessionLocal() as db:
        result = service.create(
            db, title_id=title_id, target="radarr", quality="1080p", upgrade=True
        )

    assert result.status == "searching"
    assert calls == [("update", 77, 1), ("search", 77)]


def test_upgrade_available_request_when_library_same_quality(monkeypatch):
    """В медиатеке уже 1080p — повторный апгрейд до 1080p ничего не делает."""
    title_id = _title(880011)
    existing_id = _open_request(title_id, target="radarr", quality="1080p")
    with SessionLocal() as db:
        db.get(MediaRequest, existing_id).status = "available"
        db.commit()
    monkeypatch.setattr(service, "get_settings", lambda: FakeSettings())
    monkeypatch.setattr(service, "radarr", _forbid)
    monkeypatch.setattr(service, "jellyfin", lambda: _fake_jellyfin("1080p", 880011))

    with SessionLocal() as db:
        result = service.create(
            db, title_id=title_id, target="radarr", quality="1080p", upgrade=True
        )

    assert result.status == "available"


def test_quality_rank_handles_hdr_label():
    assert service._quality_rank("4K HDR") == 3
    assert service._quality_rank("1080p") == 2
    assert service._quality_rank("720p") == 1


def test_upgrade_does_not_downgrade(monkeypatch):
    title_id = _title(880002)
    _open_request(title_id, target="radarr", quality="4k")
    monkeypatch.setattr(service, "get_settings", lambda: FakeSettings())
    monkeypatch.setattr(service, "radarr", _forbid)

    with SessionLocal() as db:
        result = service.create(
            db, title_id=title_id, target="radarr", quality="1080p", upgrade=True
        )

    assert result.quality == "4k"
    assert result.status == "requested"


def test_upgrade_series_changes_profile_and_search(monkeypatch):
    title_id = _title(880003, media_type="tv")
    _open_request(title_id, target="sonarr", external_id="1")
    calls: list[tuple] = []

    class FakeSonarr:
        enabled = True

        def series_detail(self, series_id):
            return {"id": series_id, "qualityProfileId": 2}

        def update_series(self, series):
            calls.append(("update", series["id"], series["qualityProfileId"]))
            return series

        def search_series(self, series_id):
            calls.append(("search", series_id))

    monkeypatch.setattr(service, "get_settings", lambda: FakeSettings())
    monkeypatch.setattr(service, "sonarr", lambda: FakeSonarr())

    with SessionLocal() as db:
        result = service.create(
            db, title_id=title_id, target="sonarr", quality="4k", upgrade=True
        )
        events = db.query(Event).filter_by(request_id=result.id).all()

    assert result.quality == "4k"
    assert calls == [("update", 1, 5), ("search", 1)]
    assert any(e.payload_json.get("upgrade") for e in events)


def test_jellyseerr_upgrade_only_records_quality(monkeypatch):
    """Jellyseerr не подключён: качество сохраняем, внешних вызовов нет."""
    title_id = _title(880004)
    existing_id = _open_request(title_id, target="jellyseerr", quality="1080p")
    monkeypatch.setattr(service, "get_settings", lambda: FakeSettings())
    monkeypatch.setattr(service, "jellyseerr", _forbid)
    monkeypatch.setattr(service, "radarr", _forbid)
    monkeypatch.setattr(service, "sonarr", _forbid)

    with SessionLocal() as db:
        result = service.create(
            db, title_id=title_id, target="jellyseerr", quality="4k", upgrade=True
        )

    assert result.id == existing_id
    assert result.quality == "4k"
    assert result.status == "requested"  # статус не подменяем на «ищем»


def test_new_request_stores_requested_quality(monkeypatch):
    title_id = _title(880005)
    monkeypatch.setattr(service, "get_settings", lambda: FakeSettings())

    class FakeRadarr:
        enabled = True

        def movie_info(self, tmdb_id):
            return None

        def add_movie(self, payload, *, quality_profile_id):
            assert quality_profile_id == 4
            return {"id": 77}

    monkeypatch.setattr(service, "radarr", lambda: FakeRadarr())

    with SessionLocal() as db:
        result = service.create(
            db, title_id=title_id, target="radarr", quality="4k", upgrade=True
        )

    assert result.quality == "4k"
    assert result.status == "requested"
    assert result.external_id == "77"


def test_upgrade_without_open_request_searches_existing_movie(monkeypatch):
    """Фильм уже в Radarr, заявки нет: добавлять заново не нужно."""
    title_id = _title(880006)
    calls: list[tuple] = []

    class FakeRadarr:
        enabled = True

        def movie_info(self, tmdb_id):
            return {"id": 66, "qualityProfileId": 1}

        def update_movie(self, movie_id, *, quality_profile_id):
            calls.append(("update", movie_id, quality_profile_id))
            return {}

        def search_movie(self, movie_id):
            calls.append(("search", movie_id))

        def add_movie(self, *args, **kwargs):
            raise AssertionError("фильм уже в Radarr — add_movie не нужен")

    monkeypatch.setattr(service, "get_settings", lambda: FakeSettings())
    monkeypatch.setattr(service, "radarr", lambda: FakeRadarr())

    with SessionLocal() as db:
        result = service.create(
            db, title_id=title_id, target="radarr", quality="4k", upgrade=True
        )

    assert calls == [("update", 66, 4), ("search", 66)]
    assert result.status == "searching"
    assert result.quality == "4k"


def test_upgrade_error_keeps_request_unchanged(monkeypatch):
    title_id = _title(880007)
    existing_id = _open_request(title_id, target="radarr")

    class BrokenRadarr:
        enabled = True

        def movie_info(self, tmdb_id):
            raise RuntimeError("radarr down")

    monkeypatch.setattr(service, "get_settings", lambda: FakeSettings())
    monkeypatch.setattr(service, "radarr", lambda: BrokenRadarr())

    with SessionLocal() as db, pytest.raises(Exception):
        service.create(
            db, title_id=title_id, target="radarr", quality="4k", upgrade=True
        )

    with SessionLocal() as db:
        row = db.get(MediaRequest, existing_id)
    assert row is not None
    assert row.quality == "1080p"
    assert row.status == "requested"
