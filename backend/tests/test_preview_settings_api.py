from __future__ import annotations

from datetime import timedelta

import pytest

from app.config import get_settings
from app.models import TitlePreview
from app.services import previews
from app.utils import utcnow


def _ready_row(tmdb_id: int, name: str, *, stamp=None) -> TitlePreview:
    now = stamp or utcnow()
    return TitlePreview(
        tmdb_id=tmdb_id,
        media_type="movie",
        status="ready",
        file_name=name,
        fingerprint=f"fp-{tmdb_id}",
        manifest_json={},
        source_key=f"k-{tmdb_id}",
        updated_at=now,
    )


def test_preview_settings_view_reports_usage(client, tmp_path, monkeypatch):
    directory = tmp_path / "previews"
    directory.mkdir()
    (directory / "movie-1.mp4").write_bytes(b"x" * 1024)
    monkeypatch.setattr(previews, "previews_dir", lambda: directory)

    payload = client.get("/api/settings/previews").json()

    assert payload["enabled"] is True
    assert payload["max_total_gb"] == 24.0
    assert payload["build_time"] == "02:30"
    assert payload["used_bytes"] == 1024
    assert payload["clips"] == 1


def test_preview_settings_patch_persists_and_reschedules(
    client, tmp_path, monkeypatch
):
    directory = tmp_path / "previews"
    directory.mkdir()
    monkeypatch.setattr(previews, "previews_dir", lambda: directory)
    calls: list[tuple[int, int]] = []
    monkeypatch.setattr(
        "app.worker.reschedule_previews",
        lambda hour, minute: calls.append((hour, minute)) or True,
    )

    response = client.patch(
        "/api/settings/previews",
        json={"enabled": False, "max_total_gb": 2, "build_time": "4:05"},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["enabled"] is False
    assert payload["max_total_gb"] == 2.0
    assert payload["build_time"] == "04:05"

    settings = get_settings()
    assert settings.preview_enabled is False
    assert settings.preview_max_total_mb == 2048
    assert settings.preview_build_time == "04:05"
    assert calls == [(4, 5)]


@pytest.mark.parametrize(
    "body",
    [
        {"build_time": "25:00"},
        {"build_time": "abc"},
        {"max_total_gb": -1},
        {"enabled": None},
    ],
)
def test_preview_settings_patch_validates(client, body):
    assert client.patch("/api/settings/previews", json=body).status_code == 400


def test_preview_settings_clear_removes_files_and_rows(
    client, db, tmp_path, monkeypatch
):
    directory = tmp_path / "previews"
    directory.mkdir()
    (directory / "movie-1.mp4").write_bytes(b"clip")
    (directory / "movie-2.mp4").write_bytes(b"clip-2")
    monkeypatch.setattr(previews, "previews_dir", lambda: directory)
    db.add(_ready_row(1, "movie-1.mp4"))
    db.add(_ready_row(2, "movie-2.mp4"))
    db.commit()

    response = client.post("/api/settings/previews/clear")

    assert response.status_code == 200
    assert response.json()["used_bytes"] == 0
    assert response.json()["clips"] == 0
    assert list(directory.iterdir()) == []
    assert db.query(TitlePreview).count() == 0


def test_disabled_previews_are_hidden_and_not_served(
    client, db, tmp_path, monkeypatch
):
    directory = tmp_path / "previews"
    directory.mkdir()
    (directory / "movie-603.mp4").write_bytes(b"0123456789")
    monkeypatch.setattr(previews, "previews_dir", lambda: directory)
    db.add(_ready_row(603, "movie-603.mp4"))
    db.commit()
    assert client.get("/api/previews/movie/603").status_code == 200

    response = client.patch("/api/settings/previews", json={"enabled": False})

    assert response.status_code == 200
    assert previews.ready_url(db, 603, "movie") is None
    assert client.get("/api/previews/movie/603").status_code == 404


def test_lowering_storage_limit_evicts_oldest_immediately(
    client, db, tmp_path, monkeypatch
):
    directory = tmp_path / "previews"
    directory.mkdir()
    (directory / "movie-701.mp4").write_bytes(b"x" * (700 * 1024))
    (directory / "movie-702.mp4").write_bytes(b"x" * (700 * 1024))
    monkeypatch.setattr(previews, "previews_dir", lambda: directory)
    db.add(_ready_row(701, "movie-701.mp4", stamp=utcnow() - timedelta(days=2)))
    db.add(_ready_row(702, "movie-702.mp4"))
    db.commit()

    response = client.patch(
        "/api/settings/previews", json={"max_total_gb": 0.001}
    )

    assert response.status_code == 200
    assert response.json()["max_total_gb"] == 0.001
    oldest = db.query(TitlePreview).filter_by(tmdb_id=701).one()
    newest = db.query(TitlePreview).filter_by(tmdb_id=702).one()
    assert oldest.status == "evicted"
    assert not (directory / "movie-701.mp4").exists()
    assert newest.status == "ready"
    assert (directory / "movie-702.mp4").exists()


def test_preview_worker_skips_queue_when_disabled(db, monkeypatch):
    from app import preview_worker

    row = TitlePreview(
        tmdb_id=900,
        media_type="movie",
        status="pending",
        source_key="k",
        manifest_json={},
    )
    db.add(row)
    db.commit()
    monkeypatch.setattr(get_settings(), "preview_enabled", False)

    assert preview_worker.run_once(db) is False
    db.refresh(row)
    assert row.status == "pending"
