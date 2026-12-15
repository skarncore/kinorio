from __future__ import annotations

from app.config import get_settings

HEADERS = {"X-Setup-Token": "test-setup-token"}


def _fresh(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "tmdb_api_key", "")
    monkeypatch.setattr(settings, "tmdb_access_token", "")
    monkeypatch.setattr(settings, "setup_token", "test-setup-token")
    return settings


def test_arr_admin_applies_forms_auth_and_saves_credentials(client, monkeypatch):
    _fresh(monkeypatch)
    from app.routers import setup as setup_router

    calls = []

    def fake_apply(username, password):
        calls.append((username, password))
        return [
            {"id": "arr-auth:radarr", "title": "Radarr", "status": "ok", "message": ""}
        ]

    monkeypatch.setattr(setup_router.arr_auth, "apply_admin", fake_apply)
    saved = client.patch(
        "/api/settings/services/radarr",
        json={"url": "http://192.0.2.30:7878", "api_key": "radarr-api-key"},
    )
    assert saved.status_code == 200

    response = client.post(
        "/api/setup/arr-admin",
        json={"username": "owner", "password": "strong-password"},
        headers=HEADERS,
    )

    assert response.status_code == 200
    data = response.json()
    assert calls == [("owner", "strong-password")]
    assert data["saved"] is True
    radarr = next(item for item in data["state"]["services"] if item["id"] == "radarr")
    assert radarr["web_username"] == "owner"
    assert radarr["web_password_set"] is True
    assert "strong-password" not in str(data)


def test_arr_admin_rejects_weak_password(client, monkeypatch):
    _fresh(monkeypatch)

    response = client.post(
        "/api/setup/arr-admin",
        json={"username": "owner", "password": "admin"},
        headers=HEADERS,
    )

    assert response.status_code == 400
    assert "пароль" in response.json()["detail"].lower()


def test_settings_patch_applies_arr_auth_for_one_service(client, monkeypatch):
    _fresh(monkeypatch)
    from app.routers import settings as settings_router

    calls = []

    def fake_apply(username, password, *, services=None):
        calls.append((username, password, services))
        return [
            {"id": "arr-auth:radarr", "title": "Radarr", "status": "ok", "message": ""}
        ]

    monkeypatch.setattr(settings_router.arr_auth, "apply_admin", fake_apply)

    response = client.patch(
        "/api/settings/services/radarr",
        json={"web_username": "owner", "web_password": "strong-password"},
    )

    assert response.status_code == 200
    data = response.json()
    assert calls == [("owner", "strong-password", ("radarr",))]
    assert data["auth"][0]["status"] == "ok"
    assert "strong-password" not in str(data)


def test_setup_wire_runs_in_mock_with_report(client, monkeypatch):
    _fresh(monkeypatch)

    response = client.post("/api/setup/wire", headers=HEADERS)

    assert response.status_code == 200
    data = response.json()
    assert data["ok"] is True
    assert data["items"][0]["status"] == "skipped"
