from __future__ import annotations

from app.models import Title


def _title(db, tmdb_id: int = 555) -> None:
    db.add(Title(tmdb_id=tmdb_id, media_type="tv", title="Тестовый сериал", year=2024))
    db.commit()


def test_series_request_creates_follow(client, db):
    _title(db)
    response = client.post(
        "/api/series/555/request",
        json={"seasons": [1, 2], "quality": "1080p", "follow": True},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["tmdb_id"] == 555
    assert payload["quality"] == "1080p"
    assert payload["follow"] is True
    assert [item["season"] for item in payload["seasons"]] == [1, 2]

    follows = client.get("/api/series/follows").json()
    assert [item["tmdb_id"] for item in follows] == [555]


def test_series_follow_toggle_and_season_delete(client, db):
    _title(db)
    client.post(
        "/api/series/555/request",
        json={"seasons": [1, 2], "quality": "1080p", "follow": True},
    )

    toggled = client.post("/api/series/555/follow", json={"follow": False})
    assert toggled.status_code == 200
    assert toggled.json()["follow"] is False

    deleted = client.post("/api/series/555/seasons/2/delete")
    assert deleted.status_code == 200
    assert deleted.json()["deleted_files"] == 0

    view = client.get("/api/series/555/seasons").json()
    states = {item["season"]: item["state"] for item in view["seasons"]}
    assert states[1] == "selected"
    assert states[2] == "deleted"


def test_series_unknown_follow_returns_404(client):
    assert client.post("/api/series/999/follow", json={"follow": False}).status_code == 404
    assert client.get("/api/series/999/seasons").status_code == 404


def test_series_new_only_has_no_selected_seasons(client, db):
    _title(db)
    response = client.post(
        "/api/series/555/request",
        json={"seasons": [], "quality": "1080p", "follow": True, "new_only": True},
    )
    assert response.status_code == 200
    assert response.json()["seasons"] == []


def test_series_request_with_specific_episodes(client, db):
    _title(db)
    response = client.post(
        "/api/series/555/request",
        json={
            "seasons": [2],
            "episodes": [{"season": 2, "episode": 3}, {"season": 2, "episode": 5}],
            "quality": "1080p",
            "follow": True,
        },
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["seasons"][0]["season"] == 2
    assert payload["seasons"][0]["episodes"] == [3, 5]

    view = client.get("/api/series/555/seasons").json()
    assert view["seasons"][0]["selected_episodes"] == [3, 5]


def test_season_episodes_include_library_and_watch_state(client, monkeypatch):
    from app.routers import search

    class FakeJellyfin:
        def series_episodes(self, _tmdb_id: int) -> dict:
            return {
                "1:1": {
                    "in_library": True,
                    "watched": True,
                    "progress": 1.0,
                },
                "1:2": {
                    "in_library": True,
                    "watched": False,
                    "progress": 0.4,
                },
            }

    monkeypatch.setattr(search, "jellyfin", lambda: FakeJellyfin())
    data = client.get("/api/titles/95396/season/1").json()
    first, second = data[0], data[1]
    assert first["in_library"] is True and first["watched"] is True
    assert second["progress"] == 0.4
    assert data[-1]["in_library"] is False and data[-1]["progress"] is None


def test_download_single_episode_in_mock(client, db):
    _title(db)
    response = client.post("/api/series/555/episodes/2/4/download")
    assert response.status_code == 200
    payload = response.json()
    assert payload["episode"] == {"season": 2, "episode": 4}
    assert payload["seasons"][0]["season"] == 2
    assert payload["seasons"][0]["episodes"] == [4]


def test_request_adds_seasons_without_losing_previous(client, db):
    _title(db)
    first = client.post(
        "/api/series/555/request",
        json={"seasons": [1], "quality": "1080p", "follow": True},
    ).json()
    assert [item["season"] for item in first["seasons"]] == [1]

    second = client.post(
        "/api/series/555/request",
        json={"seasons": [3], "quality": "1080p", "follow": True},
    ).json()
    assert [item["season"] for item in second["seasons"]] == [1, 3]


def test_new_only_keeps_already_selected_seasons(client, db):
    _title(db)
    client.post(
        "/api/series/555/request",
        json={"seasons": [2], "quality": "1080p", "follow": True},
    )
    payload = client.post(
        "/api/series/555/request",
        json={"seasons": [], "quality": "1080p", "follow": True, "new_only": True},
    ).json()
    assert [item["season"] for item in payload["seasons"]] == [2]


def test_season_monitor_toggle(client, db):
    _title(db)
    client.post(
        "/api/series/555/request",
        json={"seasons": [1], "quality": "1080p", "follow": True},
    )
    enabled = client.post(
        "/api/series/555/seasons/2/monitor", json={"monitored": True}
    ).json()
    assert [item["season"] for item in enabled["seasons"]] == [1, 2]
    assert enabled["state"] in ("requested", "searching")

    disabled = client.post(
        "/api/series/555/seasons/1/monitor", json={"monitored": False}
    ).json()
    states = {item["season"]: item["state"] for item in disabled["seasons"]}
    assert states[1] == "deleted"
    assert states[2] == "selected"


def test_follow_reports_library_quality_and_upgrade(client, db, monkeypatch):
    from app.services import series as service

    class FakeJellyfin:
        def library(self) -> dict:
            return {555: {"quality": "720p"}}

    monkeypatch.setattr(service, "jellyfin", lambda: FakeJellyfin())
    _title(db)
    payload = client.post(
        "/api/series/555/request",
        json={"seasons": [1], "quality": "1080p", "follow": True},
    ).json()
    assert payload["library_quality"] == "720p"
    assert payload["upgrade"] is True

    follows = client.get("/api/series/follows").json()
    assert follows[0]["library_quality"] == "720p"
    assert follows[0]["upgrade"] is True

    view = client.get("/api/series/555/seasons").json()
    assert view["library_quality"] == "720p"
    assert view["upgrade"] is True


def test_follow_matching_library_has_no_upgrade(client, db, monkeypatch):
    from app.services import series as service

    class FakeJellyfin:
        def library(self) -> dict:
            return {555: {"quality": "1080p"}}

    monkeypatch.setattr(service, "jellyfin", lambda: FakeJellyfin())
    _title(db)
    payload = client.post(
        "/api/series/555/request",
        json={"seasons": [1], "quality": "1080p", "follow": True},
    ).json()
    assert payload["library_quality"] == "1080p"
    assert payload["upgrade"] is False


def test_follow_without_library_entry_has_no_upgrade(client, db, monkeypatch):
    from app.services import series as service

    class FakeJellyfin:
        def library(self) -> dict:
            return {}

    monkeypatch.setattr(service, "jellyfin", lambda: FakeJellyfin())
    _title(db)
    payload = client.post(
        "/api/series/555/request",
        json={"seasons": [1], "quality": "1080p", "follow": True},
    ).json()
    assert payload["library_quality"] is None
    assert payload["upgrade"] is False
