from __future__ import annotations

import time

from app.config import Settings
from app.services import prowlarr as prowlarr_module


def test_search_starts_are_spaced(monkeypatch):
    """Старты поисков в Prowlarr идут не чаще интервала, а не пачкой."""
    settings = Settings(
        mock_mode="false",
        prowlarr_url="http://prowlarr.local:9696",
        prowlarr_api_key="secret",
        prowlarr_min_interval_seconds=0.05,
        prowlarr_concurrency=1,
    )
    monkeypatch.setattr(prowlarr_module, "get_settings", lambda: settings)
    monkeypatch.setattr(prowlarr_module, "_last_search_started", 0.0)
    monkeypatch.setattr(prowlarr_module, "_slots", None)

    client = prowlarr_module.ProwlarrClient()
    started: list[float] = []
    monkeypatch.setattr(
        client,
        "_search",
        lambda _query, _media="movie": started.append(time.monotonic()) or [],
    )

    for index in range(3):
        client._throttled_search(f"запрос {index}")

    gaps = [second - first for first, second in zip(started, started[1:])]
    assert len(gaps) == 2
    assert all(gap >= 0.04 for gap in gaps)
