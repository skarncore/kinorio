from __future__ import annotations


def test_episodes_ready_retries_until_sonarr_creates_them(monkeypatch):
    """После добавления сериала Sonarr отдаёт серии не сразу."""
    from app.services import series

    calls = {"count": 0}

    class FakeClient:
        def episodes(self, series_id: int):
            calls["count"] += 1
            if calls["count"] < 3:
                return []
            return [{"id": 1, "seasonNumber": 1, "episodeNumber": 1}]

    monkeypatch.setattr(series.time, "sleep", lambda _seconds: None)

    episodes = series._episodes_ready(FakeClient(), 1, attempts=5)

    assert episodes
    assert calls["count"] == 3
