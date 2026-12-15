from __future__ import annotations

from app.config import get_settings


def _configure(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "mock_mode", "false")
    monkeypatch.setattr(settings, "radarr_url", "http://radarr:7878")
    monkeypatch.setattr(settings, "radarr_api_key", "radarr-key")
    monkeypatch.setattr(settings, "sonarr_url", "http://sonarr:8989")
    monkeypatch.setattr(settings, "sonarr_api_key", "sonarr-key")
    monkeypatch.setattr(settings, "prowlarr_url", "http://prowlarr:9696")
    monkeypatch.setattr(settings, "prowlarr_api_key", "prowlarr-key")
    monkeypatch.setattr(settings, "qbittorrent_url", "http://qbittorrent:8080")
    monkeypatch.setattr(settings, "qbittorrent_username", "admin")
    monkeypatch.setattr(settings, "qbittorrent_password", "qbit-pass")
    return settings


def test_root_folder_is_idempotent(monkeypatch):
    _configure(monkeypatch)
    from app.services import local_wiring

    calls = []

    def fake_request(service, method, url, **kw):
        calls.append((method, url, kw.get("payload")))
        return [{"path": "/movies"}] if method == "GET" else {}

    monkeypatch.setattr(local_wiring, "_request", fake_request)

    result = local_wiring._ensure_root_folder("radarr", "/movies")

    assert result["status"] == "ok"
    assert result["message"] == "уже есть"
    assert [item[0] for item in calls] == ["GET"]


def test_root_folder_is_created(monkeypatch):
    _configure(monkeypatch)
    from app.services import local_wiring

    calls = []

    def fake_request(service, method, url, **kw):
        calls.append((service, method, url, kw.get("payload")))
        return [] if method == "GET" else {"path": "/tv"}

    monkeypatch.setattr(local_wiring, "_request", fake_request)

    result = local_wiring._ensure_root_folder("sonarr", "/tv")

    assert result["status"] == "ok"
    assert calls[-1][1] == "POST"
    assert calls[-1][3] == {"path": "/tv"}


def test_download_client_uses_internal_qbittorrent(monkeypatch):
    _configure(monkeypatch)
    from app.services import local_wiring

    calls = []

    def fake_request(service, method, url, **kw):
        calls.append((method, url, kw.get("payload")))
        if url.endswith("/downloadclient") and method == "GET":
            return []
        if url.endswith("/downloadclient/schema"):
            return [
                {
                    "implementation": "QBittorrent",
                    "name": "qBittorrent",
                    "fields": [
                        {"name": "host", "value": ""},
                        {"name": "port", "value": 8080},
                        {"name": "useSsl", "value": False},
                        {"name": "username", "value": ""},
                        {"name": "password", "value": ""},
                        {"name": "movieCategory", "value": ""},
                    ],
                }
            ]
        if url.endswith("/downloadclient/test"):
            return {"isValid": True}
        return {"id": 1}

    monkeypatch.setattr(local_wiring, "_request", fake_request)

    result = local_wiring._ensure_download_client("radarr")

    assert result["status"] == "ok"
    created = next(item for item in calls if item[0] == "POST" and item[1].endswith("/downloadclient"))
    fields = {field["name"]: field["value"] for field in created[2]["fields"]}
    assert fields["host"] == "qbittorrent"
    assert fields["port"] == 8080
    assert fields["username"] == "admin"
    assert fields["password"] == "qbit-pass"
    assert fields["movieCategory"] == "radarr"


def test_download_client_skips_when_already_configured(monkeypatch):
    _configure(monkeypatch)
    from app.services import local_wiring

    monkeypatch.setattr(
        local_wiring,
        "_request",
        lambda *args, **kw: [{"implementation": "QBittorrent"}],
    )

    result = local_wiring._ensure_download_client("sonarr")

    assert result["status"] == "ok"
    assert result["message"] == "уже настроен"


def test_prowlarr_app_skips_when_present(monkeypatch):
    _configure(monkeypatch)
    from app.services import local_wiring

    monkeypatch.setattr(
        local_wiring,
        "_request",
        lambda *args, **kw: [{"implementation": "Radarr"}],
    )

    result = local_wiring._ensure_prowlarr_app("radarr", "Radarr")

    assert result["status"] == "ok"
    assert result["message"] == "уже подключён"


def test_prowlarr_app_is_created_with_internal_url(monkeypatch):
    _configure(monkeypatch)
    from app.services import local_wiring

    calls = []

    def fake_request(service, method, url, **kw):
        calls.append((method, url, kw.get("payload")))
        if url.endswith("/applications") and method == "GET":
            return []
        if url.endswith("/applications/schema"):
            return [
                {
                    "implementation": "Radarr",
                    "fields": [
                        {"name": "prowlarrUrl", "value": ""},
                        {"name": "baseUrl", "value": ""},
                        {"name": "apiKey", "value": ""},
                    ],
                }
            ]
        if url.endswith("/applications/test"):
            return {"isValid": True}
        return {"id": 1}

    monkeypatch.setattr(local_wiring, "_request", fake_request)

    result = local_wiring._ensure_prowlarr_app("radarr", "Radarr")

    assert result["status"] == "ok"
    created = next(
        item
        for item in calls
        if item[0] == "POST" and item[1].endswith("/applications")
    )
    fields = {field["name"]: field["value"] for field in created[2]["fields"]}
    assert created[2]["syncLevel"] == "fullSync"
    assert fields == {
        "prowlarrUrl": "http://prowlarr:9696",
        "baseUrl": "http://radarr:7878",
        "apiKey": "radarr-key",
    }
