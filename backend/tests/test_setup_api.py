from __future__ import annotations

from app.config import get_settings

HEADERS = {"X-Setup-Token": "test-setup-token"}


def _fresh(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "tmdb_api_key", "")
    monkeypatch.setattr(settings, "tmdb_access_token", "")
    monkeypatch.setattr(settings, "setup_token", "test-setup-token")
    return settings


def test_state_fresh_start(client, monkeypatch):
    _fresh(monkeypatch)

    response = client.get("/api/setup/state", headers=HEADERS)

    assert response.status_code == 200
    data = response.json()
    assert data["complete"] is False
    assert data["configured"] is False
    assert {item["id"] for item in data["services"]} >= {"tmdb", "jellyfin", "prowlarr"}


def test_setup_requires_token_remotely(client, monkeypatch):
    _fresh(monkeypatch)

    assert client.get("/api/setup/state").status_code == 403
    assert (
        client.get("/api/setup/state", headers={"X-Setup-Token": "wrong"}).status_code
        == 403
    )


def test_complete_requires_tmdb(client, monkeypatch):
    settings = _fresh(monkeypatch)
    monkeypatch.setattr(settings, "mock_mode", "false")

    response = client.post("/api/setup/complete", headers=HEADERS)

    assert response.status_code == 400
    assert "TMDb" in response.json()["detail"]


def test_complete_in_mock_without_tmdb(client, monkeypatch):
    _fresh(monkeypatch)

    response = client.post("/api/setup/complete", headers=HEADERS)

    assert response.status_code == 200
    assert response.json()["complete"] is True


def test_complete_after_tmdb_and_protect_rerun(client, monkeypatch):
    _fresh(monkeypatch)

    saved = client.patch(
        "/api/settings/services/tmdb",
        json={"api_key": "0123456789abcdef0123456789abcdef"},
    )
    assert saved.status_code == 200

    response = client.post("/api/setup/complete", headers=HEADERS)
    assert response.status_code == 200
    assert response.json()["complete"] is True
    assert response.json()["configured"] is True

    again = client.post("/api/setup/complete", headers=HEADERS)
    assert again.status_code == 409


def test_legacy_install_is_marked_complete(client, monkeypatch):
    settings = _fresh(monkeypatch)
    monkeypatch.setattr(settings, "tmdb_api_key", "legacy-key")

    data = client.get("/api/setup/state", headers=HEADERS).json()

    assert data["complete"] is True
    assert data["configured"] is True


def test_setup_service_and_web_auth_endpoints(client, monkeypatch):
    _fresh(monkeypatch)

    saved = client.patch(
        "/api/setup/services/jellyfin",
        json={"url": "http://192.0.2.10:8096", "api_key": "jellyfin-test-key"},
        headers=HEADERS,
    )
    assert saved.status_code == 200
    jellyfin = next(item for item in saved.json()["services"] if item["id"] == "jellyfin")
    assert jellyfin["url"] == "http://192.0.2.10:8096"
    assert jellyfin["key_set"] is True
    assert "jellyfin-test-key" not in str(saved.json())

    auth = client.post(
        "/api/setup/web-auth",
        json={"username": "admin", "password": "secret-password"},
        headers=HEADERS,
    )
    assert auth.status_code == 200
    assert "secret-password" not in str(auth.json())


def test_setup_check_mock(client, monkeypatch):
    _fresh(monkeypatch)

    result = client.post("/api/setup/check/tmdb", headers=HEADERS)

    assert result.status_code == 200
    assert result.json()["ok"] is True


def test_setup_qbittorrent_mock(client, monkeypatch):
    _fresh(monkeypatch)

    state = client.get("/api/setup/qbittorrent", headers=HEADERS)
    assert state.status_code == 200
    assert state.json()["reachable"] is True

    saved = client.post(
        "/api/setup/qbittorrent",
        json={
            "url": "http://192.0.2.20:8080",
            "username": "admin",
            "password": "qbit-secret",
            "download_limit": 1024 * 1024,
            "upload_limit": 256 * 1024,
        },
        headers=HEADERS,
    )
    assert saved.status_code == 200
    data = saved.json()
    assert data["url"] == "http://192.0.2.20:8080"
    assert data["username"] == "admin"
    assert data["password_set"] is True
    assert "qbit-secret" not in str(data)


