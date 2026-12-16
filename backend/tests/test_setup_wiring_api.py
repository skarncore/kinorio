from __future__ import annotations

from app.config import get_settings

HEADERS = {"X-Setup-Token": "test-setup-token"}


def _fresh(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "tmdb_api_key", "")
    monkeypatch.setattr(settings, "tmdb_access_token", "")
    monkeypatch.setattr(settings, "setup_token", "test-setup-token")
    return settings


def _connect(client, service_id: str):
    response = client.patch(
        f"/api/settings/services/{service_id}",
        json={
            "url": f"http://192.0.2.{len(service_id)}:7878",
            "api_key": f"{service_id}-api-key",
        },
    )
    assert response.status_code == 200


def test_arr_admin_applies_forms_auth_and_saves_credentials(client, monkeypatch):
    _fresh(monkeypatch)
    from app.routers import setup as setup_router

    _connect(client, "radarr")
    calls = []

    def fake_apply(username, password):
        calls.append((username, password))
        return [
            {
                "id": "arr-auth:radarr",
                "title": "Radarr",
                "service": "radarr",
                "status": "ok",
                "message": "включён вход",
            },
            {
                "id": "arr-auth:prowlarr",
                "title": "Prowlarr",
                "service": "prowlarr",
                "status": "skipped",
                "message": "сервис не настроен",
            },
        ]

    monkeypatch.setattr(setup_router.arr_auth, "apply_admin", fake_apply)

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
    assert radarr["web_auth_enabled"] is True
    assert "strong-password" not in str(data)


def test_arr_admin_does_not_save_when_apply_failed(client, monkeypatch):
    _fresh(monkeypatch)
    from app.routers import setup as setup_router

    _connect(client, "radarr")
    monkeypatch.setattr(
        setup_router.arr_auth,
        "apply_admin",
        lambda username, password: [
            {
                "id": "arr-auth:radarr",
                "title": "Radarr",
                "service": "radarr",
                "status": "error",
                "message": "network error",
            }
        ],
    )

    response = client.post(
        "/api/setup/arr-admin",
        json={"username": "owner", "password": "strong-password"},
        headers=HEADERS,
    )

    assert response.status_code == 200
    data = response.json()
    assert data["saved"] is False
    radarr = next(item for item in data["state"]["services"] if item["id"] == "radarr")
    assert radarr["web_password_set"] is False
    assert radarr["web_auth_enabled"] is False


def test_arr_admin_rejects_weak_password(client, monkeypatch):
    _fresh(monkeypatch)

    response = client.post(
        "/api/setup/arr-admin",
        json={"username": "owner", "password": "admin"},
        headers=HEADERS,
    )

    assert response.status_code == 400
    assert "пароль" in response.json()["detail"].lower()


def test_settings_patch_does_not_apply_arr_auth_silently(client, monkeypatch):
    _fresh(monkeypatch)
    from app.routers import settings as settings_router

    calls = []
    monkeypatch.setattr(
        settings_router.arr_auth,
        "apply_admin",
        lambda *args, **kwargs: calls.append((args, kwargs)) or [],
    )
    _connect(client, "radarr")

    response = client.patch(
        "/api/settings/services/radarr",
        json={"web_username": "owner", "web_password": "strong-password"},
    )

    assert response.status_code == 200
    assert calls == []
    radarr = next(
        item for item in response.json()["services"] if item["id"] == "radarr"
    )
    assert radarr["web_password_set"] is True
    assert radarr["web_auth_enabled"] is False


def test_settings_arr_auth_applies_explicitly_to_configured(client, monkeypatch):
    _fresh(monkeypatch)
    from app.routers import settings as settings_router

    _connect(client, "radarr")
    calls = []

    def fake_apply(username, password):
        calls.append((username, password))
        return [
            {
                "id": "arr-auth:radarr",
                "title": "Radarr",
                "service": "radarr",
                "status": "ok",
                "message": "включён вход",
            }
        ]

    monkeypatch.setattr(settings_router.arr_auth, "apply_admin", fake_apply)

    response = client.post(
        "/api/settings/arr-auth",
        json={"username": "owner", "password": "strong-password"},
    )

    assert response.status_code == 200
    data = response.json()
    assert calls == [("owner", "strong-password")]
    assert data["saved"] is True
    radarr = next(item for item in data["services"] if item["id"] == "radarr")
    assert radarr["web_auth_enabled"] is True
    assert radarr["web_username"] == "owner"
    assert "strong-password" not in str(data)


def test_setup_wire_runs_in_mock_and_complete_skips_webhooks(client, monkeypatch):
    _fresh(monkeypatch)
    from app.routers import setup as setup_router

    response = client.post("/api/setup/wire", headers=HEADERS)
    assert response.status_code == 200
    data = response.json()
    assert data["ok"] is True
    assert data["items"][0]["status"] == "skipped"

    calls = []
    monkeypatch.setattr(
        setup_router.local_wiring,
        "run",
        lambda *args, **kwargs: calls.append(1) or {"ok": True, "items": []},
    )
    from app.services import webhook_setup

    monkeypatch.setattr(
        webhook_setup, "ensure", lambda base: calls.append(2) or []
    )
    completed = client.post("/api/setup/complete", headers=HEADERS)
    assert completed.status_code == 200
    assert calls == []
