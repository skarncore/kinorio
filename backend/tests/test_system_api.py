from __future__ import annotations

from pathlib import Path


def test_health(client):
    from app.version import read_version

    payload = client.get("/api/health").json()
    assert payload["status"] == "ok"
    assert payload["mock_mode"] is True
    assert payload["version"] == read_version()


def test_version_sources(monkeypatch, tmp_path):
    from app.version import read_version

    target = tmp_path / "VERSION"
    target.write_text("2.3.4\n", encoding="utf-8")
    assert read_version(target) == "2.3.4"
    # версия репозитория берётся из файла, а не из захардкоженной строки
    project_version = (
        Path(__file__).resolve().parents[2] / "VERSION"
    ).read_text(encoding="utf-8").strip()
    assert read_version() == project_version

    monkeypatch.setenv("CINEPICK_VERSION", "9.8.7")
    assert read_version() == "9.8.7"


def test_feature_disabled_endpoints_return_404(client):
    assert client.get("/api/watchlist").status_code == 404
    assert client.get("/api/analytics/summary").status_code == 404
    assert client.get("/api/library/issues").status_code == 404


def test_webhook_jellyfin_invalidates_cache(client):
    response = client.post(
        "/api/webhooks/jellyfin?token=test-token", json={"NotificationType": "PlaybackStop"}
    )
    assert response.status_code == 200
    assert response.json()["ok"] is True


def test_cache_invalidation_drops_only_requested_service(client):
    from app.cache import cache

    cache.set("tmdb", "tmdb:keep-tmdb", {"value": 1}, 60)
    cache.set("jellyfin", "jellyfin:keep", {"value": 2}, 60)

    stats = client.get("/api/system/cache").json()
    services = {item["service"]: item for item in stats["services"]}
    assert services["tmdb"]["entries"] >= 1
    assert services["jellyfin"]["entries"] >= 1

    response = client.post("/api/system/cache/invalidate?service=tmdb")
    assert response.status_code == 200
    assert response.json()["service"] == "tmdb"
    assert response.json()["removed"] >= 1

    stats = client.get("/api/system/cache").json()
    services = {item["service"]: item for item in stats["services"]}
    assert "tmdb" not in services
    assert services["jellyfin"]["entries"] >= 1


def test_cache_invalidate_rejects_unknown_service(client):
    response = client.post("/api/system/cache/invalidate?service=unknown")
    assert response.status_code == 400


def test_cache_purge_removes_expired_rows(client, monkeypatch):
    from datetime import timedelta

    from app import cache as cache_module
    from app.cache import cache
    from app.utils import utcnow

    cache.set("tmdb", "tmdb:expired", {"value": 1}, 60)
    assert cache.contains("tmdb:expired") is True

    monkeypatch.setattr(cache_module, "utcnow", lambda: utcnow() + timedelta(hours=2))

    payload = client.post("/api/system/cache/purge").json()
    assert payload["removed"] >= 1
    assert cache.contains("tmdb:expired") is False


def test_cache_invalidate_all_services(client):
    from app.cache import cache

    cache.set("tmdb", "tmdb:all", {"value": 1}, 60)
    cache.set("prowlarr", "prowlarr:all", {"value": 2}, 60)

    payload = client.post("/api/system/cache/invalidate?service=all").json()
    assert payload["service"] == "all"
    assert payload["removed"] >= 2

    stats = client.get("/api/system/cache").json()
    assert stats["entries"] == 0


def test_breaker_reset_closes_open_breaker(client):
    import pytest

    from app.circuit import get_breaker
    from app.http import UpstreamError

    def fail() -> None:
        raise UpstreamError("tmdb", "boom", status=502)

    breaker = get_breaker("tmdb")
    for _ in range(breaker.threshold):
        with pytest.raises(UpstreamError):
            breaker.call(fail)
    assert breaker.is_open is True

    states = client.get("/api/system/breakers").json()["breakers"]
    assert any(item["service"] == "tmdb" and item["open"] for item in states)

    response = client.post("/api/system/breakers/reset")
    assert response.status_code == 200
    assert "tmdb" in response.json()["reset"]
    assert breaker.is_open is False


def test_breaker_reset_rejects_unknown_service(client):
    response = client.post("/api/system/breakers/reset?service=nope")
    assert response.status_code == 400


def test_download_settings_roundtrip(client):
    response = client.get("/api/settings/downloads")
    assert response.status_code == 200
    payload = response.json()
    assert payload["movie"]["quality"] in ("1080p", "4k")
    assert payload["series"]["sources"]

    payload["series"]["quality"] = "720p"
    payload["series"]["sources"] = ["web-dl", "webrip"]
    payload["series"]["channels"] = "5.1"
    saved = client.patch("/api/settings/downloads", json=payload)
    assert saved.status_code == 200
    assert saved.json()["series"]["quality"] == "720p"


def test_download_settings_reject_unknown_values(client):
    payload = client.get("/api/settings/downloads").json()
    payload["movie"]["quality"] = "720p"
    response = client.patch("/api/settings/downloads", json=payload)
    assert response.status_code == 400


def test_basic_auth_protects_lan(client, monkeypatch):
    import base64

    from app.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "web_auth_user", "cinepick")
    monkeypatch.setattr(settings, "web_auth_password", "secret")

    assert client.get("/api/settings/downloads").status_code == 401

    token = base64.b64encode(b"cinepick:secret").decode()
    headers = {"Authorization": f"Basic {token}"}
    assert client.get("/api/settings/downloads", headers=headers).status_code == 200

    # у прокси свой ключ, APK скачивается без пароля
    assert client.get("/torznab/tv-main/api?apikey=cinepick&t=caps").status_code == 200
    assert client.get("/api/app/android").status_code in (200, 404)


