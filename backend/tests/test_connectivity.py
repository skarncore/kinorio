from __future__ import annotations

import pytest

from app.config import get_settings
from app.services import connectivity

HEADERS = {"X-Setup-Token": "test-setup-token"}


@pytest.fixture(autouse=True)
def _setup_token(monkeypatch):
    monkeypatch.setattr(get_settings(), "setup_token", "test-setup-token")
    connectivity.reset_cache()
    yield
    connectivity.reset_cache()


def _stub(ok: bool, status: int | None = None, message: str | None = None):
    def probe(host):
        return {
            "id": host["id"],
            "name": host["name"],
            "host": host["host"],
            "url": host["url"],
            "role": host.get("role", "required"),
            "ips": ["192.0.2.10"] if ok else [],
            "ok": ok,
            "status": status,
            "latency_ms": 42,
            "message": message,
        }

    return probe


def test_setup_connectivity_uses_allowlist(client, monkeypatch):
    monkeypatch.setattr(connectivity, "_probe", _stub(True, 401))

    response = client.get("/api/setup/connectivity?force=true", headers=HEADERS)

    assert response.status_code == 200
    data = response.json()
    hosts = [item["host"] for item in data["hosts"]]
    assert hosts == [
        "www.google.com",
        "ya.ru",
        "api.themoviedb.org",
        "image.tmdb.org",
    ]
    roles = {item["id"]: item["role"] for item in data["hosts"]}
    assert roles["google"] == "baseline"
    assert roles["tmdb_api"] == "required"
    assert all(item["ok"] for item in data["hosts"])
    assert all(item["status"] == 401 for item in data["hosts"])
    assert data["checked_at"]


def test_setup_connectivity_requires_setup_token(client):
    assert client.get("/api/setup/connectivity").status_code == 403


def test_connectivity_reports_failures(client, monkeypatch):
    monkeypatch.setattr(
        connectivity, "_probe", _stub(False, None, "DNS не разрешает имя")
    )

    response = client.get("/api/system/connectivity?force=true")

    assert response.status_code == 200
    data = response.json()
    assert data["hosts"]
    assert all(item["ok"] is False for item in data["hosts"])
    assert all(item["message"] for item in data["hosts"])


def test_connectivity_cache_returns_same_snapshot(client, monkeypatch):
    calls: list[str] = []

    def probe(host):
        calls.append(host["id"])
        return _stub(True, 200)(host)

    monkeypatch.setattr(connectivity, "_probe", probe)

    first = client.get("/api/setup/connectivity", headers=HEADERS).json()
    second = client.get("/api/setup/connectivity", headers=HEADERS).json()

    assert first == second
    assert len(calls) == len(connectivity.HOSTS)
