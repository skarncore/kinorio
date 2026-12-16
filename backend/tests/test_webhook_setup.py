from __future__ import annotations

from types import SimpleNamespace

from app.services import webhook_setup as ws


def test_payload_has_all_events_and_url():
    schema = [
        {
            "implementation": "Webhook",
            "onGrab": False,
            "onDownload": False,
            "fields": [
                {"name": "url", "type": "url"},
                {"name": "method", "type": "select", "value": 2},
            ],
        }
    ]
    payload = ws._webhook_payload(schema, "http://web/api/webhooks/arr?token=t")
    assert payload["name"] == "CinePick"
    assert payload["onGrab"] is True
    assert payload["onDownload"] is True
    assert payload["fields"][0]["value"] == "http://web/api/webhooks/arr?token=t"
    assert payload["fields"][1]["value"] == 1


def test_candidates_prefer_internal_for_compose():
    assert ws._candidates("http://radarr:7878", "http://192.0.2.10:8080") == [
        "http://web",
        "http://192.0.2.10:8080",
    ]
    assert ws._candidates("http://192.0.2.13:7878", "http://192.0.2.10:8080") == [
        "http://192.0.2.10:8080",
        "http://web",
    ]


def test_ensure_creates_webhook_for_compose(monkeypatch):
    calls: list[tuple[str, str, str, dict | None]] = []

    def fake_request(service, method, url, key, payload=None):
        calls.append((service, method, url, payload))
        if url.endswith("/notification/schema"):
            return [
                {
                    "implementation": "Webhook",
                    "onGrab": False,
                    "fields": [{"name": "url"}, {"name": "method"}],
                }
            ]
        if url.endswith("/api/v3/notification"):
            return []
        return {}

    monkeypatch.setattr(ws, "_request", fake_request)
    monkeypatch.setattr(ws, "ensure_token", lambda: "tok")
    monkeypatch.setattr(
        ws,
        "get_settings",
        lambda: SimpleNamespace(
            radarr_url="http://radarr:7878",
            radarr_api_key="rkey",
            sonarr_url="http://192.0.2.14:8989",
            sonarr_api_key="skey",
        ),
    )

    results = ws.ensure("http://192.0.2.10:8080")

    assert [item["ok"] for item in results] == [True, True]
    posted = [
        next(f["value"] for f in payload["fields"] if f["name"] == "url")
        for service, method, url, payload in calls
        if method == "POST" and url.endswith("/api/v3/notification")
    ]
    assert posted == [
        "http://web/api/webhooks/arr?token=tok",
        "http://192.0.2.10:8080/api/webhooks/arr?token=tok",
    ]


def test_ensure_retries_web_when_public_unreachable(monkeypatch):
    posted: list[str] = []

    def fake_request(service, method, url, key, payload=None):
        if url.endswith("/notification/schema"):
            return [
                {
                    "implementation": "Webhook",
                    "fields": [{"name": "url"}, {"name": "method"}],
                }
            ]
        if method == "POST" and url.endswith("/api/v3/notification"):
            hook = next(f["value"] for f in payload["fields"] if f["name"] == "url")
            if "192.0.2.10" in hook:
                raise RuntimeError("Host is unreachable")
            posted.append(hook)
            return {}
        if url.endswith("/api/v3/notification"):
            return []
        return {}

    monkeypatch.setattr(ws, "_request", fake_request)
    monkeypatch.setattr(ws, "ensure_token", lambda: "tok")
    monkeypatch.setattr(
        ws,
        "get_settings",
        lambda: SimpleNamespace(
            radarr_url="http://192.0.2.13:7878",
            radarr_api_key="rkey",
            sonarr_url="",
            sonarr_api_key="",
        ),
    )

    results = ws.ensure("http://192.0.2.10:8080")

    assert results[0]["ok"] is True
    assert results[0]["url"] == "http://web"
    assert posted == ["http://web/api/webhooks/arr?token=tok"]
    assert results[1]["ok"] is False


def test_existing_webhook_is_updated_not_duplicated(monkeypatch):
    calls: list[tuple[str, str]] = []

    def fake_request(service, method, url, key, payload=None):
        if url.endswith("/notification/schema"):
            return [
                {
                    "implementation": "Webhook",
                    "fields": [{"name": "url"}, {"name": "method"}],
                }
            ]
        if method == "GET" and url.endswith("/api/v3/notification"):
            return [
                {
                    "id": 7,
                    "name": "CinePick Webhook",
                    "implementation": "Webhook",
                    "fields": [
                        {"name": "url", "value": "http://old/api/webhooks/arr?token=x"}
                    ],
                }
            ]
        calls.append((method, url))
        return {}

    monkeypatch.setattr(ws, "_request", fake_request)
    monkeypatch.setattr(ws, "ensure_token", lambda: "tok")
    monkeypatch.setattr(
        ws,
        "get_settings",
        lambda: SimpleNamespace(
            radarr_url="http://radarr:7878",
            radarr_api_key="rkey",
            sonarr_url="",
            sonarr_api_key="",
        ),
    )

    results = ws.ensure("http://192.0.2.10:8080")

    assert results[0]["action"] == "updated"
    assert calls == [("PUT", "http://radarr:7878/api/v3/notification/7")]


def test_request_respects_wiring_deadline(monkeypatch):
    import time

    import pytest

    from app.http import UpstreamError

    class FakeHttp:
        def __init__(self):
            self.timeouts = []

        def request(self, service, method, url, **kwargs):
            self.timeouts.append(kwargs.get("timeout"))

            class Response:
                content = b""

            return Response()

    fake = FakeHttp()
    monkeypatch.setattr(ws, "get_http", lambda: fake)

    ws._request(
        "radarr",
        "GET",
        "http://radarr:7878/api/v3/notification",
        "key",
        deadline=time.monotonic() + 0.5,
    )
    assert 0 < fake.timeouts[0] <= 0.5

    with pytest.raises(UpstreamError):
        ws._request(
            "radarr",
            "GET",
            "http://radarr:7878/api/v3/notification",
            "key",
            deadline=time.monotonic() - 1,
        )