def test_indexer_schedule_window():
    from app.services.indexer_watch import schedule_allows

    assert schedule_allows(12, 8, 20) is True
    assert schedule_allows(22, 8, 20) is False
    assert schedule_allows(23, 20, 6) is True
    assert schedule_allows(5, 20, 6) is True
    assert schedule_allows(12, 20, 6) is False
    assert schedule_allows(3, 0, 24) is True


def test_indexer_watch_summary_has_week_grid(client):
    from app.services.indexer_watch import summary

    payload = summary(7)
    assert len(payload["days"]) == 7
    assert all(len(day["hours"]) == 24 for day in payload["days"])
    assert "schedule" in payload

    response = client.get("/api/settings/indexer-watch?days=7")
    assert response.status_code == 200
    assert len(response.json()["days"]) == 7


def test_network_access_closed_without_password(client, monkeypatch):
    """Без пароля админ-API закрыт для не-loopback (fail-closed)."""
    from app.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "web_auth_password", "")
    monkeypatch.setattr(settings, "web_allow_anonymous", False)

    assert client.get("/api/settings/downloads").status_code == 401
    # health нужен мониторингу, torznab — Sonarr/Radarr
    assert client.get("/api/health").status_code == 200
    assert client.get("/torznab/tv-main/api?apikey=cinepick&t=caps").status_code == 200


def test_auth_probe_makes_browser_ask_for_password(client, monkeypatch):
    """nginx auth_request: документ отдаём, только если браузер вошёл.

    Без этого интерфейс жил с заголовком из JS, а `<img>` его не получал и
    постеры отвечали 401.
    """
    import base64

    from app.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "web_auth_user", "cinepick")
    monkeypatch.setattr(settings, "web_auth_password", "secret")
    monkeypatch.setattr(settings, "web_allow_anonymous", False)

    anonymous = client.get("/api/auth/basic")
    assert anonymous.status_code == 401
    assert anonymous.headers["www-authenticate"].startswith("Basic")

    wrong = client.get(
        "/api/auth/basic",
        headers={
            "Authorization": "Basic "
            + base64.b64encode(b"cinepick:wrong").decode()
        },
    )
    assert wrong.status_code == 401

    token = base64.b64encode(b"cinepick:secret").decode()
    allowed = client.get("/api/auth/basic", headers={"Authorization": f"Basic {token}"})
    assert allowed.status_code == 204
    # подзапрос nginx не должен попадать в API и отдавать тело
    assert allowed.content == b""


def test_auth_probe_allows_wizard_before_password(client, monkeypatch):
    """Пока пароль не задан, страница мастера открыта, а API — нет."""
    from app.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "web_auth_password", "")
    monkeypatch.setattr(settings, "web_allow_anonymous", False)

    assert client.get("/api/auth/basic").status_code == 204
    assert client.get("/api/settings/downloads").status_code == 401


def test_anonymous_flag_allows_network_access(client, monkeypatch):
    from app.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "web_auth_password", "")
    monkeypatch.setattr(settings, "web_allow_anonymous", True)

    assert client.get("/api/settings/downloads").status_code == 200


def test_service_url_change_requires_new_key(db, monkeypatch):
    import pytest

    from app.config import get_settings
    from app.runtime_settings import save_service

    settings = get_settings()
    monkeypatch.setattr(settings, "radarr_url", "http://nas:7878")
    monkeypatch.setattr(settings, "radarr_api_key", "old-key")

    # другой хост и без ключа — отказ
    with pytest.raises(ValueError):
        save_service(db, "radarr", url="http://evil.example:7878")

    # тот же origin (путь меняется) — можно
    save_service(db, "radarr", url="http://nas:7878/other")

    # новый хост с новым ключом — можно
    save_service(db, "radarr", url="http://evil.example:7878", api_key="new-key")


def test_download_settings_are_atomic(client):
    """Ошибка в одном профиле не применяет изменения в другом."""
    before = client.get("/api/settings/downloads").json()
    payload = client.get("/api/settings/downloads").json()
    payload["movie"]["quality"] = "4k"  # валидно для фильмов
    payload["series"]["quality"] = "8k"  # невалидно

    response = client.patch("/api/settings/downloads", json=payload)
    assert response.status_code == 400

    after = client.get("/api/settings/downloads").json()
    assert after["movie"]["quality"] == before["movie"]["quality"]


def test_ui_settings_are_shared(client):
    body = {"scale": "compact", "text_size": "large"}
    expected = {**body, "design": "current"}

    response = client.patch("/api/settings/ui", json=body)
    assert response.status_code == 200
    assert response.json() == expected

    # значение живёт на сервере — его видит любое устройство
    assert client.get("/api/settings/ui").json() == expected

    response = client.patch(
        "/api/settings/ui", json={"scale": "medium", "text_size": "small"}
    )
    assert response.json() == {
        "scale": "medium",
        "text_size": "small",
        "design": "current",
    }


def test_ui_design_is_saved_separately(client):
    client.patch("/api/settings/ui", json={"scale": "compact", "text_size": "large"})

    response = client.patch("/api/settings/ui/design", json={"design": "glass"})
    assert response.status_code == 200
    assert response.json() == {
        "scale": "compact",
        "text_size": "large",
        "design": "glass",
    }

    # масштаб и размер текста не перетёрлись
    assert client.get("/api/settings/ui").json()["design"] == "glass"
    assert client.get("/api/settings/ui").json()["scale"] == "compact"
