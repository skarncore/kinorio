from __future__ import annotations

from datetime import datetime, timedelta, timezone


def test_second_pass_blocked_by_file_lock(monkeypatch):
    """api и воркер — разные процессы: второй проход должен упереться в блокировку."""
    from app.services import calendar_checks as checks

    calls: list[int] = []
    monkeypatch.setattr(checks, "refresh", lambda **kwargs: calls.append(1) or 1)

    with checks._PassLock() as acquired:
        assert acquired is True
        assert checks.run_pass() == 0

    assert calls == [], "пока держится блокировка, refresh не должен запускаться"
    assert checks.run_pass() == 1


def test_state_ignores_stale_running_flag():
    from app.services import calendar_checks as checks

    old = (datetime.now(timezone.utc) - timedelta(hours=5)).isoformat()
    checks._save_state(running=True, started_at=old)
    assert checks.state()["running"] is False

    checks._save_state(running=True, started_at=datetime.now(timezone.utc).isoformat())
    assert checks.state()["running"] is True

    checks._save_state(running=False)
