from __future__ import annotations


def _start(client):
    response = client.post("/api/pair/start")
    assert response.status_code == 200
    return response.json()


def _claim(client, code, name="Test TV"):
    return client.post(
        "/api/pair/claim",
        json={"code": code, "device_name": name},
    )


def test_pairing_claim_device_auth_and_revoke(client):
    started = _start(client)
    assert "-" in started["code"]

    claimed = _claim(client, started["code"])
    assert claimed.status_code == 200
    data = claimed.json()
    assert data["name"] == "Test TV"
    assert data["username"].startswith("tv-")
    assert len(data["password"]) > 20

    auth = (data["username"], data["password"])
    settings = client.get("/api/settings", auth=auth)
    assert settings.status_code == 200

    # Код одноразовый: повторный claim не создаёт второе устройство.
    again = _claim(client, started["code"])
    assert again.status_code == 400

    # Устройство не управляет сопряжением.
    denied = client.post("/api/pair/start", auth=auth)
    assert denied.status_code == 403

    devices = client.get("/api/pair/devices")
    assert devices.status_code == 200
    assert any(item["username"] == data["username"] for item in devices.json())

    revoked = client.delete(f"/api/pair/devices/{data['device_id']}")
    assert revoked.status_code == 200

    after = client.get("/api/settings", auth=auth)
    assert after.status_code == 401


def test_pairing_rejects_unknown_code(client):
    response = _claim(client, "AAAA-BBBB")
    assert response.status_code == 400


def test_jellyfin_quick_connect_link(client, monkeypatch):
    from app.config import get_settings
    from app.routers import pairing as pairing_router

    settings = get_settings()
    monkeypatch.setattr(settings, "jellyfin_url", "http://192.0.2.60:8096")

    monkeypatch.setattr(
        pairing_router.jellyfin_setup,
        "quick_connect_start",
        lambda url: {"code": "123456", "secret": "secret-1"},
    )
    started = client.post("/api/pair/jellyfin/start")
    assert started.status_code == 200
    assert started.json()["code"] == "123456"

    monkeypatch.setattr(
        pairing_router.jellyfin_setup,
        "quick_connect_poll",
        lambda url, secret: {"status": "pending"},
    )
    assert client.get("/api/pair/jellyfin/poll?secret=secret-1").json()["status"] == "pending"

    monkeypatch.setattr(
        pairing_router.jellyfin_setup,
        "quick_connect_poll",
        lambda url, secret: {
            "status": "ok",
            "token": "jellyfin-user-token",
            "user_id": "user-1",
            "user_name": "family",
        },
    )
    linked = client.get("/api/pair/jellyfin/poll?secret=secret-1")
    assert linked.status_code == 200
    assert linked.json()["status"] == "ok"
    assert linked.json()["user_name"] == "family"

    service = client.get("/api/settings/services/jellyfin")
    assert service.status_code == 200
    assert service.json()["configured"] is True
    assert service.json()["key_set"] is True
    assert "jellyfin-user-token" not in str(service.json())
