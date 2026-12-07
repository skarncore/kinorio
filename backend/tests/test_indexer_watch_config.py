from __future__ import annotations

from app.services import indexer_watch


def test_check_now_uses_configured_slug_and_id(db, monkeypatch):
    from types import SimpleNamespace

    monkeypatch.setattr(
        indexer_watch, "get_settings", lambda: SimpleNamespace(is_mock=False)
    )
    calls: list[int] = []

    class FakeProwlarr:
        def test_indexer(self, indexer_id: int):
            calls.append(indexer_id)
            return True, "ok"

    monkeypatch.setattr(indexer_watch, "prowlarr", lambda: FakeProwlarr())

    result = indexer_watch.check_now("movies-q")

    assert calls == [2]
    assert result["indexer"] == "movies-q"
    assert result["label"] == "CinePick · Movies Q"
    assert result["ok"] is True


def test_check_now_without_configured_indexer():
    result = indexer_watch.check_now("does-not-exist")
    assert result["ok"] is False
    assert result["message"] == "indexer not configured"


def test_schedule_view_uses_generic_settings(monkeypatch):
    from app.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "indexer_schedule_enabled", True)
    monkeypatch.setattr(settings, "indexer_hours_start", 8)
    monkeypatch.setattr(settings, "indexer_hours_end", 20)

    assert indexer_watch._schedule_view() == {
        "enabled": True,
        "start": 8,
        "end": 20,
    }