def test_reset_only_from_loopback(client, monkeypatch):
    _fresh(monkeypatch)

    response = client.post("/api/setup/reset", headers=HEADERS)

    assert response.status_code == 403


def test_settings_qbittorrent_endpoint(client, monkeypatch):
    _fresh(monkeypatch)

    saved = client.patch(
        "/api/settings/qbittorrent",
        json={
            "url": "http://192.0.2.20:8080",
            "username": "admin",
            "password": "qbit-secret",
            "download_limit": 1024,
            "upload_limit": 512,
        },
    )
    assert saved.status_code == 200
    assert saved.json()["url"] == "http://192.0.2.20:8080"
    assert "qbit-secret" not in str(saved.json())

    state = client.get("/api/settings/qbittorrent")
    assert state.status_code == 200
    assert state.json()["username"] == "admin"


def test_service_web_credentials_are_stored_and_masked(client, monkeypatch):
    _fresh(monkeypatch)

    saved = client.patch(
        "/api/settings/services/radarr",
        json={
            "url": "http://192.0.2.30:7878",
            "api_key": "radarr-api-key",
            "web_username": "admin",
            "web_password": "radarr-web-secret",
        },
    )
    assert saved.status_code == 200
    radarr = next(item for item in saved.json()["services"] if item["id"] == "radarr")
    assert radarr["web_username"] == "admin"
    assert radarr["web_password_set"] is True
    assert "radarr-web-secret" not in str(saved.json())

    revealed = client.get("/api/settings/services/radarr/web-password")
    assert revealed.status_code == 200
    assert revealed.json()["password"] == "radarr-web-secret"

    missing = client.get("/api/settings/services/tmdb/web-password")
    assert missing.status_code == 404


def test_setup_jellyfin_users(client, monkeypatch):
    _fresh(monkeypatch)

    response = client.get("/api/setup/jellyfin/users", headers=HEADERS)
    assert response.status_code == 200
    data = response.json()
    assert isinstance(data["users"], list)
    assert "selected" in data

    if data["users"]:
        user_id = data["users"][0]["id"]
        saved = client.post(
            "/api/setup/jellyfin/user",
            json={"user_id": user_id},
            headers=HEADERS,
        )
        assert saved.status_code == 200
        assert saved.json()["selected"] == user_id


def test_interrupted_setup_does_not_auto_complete(client, monkeypatch):
    _fresh(monkeypatch)

    assert client.get("/api/setup/state", headers=HEADERS).json()["complete"] is False

    client.patch(
        "/api/settings/services/tmdb",
        json={"api_key": "0123456789abcdef0123456789abcdef"},
    )

    data = client.get("/api/setup/state", headers=HEADERS).json()
    assert data["complete"] is False
    assert data["configured"] is True


def test_setup_check_missing_key_non_mock(client, monkeypatch):
    settings = _fresh(monkeypatch)
    monkeypatch.setattr(settings, "mock_mode", "false")
    monkeypatch.setattr(settings, "radarr_url", "http://192.0.2.40:7878")
    monkeypatch.setattr(settings, "radarr_api_key", "")

    result = client.post("/api/setup/check/radarr", headers=HEADERS)

    assert result.status_code == 200
    assert result.json()["ok"] is False
    assert "Ключ" in result.json()["message"]


def test_setup_progress_is_saved_and_cleared(client, monkeypatch):
    _fresh(monkeypatch)

    saved = client.post(
        "/api/setup/progress",
        json={"step": "prowlarr"},
        headers=HEADERS,
    )
    assert saved.status_code == 200
    assert saved.json()["last_step"] == "prowlarr"

    client.patch(
        "/api/settings/services/tmdb",
        json={"api_key": "0123456789abcdef0123456789abcdef"},
    )
    completed = client.post("/api/setup/complete", headers=HEADERS)
    assert completed.status_code == 200
    assert completed.json()["last_step"] is None


