from __future__ import annotations

import time

from app.http import UpstreamError


def _fake_http(monkeypatch, *, delay: float = 0.0, error: bool = False):
    calls: list[tuple[str, str]] = []

    class Fake:
        def get_json(self, service: str, url: str, **kwargs):
            calls.append((service, url))
            if delay:
                time.sleep(delay)
            if error:
                raise UpstreamError(service, "unreachable", status=502)
            return [{"Name": "Movies", "Locations": ["/media/Movies"]}]

    monkeypatch.setattr("app.routers.settings.get_http", lambda: Fake())
    return calls


def test_patch_does_not_call_upstream(client, monkeypatch):
    """Сохранение настроек не должно ждать Jellyfin/arr (LTP-001)."""
    calls = _fake_http(monkeypatch, delay=5.0)

    started = time.monotonic()
    response = client.patch(
        "/api/settings/services/jellyfin",
        json={"url": "http://10.255.255.1:9999", "api_key": "secret-key-1234"},
    )
    elapsed = time.monotonic() - started

    assert response.status_code == 200
    assert elapsed < 2.0, f"PATCH ждал upstream {elapsed:.2f} с"
    assert calls == [], "при сохранении не должно быть запросов в сервисы"
    assert response.json()["service"]["url"] == "http://10.255.255.1:9999"
    assert response.json()["service"]["key_masked"] == "••••1234"


def test_media_endpoint_returns_paths_and_caches(client, monkeypatch):
    from app.cache import cache

    cache.invalidate_service("settings")
    calls = _fake_http(monkeypatch)
    first = client.get("/api/settings/media").json()
    after_first = len(calls)
    second = client.get("/api/settings/media").json()

    assert first == second
    assert first["jellyfin"][0]["path"] == "/media/Movies"
    assert after_first >= 1, "первый вызов должен опросить сервисы"
    # второй вызов идёт из кэша, upstream не дёргаем
    assert len(calls) == after_first


def test_media_endpoint_survives_down_service(client, monkeypatch):
    from app.cache import cache

    cache.invalidate_service("settings")
    _fake_http(monkeypatch, error=True)
    payload = client.get("/api/settings/media").json()
    assert payload["jellyfin"] == []
