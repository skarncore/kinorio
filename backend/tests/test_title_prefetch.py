from __future__ import annotations


def test_prefetch_bundle_is_throttled(monkeypatch):
    from app.services import title_feed

    monkeypatch.setattr(title_feed, "_prefetched", {})
    started = title_feed.prefetch_bundle(808, "movie")
    again = title_feed.prefetch_bundle(808, "movie")
    assert started is True
    assert again is False


def test_prefetch_endpoint_returns_202(client):
    response = client.post("/api/titles/808/prefetch?media_type=movie")
    assert response.status_code == 202
    assert "started" in response.json()
