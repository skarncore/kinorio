from __future__ import annotations

import pytest

from app.http import UpstreamError
from app.routers.settings import _human_indexer_reason
from app.services import indexer_admin as ia


def _schema() -> list[dict]:
    return [
        {
            "definitionName": "demo-tracker",
            "name": "Demo Tracker",
            "description": "test",
            "protocol": "torrent",
            "privacy": "semiPrivate",
            "language": "ru-RU",
            "implementation": "Cardigann",
            "configContract": "CardigannSettings",
            "indexerUrls": ["https://tracker.example/"],
            "fields": [
                {"name": "definitionFile", "type": "textbox", "value": ""},
                {
                    "name": "baseUrl",
                    "type": "select",
                    "selectOptionsProviderAction": "getUrls",
                },
                {"name": "username", "type": "textbox", "value": ""},
                {"name": "password", "type": "password", "value": ""},
                {"name": "freeleech", "type": "checkbox", "value": False},
            ],
        }
    ]


def test_build_payload_fills_defaults_and_values(monkeypatch):
    monkeypatch.setattr(ia, "_schema", lambda force=False: _schema())

    payload = ia.build_payload(
        0, "Demo Tracker", {"username": "user", "password": "secret", "freeleech": True}
    )

    values = {field["name"]: field["value"] for field in payload["fields"]}
    assert payload["name"] == "Demo Tracker"
    assert payload["enable"] is True
    assert values["definitionFile"] == "demo-tracker"
    assert values["baseUrl"] == "https://tracker.example/"
    assert values["username"] == "user"
    assert values["password"] == "secret"
    assert values["freeleech"] is True


def test_test_payload_success_and_failure(monkeypatch):
    monkeypatch.setattr(ia, "_request", lambda *args, **kwargs: [])

    assert ia.test_payload({"name": "x"})["ok"] is True

    def raise_error(*args, **kwargs):
        raise UpstreamError("prowlarr", "login failed")

    monkeypatch.setattr(ia, "_request", raise_error)

    result = ia.test_payload({"name": "x"})
    assert result["ok"] is False
    assert "login failed" in result["message"]


def test_all_indexers_marks_torznab_and_detects_auth(monkeypatch):
    monkeypatch.setattr(
        ia,
        "_request",
        lambda *args, **kwargs: [
            {
                "id": 10,
                "name": "Demo Tracker",
                "enable": True,
                "privacy": "semiPrivate",
                "protocol": "torrent",
                "implementation": "Cardigann",
                "supportsSearch": True,
                "fields": [
                    {"name": "username", "type": "textbox"},
                    {"name": "password", "type": "password"},
                ],
            },
            {
                "id": 21,
                "name": "Demo Tracker (proxy)",
                "implementation": "Torznab",
                "fields": [
                    {"name": "baseUrl", "value": "http://192.0.2.19:8192"},
                    {"name": "apiPath", "value": "/torznab/demo?apikey=x"},
                ],
            },
        ],
    )

    items = ia.all_indexers()

    assert [item["id"] for item in items] == [10, 21]
    assert items[0]["auth_fields"] == ["username", "password"]
    assert items[0]["is_proxy"] is False
    # Внешний Torznab-прокси (slug не из TORZNAB_INDEXERS) — обычный
    # индексатор: CinePick его не создавал и не редактирует как свой.
    assert items[1]["is_proxy"] is False
    assert items[1]["torznab_slug"] == "demo"
    assert items[1]["source_indexer_id"] is None


def test_upsert_proxy_validates_slug(monkeypatch):
    saved: list[tuple[str, str]] = []

    monkeypatch.setattr(ia, "_proxy_entries", lambda: [])

    def fake_save(db, key, value):
        saved.append((key, value))

    monkeypatch.setattr(ia, "save_setting", fake_save)

    with pytest.raises(ValueError):
        ia.upsert_proxy(
            None,
            indexer_id=10,
            name="Demo Tracker",
            media="movie",
            profile="movie_title",
            slug="Плохой slug!",
        )

    ia.upsert_proxy(
        None,
        indexer_id=10,
        name="Demo Tracker",
        media="movie",
        profile="movie_title",
        slug="demo-tracker",
    )
    assert saved and "demo-tracker" in saved[0][1]


def test_create_endpoint_saves_proxy(client, monkeypatch):
    calls: dict = {}
    monkeypatch.setattr(
        ia,
        "build_payload",
        lambda schema_id, name, values: {
            "name": name,
            "definitionName": "demo-tracker",
            "implementation": "Cardigann",
        },
    )
    monkeypatch.setattr(ia, "create_indexer", lambda payload: {"id": 42, "name": payload["name"]})
    monkeypatch.setattr(ia, "all_indexers", lambda: [])
    monkeypatch.setattr(ia, "upsert_proxy", lambda db, **kwargs: calls.update(kwargs))

    response = client.post(
        "/api/settings/indexers",
        json={
            "schema_id": 257,
            "name": "Demo Tracker",
            "fields": {"username": "u", "password": "p"},
            "proxy": {
                "enabled": True,
                "media": "movie",
                "profile": "movie_title",
                "slug": "demo-tracker",
            },
        },
    )

    assert response.status_code == 200
    assert calls["indexer_id"] == 42
    assert calls["slug"] == "demo-tracker"


def test_delete_endpoint_removes_indexer_and_proxy(client, monkeypatch):
    removed: list[int] = []
    monkeypatch.setattr(ia, "delete_indexer", lambda indexer_id: removed.append(indexer_id))
    monkeypatch.setattr(ia, "remove_proxy", lambda db, indexer_id: removed.append(indexer_id))
    monkeypatch.setattr(ia, "all_indexers", lambda: [])

    response = client.delete("/api/settings/indexers/42")

    assert response.status_code == 200
    assert removed == [42, 42]


def test_human_indexer_reason():
    assert "авторизоваться" in _human_indexer_reason("login failed")
    assert "Слишком много запросов" in _human_indexer_reason("429 Too Many Requests")
    assert "Cloudflare" in _human_indexer_reason("cloudflare challenge")
    assert _human_indexer_reason("custom error") == "custom error"


def test_torznab_slug_from_api_path():
    assert ia.torznab_slug({"apiPath": "/torznab/demo?apikey=x"}) == "demo"
    assert ia.torznab_slug({"apiPath": "/torznab/my-tracker"}) == "my-tracker"
    assert ia.torznab_slug({"apiPath": "/api"}) is None
    assert ia.torznab_slug({}) is None


def test_cinepick_proxy_is_marked_proxy(monkeypatch):
    from app.torznab_config import TorznabIndexer

    proxy = TorznabIndexer.model_validate(
        {
            "slug": "demo",
            "indexer_id": 10,
            "media": "movie",
            "profile": "movie_title",
        }
    )
    monkeypatch.setattr(ia.torznab_config, "by_slug", lambda slug: proxy if slug == "demo" else None)
    monkeypatch.setattr(
        ia,
        "_request",
        lambda *args, **kwargs: [
            {
                "id": 21,
                "name": "Demo (proxy)",
                "implementation": "Torznab",
                "fields": [{"name": "apiPath", "value": "/torznab/demo"}],
            }
        ],
    )

    items = ia.all_indexers()

    assert items[0]["is_proxy"] is True
    assert items[0]["source_indexer_id"] == 10


def test_human_reason_for_timestamp():
    reason = _human_indexer_reason("2026-12-07T17:24:29Z")
    assert "повторных сбоев" in reason
    assert "2026-" not in reason
