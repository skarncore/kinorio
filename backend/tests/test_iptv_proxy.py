from __future__ import annotations

import socket

import pytest

import app.routers.iptv as iptv_router
from app.config import get_settings
from app.services import net_guard


class FakeResponse:
    def __init__(self, status_code, headers, chunks):
        self.status_code = status_code
        self.headers = headers
        self._chunks = chunks
        self.closed = False

    def iter_bytes(self, size):
        yield from self._chunks

    def close(self):
        self.closed = True


class FakeHttp:
    def __init__(self, response):
        self.response = response
        self.calls: list[dict] = []

    def stream(self, service, method, url, *, headers=None, timeout=None):
        self.calls.append({"url": url, "headers": headers or {}})
        return self.response


def test_segment_is_streamed_with_range(monkeypatch, client):
    fake = FakeResponse(
        206,
        {
            "content-type": "video/mp2t",
            "content-range": "bytes 0-3/100",
            "accept-ranges": "bytes",
            "content-length": "4",
        },
        [b"data"],
    )
    http = FakeHttp(fake)
    monkeypatch.setattr(iptv_router, "get_http", lambda: http)

    response = client.get(
        "/api/iptv/hls",
        params={"url": "http://93.184.216.34/seg.ts"},
        headers={"Range": "bytes=0-3"},
    )

    assert response.status_code == 206
    assert response.content == b"data"
    assert response.headers["content-range"] == "bytes 0-3/100"
    assert http.calls[0]["headers"]["Range"] == "bytes=0-3"
    assert fake.closed  # поток закрыт после отдачи


def test_segment_is_capped_by_size_limit(monkeypatch, client):
    fake = FakeResponse(200, {"content-type": "video/mp2t"}, [b"0123456789"])
    http = FakeHttp(fake)
    monkeypatch.setattr(iptv_router, "get_http", lambda: http)
    settings = get_settings().model_copy(update={"iptv_max_segment_bytes": 4})
    monkeypatch.setattr(iptv_router, "app_settings", lambda: settings)

    response = client.get(
        "/api/iptv/hls", params={"url": "http://93.184.216.34/seg.ts"}
    )

    assert response.content == b"0123"


def test_hls_playlist_is_rewritten(monkeypatch, client):
    body = b"#EXTM3U\n#EXTINF:5,\nseg.ts\n"
    fake = FakeResponse(200, {"content-type": "application/vnd.apple.mpegurl"}, [body])
    http = FakeHttp(fake)
    monkeypatch.setattr(iptv_router, "get_http", lambda: http)

    response = client.get(
        "/api/iptv/hls", params={"url": "http://93.184.216.34/list.m3u8"}
    )

    assert response.status_code == 200
    assert (
        "/api/iptv/hls?url=http%3A%2F%2F93.184.216.34%2Fseg.ts" in response.text
    )


def test_dns_resolution_is_cached(monkeypatch):
    calls: list[str] = []

    def fake_getaddrinfo(host, port):
        calls.append(host)
        return [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0))
        ]

    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)
    net_guard.reset_dns_cache()

    net_guard.assert_allowed_url("http://example.com/a.m3u8")
    net_guard.assert_allowed_url("http://example.com/b.m3u8")

    assert calls == ["example.com"]  # второй раз — из кэша


def test_private_address_still_blocked(monkeypatch):
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *_: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.5", 0))
        ],
    )
    net_guard.reset_dns_cache()

    with pytest.raises(ValueError):
        net_guard.assert_allowed_url("http://internal.example/x")
