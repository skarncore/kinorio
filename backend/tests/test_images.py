from __future__ import annotations


class FakeImageHttp:
    def __init__(self, content: bytes = b"png-bytes", content_type: str = "image/png"):
        self.content = content
        self.content_type = content_type
        self.calls: list[str] = []

    def request(self, service, method, url, **kwargs):
        self.calls.append(url)

        class Response:
            status_code = 200
            headers = {"content-type": self.content_type}
            content = self.content

        return Response()


def _patch(monkeypatch, fake):
    monkeypatch.setattr("app.routers.images.get_http", lambda: fake)
    return fake


def test_images_rejects_foreign_host(client):
    response = client.get(
        "/api/images", params={"url": "https://example.com/poster.jpg"}
    )
    assert response.status_code == 400


def test_images_requires_https(client):
    response = client.get(
        "/api/images", params={"url": "http://image.tmdb.org/t/p/w500/a.jpg"}
    )
    assert response.status_code == 400


def test_images_rejects_unknown_size(client):
    response = client.get(
        "/api/images",
        params={"url": "https://image.tmdb.org/t/p/w500/a.jpg", "size": "w9999"},
    )
    assert response.status_code == 400


def test_images_serves_and_caches(client, monkeypatch):
    fake = _patch(monkeypatch, FakeImageHttp())
    source = "https://image.tmdb.org/t/p/w500/cached-test.png"

    first = client.get("/api/images", params={"url": source})
    assert first.status_code == 200
    assert first.content == b"png-bytes"
    assert first.headers["cache-control"].startswith("public")
    etag = first.headers["etag"]

    # повторный запрос с валидатором — 304 без обращения к upstream
    second = client.get("/api/images", params={"url": source}, headers={"If-None-Match": etag})
    assert second.status_code == 304
    assert len(fake.calls) == 1


def test_images_size_rewrites_upstream_path(client, monkeypatch):
    fake = _patch(monkeypatch, FakeImageHttp())
    source = "https://image.tmdb.org/t/p/w500/size-test.png"
    response = client.get("/api/images", params={"url": source, "size": "w342"})
    assert response.status_code == 200
    assert fake.calls == ["https://image.tmdb.org/t/p/w342/size-test.png"]
