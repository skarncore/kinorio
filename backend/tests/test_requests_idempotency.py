from __future__ import annotations

import pytest

from app.db import SessionLocal
from app.models import MediaRequest, Title
from app.services import requests as service


def _title(tmdb_id: int, media_type: str = "movie") -> str:
    with SessionLocal() as db:
        row = Title(tmdb_id=tmdb_id, media_type=media_type, title=f"Test {tmdb_id}")
        db.add(row)
        db.commit()
        db.refresh(row)
        return row.id


def _open_request(title_id: str) -> str:
    with SessionLocal() as db:
        row = MediaRequest(title_id=title_id, target="radarr", status="requested")
        db.add(row)
        db.commit()
        db.refresh(row)
        return row.id


def test_active_request_index_exists():
    from sqlalchemy import inspect

    from app.db import engine

    names = {item["name"] for item in inspect(engine).get_indexes("requests")}
    assert "uq_requests_active_title" in names


def test_parallel_create_returns_existing_without_second_call(monkeypatch):
    title_id = _title(777001)
    existing_id = _open_request(title_id)

    calls: list[tuple] = []

    class FakeRadarr:
        enabled = True

        def add_movie(self, *args, **kwargs):
            calls.append(args)
            return {"id": 1}

    monkeypatch.setattr(service, "radarr", lambda: FakeRadarr())

    real_find = service._find_open
    state = {"count": 0}

    def flaky_find(db, tid):
        # первый поиск «не видит» заявку — имитация гонки двух POST
        state["count"] += 1
        if state["count"] == 1:
            return None
        return real_find(db, tid)

    monkeypatch.setattr(service, "_find_open", flaky_find)

    with SessionLocal() as db:
        result = service.create(db, title_id=title_id, target="radarr")

    assert result.id == existing_id
    assert calls == []  # второго вызова в Radarr нет


def test_external_failure_releases_reservation(monkeypatch):
    title_id = _title(777002)

    class BrokenRadarr:
        enabled = True

        def add_movie(self, *args, **kwargs):
            raise RuntimeError("radarr down")

    monkeypatch.setattr(service, "radarr", lambda: BrokenRadarr())

    with SessionLocal() as db, pytest.raises(Exception):
        service.create(db, title_id=title_id, target="radarr")

    with SessionLocal() as db:
        left = db.query(MediaRequest).filter_by(title_id=title_id).count()
    assert left == 0  # резерв снят, заявка не залипла
