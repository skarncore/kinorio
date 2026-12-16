from __future__ import annotations

from app.models import Title


class FakeSettings:
    is_mock = False
    radarr_quality_profile_id = 7
    radarr_quality_profile_4k_id = 8
    radarr_quality_profile_animation_id = 9
    radarr_quality_profile_animation_4k_id = 11
    sonarr_quality_profile_id = 1
    sonarr_quality_profile_720p_id = 2
    sonarr_quality_profile_4k_id = 3


def _title(genres: list[dict]) -> Title:
    return Title(tmdb_id=808, media_type="movie", title="Shrek", genres_json=genres)


CARTOON = [{"id": 16}]
ACTION = [{"id": 28}]


def test_cartoon_uses_animation_profile(monkeypatch):
    from app.services import requests as service

    monkeypatch.setattr(service, "get_settings", lambda: FakeSettings())
    assert service._radarr_profile("1080p", _title(CARTOON)) == 9


def test_cartoon_4k_uses_animation_4k(monkeypatch):
    from app.services import requests as service

    monkeypatch.setattr(service, "get_settings", lambda: FakeSettings())
    assert service._radarr_profile("4k", _title(CARTOON)) == 11


def test_cartoon_4k_falls_back_to_general_4k(monkeypatch):
    from app.services import requests as service

    class NoAnimation4k(FakeSettings):
        radarr_quality_profile_animation_4k_id = 0

    monkeypatch.setattr(service, "get_settings", lambda: NoAnimation4k())
    assert service._radarr_profile("4k", _title(CARTOON)) == 8


def test_live_action_uses_general_profiles(monkeypatch):
    from app.services import requests as service

    monkeypatch.setattr(service, "get_settings", lambda: FakeSettings())
    assert service._radarr_profile("1080p", _title(ACTION)) == 7
    assert service._radarr_profile("4k", _title(ACTION)) == 8
    assert service._radarr_profile("1080p") == 7


def test_animation_profiles_can_be_disabled(monkeypatch):
    from app.services import requests as service

    class NoAnimation(FakeSettings):
        radarr_quality_profile_animation_id = 0
        radarr_quality_profile_animation_4k_id = 0

    monkeypatch.setattr(service, "get_settings", lambda: NoAnimation())
    assert service._radarr_profile("1080p", _title(CARTOON)) == 7
    assert service._radarr_profile("4k", _title(CARTOON)) == 8


def test_animation_profile_is_exposed_in_settings(client):
    data = client.get("/api/settings/downloads").json()
    assert "radarr_animation" in data["profiles"]
    assert "radarr_animation_4k" in data["profiles"]


def test_animation_profile_can_be_saved(client):
    data = client.get("/api/settings/downloads").json()
    profiles = {
        **data["profiles"],
        "radarr_animation": 9,
        "radarr_animation_4k": 11,
    }
    response = client.patch(
        "/api/settings/downloads",
        json={"movie": data["movie"], "series": data["series"], "profiles": profiles},
    )
    assert response.status_code == 200
    assert response.json()["profiles"]["radarr_animation"] == 9
    assert response.json()["profiles"]["radarr_animation_4k"] == 11


def test_download_apply_saves_animation_profile_ids(client, monkeypatch):
    from app.routers import settings as router

    plans = {
        "movie_animation_1080p": {"service": "radarr", "id": 9},
        "movie_animation_4k": {"service": "radarr", "id": 11},
    }
    monkeypatch.setattr(router.arr_profiles, "plan_all", lambda: plans)
    monkeypatch.setattr(
        router.arr_profiles,
        "apply_plan",
        lambda plan: {"id": plan["id"], "name": "profile"},
    )

    response = client.post("/api/settings/downloads/apply")
    assert response.status_code == 200
    profiles = response.json()["profiles"]
    assert profiles["radarr_animation"] == 9
    assert profiles["radarr_animation_4k"] == 11


def test_exclude_3d_setting_defaults_and_saves(client):
    data = client.get("/api/settings/downloads").json()
    assert data["exclude_3d"] is True

    response = client.patch(
        "/api/settings/downloads",
        json={
            "movie": data["movie"],
            "series": data["series"],
            "profiles": data["profiles"],
            "exclude_3d": False,
        },
    )
    assert response.status_code == 200
    assert response.json()["exclude_3d"] is False


def test_download_apply_returns_failed_with_profiles(client, monkeypatch):
    from app.routers import settings as router

    monkeypatch.setattr(
        router.arr_profiles,
        "apply_all",
        lambda _db: {
            "applied": {},
            "failed": {"movie_1080p": "radarr: boom"},
        },
    )

    response = client.post("/api/settings/downloads/apply")

    assert response.status_code == 200
    data = response.json()
    assert data["applied"] == {}
    assert data["failed"] == {"movie_1080p": "radarr: boom"}
    assert "radarr" in data["profiles"]