def test_setup_status_is_public_and_reflects_completion(client, monkeypatch):
    _fresh(monkeypatch)

    first = client.get("/api/setup/status")
    assert first.status_code == 200
    assert first.json()["complete"] is False
    assert "services" not in first.json()

    client.post("/api/setup/complete", headers=HEADERS)
    second = client.get("/api/setup/status")
    assert second.status_code == 200
    assert second.json()["complete"] is True


def test_setup_jellyfin_provision(client, monkeypatch):
    _fresh(monkeypatch)
    from app.routers import setup as setup_router

    monkeypatch.setattr(
        setup_router.jellyfin_setup,
        "provision",
        lambda url, username, password: {
            "api_key": "jellyfin-auto-key",
            "user_id": "user-1",
            "user_name": username,
            "created_admin": True,
        },
    )

    response = client.post(
        "/api/setup/jellyfin/provision",
        json={
            "url": "http://192.0.2.50:8096",
            "username": "admin",
            "password": "admin-pass",
        },
        headers=HEADERS,
    )

    assert response.status_code == 200
    data = response.json()
    assert data["selected"] == "user-1"
    assert "jellyfin-auto-key" not in str(data)


def test_setup_check_reports_auth_kind(client, monkeypatch):
    settings = _fresh(monkeypatch)
    monkeypatch.setattr(settings, "mock_mode", "false")
    monkeypatch.setattr(settings, "tmdb_api_key", "0123456789abcdef0123456789abcdef")

    from app.http import UpstreamError
    from app.services.tmdb import TMDbClient

    def boom(self, *args, **kwargs):
        raise UpstreamError("tmdb", "HTTP 401: invalid api key", status=401)

    monkeypatch.setattr(TMDbClient, "_get", boom)

    result = client.post("/api/setup/check/tmdb", headers=HEADERS)

    assert result.status_code == 200
    data = result.json()
    assert data["ok"] is False
    assert data["kind"] == "auth"
    assert data["status"] == 401
    assert data["hint"]


def test_setup_logs_require_token(client, monkeypatch):
    _fresh(monkeypatch)

    assert client.get("/api/setup/logs").status_code == 403


def test_setup_logs_returns_zip(client, monkeypatch):
    _fresh(monkeypatch)

    from app.services import log_bundle

    monkeypatch.setattr(
        log_bundle, "build", lambda: (b"PK\x03\x04demo", "cinepick-logs.zip")
    )

    result = client.get("/api/setup/logs", headers=HEADERS)

    assert result.status_code == 200
    assert result.headers["content-type"] == "application/zip"
    assert "cinepick-logs.zip" in result.headers["content-disposition"]
    assert result.content.startswith(b"PK")


def test_setup_web_auth_applies_immediately(client, monkeypatch):
    """Пароль из мастера должен работать сразу, без перезапуска API."""
    import base64

    _fresh(monkeypatch)

    saved = client.post(
        "/api/setup/web-auth",
        json={"username": "admin", "password": "quiz-password"},
        headers=HEADERS,
    )
    assert saved.status_code == 200

    assert client.get("/api/settings/downloads").status_code == 401
    token = base64.b64encode(b"admin:quiz-password").decode()
    allowed = client.get(
        "/api/settings/downloads",
        headers={"Authorization": f"Basic {token}"},
    )
    assert allowed.status_code == 200


def test_setup_web_auth_survives_restart(client, monkeypatch):
    """После перезапуска API пароль из мастера читается из runtime-настроек."""
    import base64

    from app.config import get_settings
    from app.runtime_settings import load_overrides, reset_runtime_overrides

    settings = _fresh(monkeypatch)
    saved = client.post(
        "/api/setup/web-auth",
        json={"username": "admin", "password": "quiz-password"},
        headers=HEADERS,
    )
    assert saved.status_code == 200

    # имитация рестарта: значения из .env и заново наложенные overrides из БД
    reset_runtime_overrides()
    monkeypatch.setattr(settings, "web_auth_password", "")
    load_overrides()

    assert client.get("/api/settings/downloads").status_code == 401
    token = base64.b64encode(b"admin:quiz-password").decode()
    assert (
        client.get(
            "/api/settings/downloads",
            headers={"Authorization": f"Basic {token}"},
        ).status_code
        == 200
    )
