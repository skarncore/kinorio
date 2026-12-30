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


def test_image_cache_extension_lookup_and_fresh(tmp_path, monkeypatch):
    from app.services import image_cache

    monkeypatch.setattr(image_cache, "data_root", lambda: tmp_path)
    monkeypatch.setattr(image_cache, "_total_bytes", None)
    monkeypatch.setattr(image_cache, "_puts_since_prune", 0)
    key = "tmdb:https://image.tmdb.org/t/p/w500/abc.jpg"
    image_cache.store(key, b"jpeg-bytes", "image/jpeg")

    loaded = image_cache.load(key)
    assert loaded == (b"jpeg-bytes", "image/jpeg")
    assert image_cache.is_fresh(key, 60)
    assert image_cache.load("tmdb:missing") is None
    assert not image_cache.is_fresh("tmdb:missing", 60)


def test_image_cache_checks_prune_periodically(tmp_path, monkeypatch):
    from app.services import image_cache

    monkeypatch.setattr(image_cache, "data_root", lambda: tmp_path)
    monkeypatch.setattr(image_cache, "_total_bytes", 100)
    monkeypatch.setattr(image_cache, "_puts_since_prune", 0)
    calls: list[int] = []
    monkeypatch.setattr(
        image_cache, "_maybe_prune_async", lambda: calls.append(1)
    )
    for index in range(image_cache.PRUNE_EVERY):
        image_cache.store(f"k{index}", b"x" * 10, "image/jpeg")
    assert calls == [1]
    assert image_cache._total_bytes == 100 + image_cache.PRUNE_EVERY * 10


def test_image_cache_prune_removes_oldest_over_limit(tmp_path, monkeypatch):
    from app.services import image_cache

    monkeypatch.setattr(image_cache, "data_root", lambda: tmp_path)
    monkeypatch.setattr(image_cache, "MAX_BYTES", 30)
    monkeypatch.setattr(image_cache, "PRUNE_TO", 0.5)
    images = tmp_path / "images"
    images.mkdir()
    for index in range(4):
        path = images / f"file{index}.jpg"
        path.write_bytes(b"x" * 10)
        path.touch()
    removed = image_cache.prune()
    assert removed == 3
    assert image_cache._total_bytes == 10


def test_image_cache_skips_prune_scan_when_size_known(tmp_path, monkeypatch):
    from app.services import image_cache

    monkeypatch.setattr(image_cache, "data_root", lambda: tmp_path)
    monkeypatch.setattr(image_cache, "_total_bytes", 0)
    monkeypatch.setattr(image_cache, "_prune_running", False)
    calls: list[int] = []
    monkeypatch.setattr(image_cache, "prune", lambda: calls.append(1) or 0)
    image_cache._maybe_prune_async()
    assert calls == []
