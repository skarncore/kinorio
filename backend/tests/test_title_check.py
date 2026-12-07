from __future__ import annotations


def test_title_check_bypasses_cache_and_is_rate_limited(client):
    response = client.post("/api/titles/545611/check")
    assert response.status_code == 200
    payload = response.json()
    assert payload["state"] in ("ok", "quality_unknown", "no_release")
    assert "checked_at" in payload
    assert "releases" in payload

    again = client.post("/api/titles/545611/check")
    assert again.status_code == 429
