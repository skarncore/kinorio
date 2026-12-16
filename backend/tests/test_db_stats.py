from __future__ import annotations


def test_db_stats_counts_slow_queries_and_locks():
    from app.db_stats import DbStats

    stats = DbStats()
    assert stats.record(12.0, "SELECT 1") is False
    assert stats.record(750.0, "SELECT pg_sleep") is True
    stats.record_locked("INSERT INTO requests ...")

    snapshot = stats.snapshot()
    assert snapshot["queries"] == 2
    assert snapshot["slow"] == 1
    assert snapshot["locked"] == 1
    assert snapshot["max_ms"] >= 750
    assert snapshot["last_slow_sql"] == "SELECT pg_sleep"
    assert snapshot["last_locked_sql"].startswith("INSERT")
