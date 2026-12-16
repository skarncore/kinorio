from __future__ import annotations

import pytest

from app.config import get_settings


class FakeResponse:
    def __init__(self, payload=None, status=200):
        self._payload = payload
        self.status_code = status
        self.content = b"x" if payload is not None else b""

    def json(self):
        return self._payload


class FakeHttp:
    def __init__(self, config):
        self.config = config
        self.puts = []

    def get_json(self, service, url, **kwargs):
        assert url.endswith("/config/host")
        return dict(self.config)

    def request(self, service, method, url, **kwargs):
        if method == "PUT":
            self.puts.append((service, url, kwargs.get("json")))
            return FakeResponse({}, 202)
        return FakeResponse({}, 200)


def test_validate_admin_rejects_weak_password():
    from app.services import arr_auth

    with pytest.raises(ValueError, match="8 символов"):
        arr_auth.validate_admin("owner", "short")
    with pytest.raises(ValueError, match="простой"):
        arr_auth.validate_admin("owner", "password")
    with pytest.raises(ValueError, match="логин"):
        arr_auth.validate_admin("  ", "strong-password")
    assert arr_auth.validate_admin(" owner ", "strong-password") == "owner"


def test_arr_auth_enables_forms(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "mock_mode", "false")
    for service in ("prowlarr", "radarr", "sonarr"):
        monkeypatch.setattr(settings, f"{service}_url", f"http://{service}:1234")
        monkeypatch.setattr(settings, f"{service}_api_key", f"{service}-key")

    from app.services import arr_auth

    fake = FakeHttp(
        {
            "authenticationMethod": "none",
            "authenticationRequired": "enabled",
            "username": "",
            "password": "",
        }
    )
    monkeypatch.setattr(arr_auth, "get_http", lambda: fake)

    results = arr_auth.apply_admin("owner", "strong-password")

    assert [item["status"] for item in results] == ["ok", "ok", "ok"]
    assert len(fake.puts) == 3
    for _service, url, payload in fake.puts:
        assert url.endswith("/config/host")
        assert payload["authenticationMethod"] == "forms"
        assert payload["authenticationRequired"] == "enabled"
        assert payload["username"] == "owner"
        assert payload["password"] == "strong-password"
        assert payload["passwordConfirmation"] == "strong-password"


def test_arr_auth_filter_services(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "mock_mode", "false")
    for service in ("prowlarr", "radarr", "sonarr"):
        monkeypatch.setattr(settings, f"{service}_url", f"http://{service}:1234")
        monkeypatch.setattr(settings, f"{service}_api_key", f"{service}-key")

    from app.services import arr_auth

    fake = FakeHttp(
        {
            "authenticationMethod": "none",
            "authenticationRequired": "enabled",
            "username": "",
            "password": "",
        }
    )
    monkeypatch.setattr(arr_auth, "get_http", lambda: fake)

    results = arr_auth.apply_admin("owner", "strong-password", services=("radarr",))

    assert [item["service"] for item in results] == ["radarr"]
    assert [url for _service, url, _payload in fake.puts] == [
        "http://radarr:1234/api/v3/config/host"
    ]


def test_arr_auth_skips_unconfigured(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "mock_mode", "false")
    for service in ("prowlarr", "radarr", "sonarr"):
        monkeypatch.setattr(settings, f"{service}_url", "")
        monkeypatch.setattr(settings, f"{service}_api_key", "")

    from app.services import arr_auth

    results = arr_auth.apply_admin("owner", "strong-password")

    assert {item["status"] for item in results} == {"skipped"}


def test_arr_auth_keeps_other_services_on_error(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "mock_mode", "false")
    for service in ("prowlarr", "radarr", "sonarr"):
        monkeypatch.setattr(settings, f"{service}_url", f"http://{service}:1234")
        monkeypatch.setattr(settings, f"{service}_api_key", f"{service}-key")

    from app.http import UpstreamError
    from app.services import arr_auth

    class BrokenHttp(FakeHttp):
        def get_json(self, service, url, **kwargs):
            if "radarr" in url:
                raise UpstreamError("radarr", "network error")
            return dict(self.config)

    fake = BrokenHttp({"authenticationMethod": "none"})
    monkeypatch.setattr(arr_auth, "get_http", lambda: fake)

    results = {
        item["service"]: item for item in arr_auth.apply_admin("owner", "strong-password")
    }

    assert results["radarr"]["status"] == "error"
    assert results["prowlarr"]["status"] == "ok"
    assert results["sonarr"]["status"] == "ok"
