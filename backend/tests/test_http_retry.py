from __future__ import annotations

import httpx
import pytest

from app.config import get_settings
from app.http import HttpClient, UpstreamError


def _client(handler, *, retries: int = 1) -> HttpClient:
    settings = get_settings().model_copy(update={"http_max_retries": retries})
    client = HttpClient(settings)
    client._client = httpx.Client(transport=httpx.MockTransport(handler))
    client._sleep_backoff = lambda attempt: None  # type: ignore[method-assign]
    return client


def test_post_is_not_retried_on_server_error():
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.method)
        return httpx.Response(500, text="boom")

    client = _client(handler)
    with pytest.raises(UpstreamError):
        client.request("radarr", "POST", "http://arr/api/v3/movie", json={})

    assert calls == ["POST"]  # повторного POST нет


def test_get_is_retried_on_server_error():
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.method)
        if len(calls) == 1:
            return httpx.Response(500, text="boom")
        return httpx.Response(200, json={"ok": True})

    client = _client(handler)
    response = client.request("radarr", "GET", "http://arr/api/v3/movie")

    assert response.status_code == 200
    assert calls == ["GET", "GET"]


def test_post_retried_on_rate_limit():
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.method)
        if len(calls) == 1:
            return httpx.Response(429, headers={"Retry-After": "0"})
        return httpx.Response(201, json={"id": 1})

    client = _client(handler)
    response = client.request("radarr", "POST", "http://arr/api/v3/movie", json={})

    assert response.status_code == 201
    assert calls == ["POST", "POST"]  # 429 значит «не обработано» — повторяем


def test_post_retried_when_caller_allows():
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.method)
        return httpx.Response(502, text="bad gateway")

    client = _client(handler)
    with pytest.raises(UpstreamError):
        client.request(
            "radarr", "POST", "http://arr/api/v3/command", json={}, retry=True
        )

    assert calls == ["POST", "POST"]  # идемпотентная команда повторяется
