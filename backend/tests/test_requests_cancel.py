from __future__ import annotations

from app.db import SessionLocal
from app.models import MediaRequest


def _title_id(client) -> str:
    results = client.get(
        "/api/search", params={"q": "Оппенгеймер", "scope": "all"}
    ).json()["results"]
    return results[0]["title_id"]


def test_cancel_request_marks_cancelled_and_hides_from_pending(client):
    title_id = _title_id(client)
    created = client.post(
        "/api/requests", json={"title_id": title_id, "target": "radarr"}
    ).json()
    request_id = created["id"]

    pending = client.get("/api/downloads/pending").json()
    assert any(item["id"] == request_id for item in pending)

    response = client.post(f"/api/requests/{request_id}/cancel")
    assert response.status_code == 200
    assert response.json()["status"] == "cancelled"

    pending = client.get("/api/downloads/pending").json()
    assert not any(item["id"] == request_id for item in pending)

    events = client.get(f"/api/requests/{request_id}/events").json()
    assert events[-1]["status"] == "cancelled"


def test_cancel_removes_movie_from_radarr(client, monkeypatch):
    from app.services.radarr import RadarrClient

    calls: list[int] = []
    monkeypatch.setattr(
        RadarrClient,
        "delete_movie",
        lambda self, movie_id, **kwargs: calls.append(movie_id),
    )

    title_id = _title_id(client)
    created = client.post(
        "/api/requests", json={"title_id": title_id, "target": "radarr"}
    ).json()
    request_id = created["id"]

    # в mock-режиме external_id нечисловой — ставим настоящий id Radarr
    with SessionLocal() as db:
        row = db.get(MediaRequest, request_id)
        row.external_id = "5"
        db.commit()

    assert client.post(f"/api/requests/{request_id}/cancel").status_code == 200
    assert calls == [5]


def test_cancel_unknown_request_returns_404(client):
    assert client.post("/api/requests/missing/cancel").status_code == 404


def test_cancel_pending_series_hides_it_from_pending(client, db):
    """Сериал из Sonarr приходит с id `series-<id>`, а не id заявки."""
    from app.config import get_settings
    from app.models import SeriesFollow

    db.add(
        SeriesFollow(
            user_id=get_settings().default_user_id,
            tmdb_id=777,
            sonarr_id=30,
            title="Тестовый сериал",
            quality="1080p",
            follow=True,
        )
    )
    db.commit()

    response = client.post("/api/requests/series-30/cancel")
    assert response.status_code == 200
    assert response.json() is None

    db.expire_all()
    assert db.query(SeriesFollow).filter(SeriesFollow.tmdb_id == 777).first() is None
    assert not any(item["tmdb_id"] == 777 for item in client.get("/api/series/follows").json())
    assert client.get("/api/series/777/seasons").status_code == 404


def test_cancel_pending_series_calls_sonarr(monkeypatch):
    """В рабочем режиме сериал снимается с мониторинга в Sonarr."""
    from app.config import get_settings
    from app.models import SeriesFollow
    from app.services import series as module

    db = SessionLocal()
    calls: list[int] = []

    class FakeSonarr:
        def delete_series(self, series_id: int, **kwargs) -> None:
            calls.append(series_id)

    class FakeSettings:
        is_mock = False

    monkeypatch.setattr(module, "get_settings", lambda: FakeSettings())
    monkeypatch.setattr(module, "sonarr", lambda: FakeSonarr())
    try:
        user_id = get_settings().default_user_id
        # пользователь создаётся на старте приложения; здесь client не поднят
        from app.models import User

        with SessionLocal() as setup:
            setup.add(User(id=user_id, name="local"))
            setup.commit()
        db.add(
            SeriesFollow(
                user_id=user_id,
                tmdb_id=778,
                sonarr_id=31,
                title="Тестовый сериал",
                quality="1080p",
                follow=True,
            )
        )
        db.commit()

        assert module.cancel_request(db, user_id=user_id, sonarr_id=31)
        assert calls == [31]
        db.expire_all()
        assert db.query(SeriesFollow).filter(SeriesFollow.tmdb_id == 778).first() is None
    finally:
        db.close()


def test_radarr_delete_movie_keeps_files(monkeypatch):
    from app.services import radarr as module

    calls: dict = {}

    class FakeHttp:
        def request(self, service, method, url, **kwargs):
            calls.update(service=service, method=method, url=url, **kwargs)
            return None

    monkeypatch.setattr(module, "get_http", lambda: FakeHttp())
    client = module.RadarrClient()
    client.mock = False
    client.enabled = True
    client.delete_movie(7)

    assert calls["method"] == "DELETE"
    assert calls["url"].endswith("/api/v3/movie/7")
    assert calls["params"] == {
        "deleteFiles": "false",
        "addImportExclusion": "false",
    }


def test_sonarr_delete_series_keeps_files(monkeypatch):
    from app.services import sonarr as module

    calls: dict = {}

    class FakeHttp:
        def request(self, service, method, url, **kwargs):
            calls.update(service=service, method=method, url=url, **kwargs)
            return None

    monkeypatch.setattr(module, "get_http", lambda: FakeHttp())
    client = module.SonarrClient()
    client.mock = False
    client.enabled = True
    client.delete_series(3)

    assert calls["method"] == "DELETE"
    assert calls["url"].endswith("/api/v3/series/3")
    assert calls["params"] == {
        "deleteFiles": "false",
        "addImportListExclusion": "false",
    }


def test_delete_cancelled_request_removes_it_and_events(client):
    title_id = _title_id(client)
    created = client.post(
        "/api/requests", json={"title_id": title_id, "target": "radarr"}
    ).json()
    request_id = created["id"]
    client.post(f"/api/requests/{request_id}/cancel")

    response = client.delete(f"/api/requests/{request_id}")
    assert response.status_code == 204
    assert client.get(f"/api/requests/{request_id}").status_code == 404
    # история событий уходит вместе с заявкой
    assert client.get(f"/api/requests/{request_id}/events").status_code == 404


def test_delete_active_request_is_rejected(client):
    title_id = _title_id(client)
    created = client.post(
        "/api/requests", json={"title_id": title_id, "target": "radarr"}
    ).json()
    response = client.delete(f"/api/requests/{created['id']}")
    assert response.status_code == 409
    assert client.get(f"/api/requests/{created['id']}").status_code == 200


def test_delete_cancelled_request_keeps_pack_downloads(client):
    """Пак-загрузка переживает удаление заявки, но отвязывается от неё."""
    from app.db import SessionLocal
    from app.models import PackDownload, MediaRequest

    title_id = _title_id(client)
    created = client.post(
        "/api/requests", json={"title_id": title_id, "target": "radarr"}
    ).json()
    request_id = created["id"]
    client.post(f"/api/requests/{request_id}/cancel")

    with SessionLocal() as db:
        request = db.get(MediaRequest, request_id)
        db.add(
            PackDownload(
                request_id=request_id,
                title_id=title_id,
                tmdb_id=1,
                torrent_hash="hash-" + request_id[:8],
                torrent_name="pack",
            )
        )
        db.commit()
        assert request is not None

    assert client.delete(f"/api/requests/{request_id}").status_code == 204
    with SessionLocal() as db:
        rows = db.query(PackDownload).filter(PackDownload.torrent_hash == "hash-" + request_id[:8]).all()
        assert len(rows) == 1 and rows[0].request_id is None
