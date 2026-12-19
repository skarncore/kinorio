from __future__ import annotations

import threading
import time
from datetime import timedelta

from sqlalchemy import select

from app.cache import cache
from app.db import SessionLocal
from app.models import ApiCache
from app.utils import utcnow


def test_cache_roundtrip_and_expiry(monkeypatch):
    cache.set("tmdb", "k1", {"a": 1}, ttl=60)
    assert cache.get("k1") == {"a": 1}
    assert cache.contains("k1") is True

    future = utcnow() + timedelta(seconds=120)
    monkeypatch.setattr("app.cache.utcnow", lambda: future)
    assert cache.contains("k1") is False


def test_single_flight_runs_loader_once():
    calls = {"n": 0}

    def loader():
        calls["n"] += 1
        time.sleep(0.15)
        return {"value": calls["n"]}

    results: list[dict] = []

    def worker():
        results.append(cache.get_or_load("tmdb", "single-flight", 60, loader))

    threads = [threading.Thread(target=worker) for _ in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert calls["n"] == 1
    assert results == [{"value": 1}] * 6


def test_negative_ttl_for_empty_result():
    cache.get_or_load(
        "prowlarr",
        "negative-key",
        900,
        lambda: [],
        ttl_for=lambda value: 600 if not value else 900,
    )
    with SessionLocal() as db:
        row = db.scalar(select(ApiCache).where(ApiCache.key == "negative-key"))
        assert row is not None
        delta = (row.expires_at - utcnow()).total_seconds()
        assert 550 < delta <= 600


def test_invalidate_service():
    cache.set("jellyfin", "lib", [1, 2], ttl=300)
    cache.invalidate_service("jellyfin")
    assert cache.contains("lib") is False


def test_get_many_returns_only_fresh_values():
    cache.set("iptv", "many-a", {"ok": True}, ttl=60)
    cache.set("iptv", "many-b", {"ok": False}, ttl=60)
    cache.set("iptv", "many-expired", {"ok": True}, ttl=60)
    with SessionLocal() as db:
        row = db.scalar(select(ApiCache).where(ApiCache.key == "many-expired"))
        row.expires_at = utcnow() - timedelta(seconds=1)
        db.commit()

    values = cache.get_many(["many-a", "many-b", "many-expired", "many-missing"])

    assert values == {"many-a": {"ok": True}, "many-b": {"ok": False}}


def test_expired_get_does_not_write():
    cache.set("tmdb", "expired-keep", {"a": 1}, ttl=60)
    with SessionLocal() as db:
        row = db.scalar(select(ApiCache).where(ApiCache.key == "expired-keep"))
        row.expires_at = utcnow() - timedelta(seconds=1)
        db.commit()

    assert cache.contains("expired-keep") is False

    with SessionLocal() as db:
        assert db.scalar(select(ApiCache).where(ApiCache.key == "expired-keep")) is not None

    assert cache.purge_expired() >= 1
    with SessionLocal() as db:
        assert db.scalar(select(ApiCache).where(ApiCache.key == "expired-keep")) is None


def test_get_does_not_wait_for_write_lock():
    cache.set("tmdb", "read-under-lock", {"a": 1}, ttl=60)
    cache._write_lock.acquire()
    try:
        started = time.monotonic()
        assert cache.get("read-under-lock") == {"a": 1}
        assert time.monotonic() - started < 0.5
    finally:
        cache._write_lock.release()


def test_set_skips_when_write_lock_busy(monkeypatch):
    monkeypatch.setattr("app.cache.WRITE_LOCK_TIMEOUT", 0.2)
    cache._write_lock.acquire()
    done = threading.Event()

    def writer():
        cache.set("tmdb", "skipped-when-busy", {"a": 1}, ttl=60)
        done.set()

    try:
        thread = threading.Thread(target=writer)
        thread.start()
        assert done.wait(timeout=2)
        thread.join(timeout=2)
    finally:
        cache._write_lock.release()

    assert cache.contains("skipped-when-busy") is False
    with SessionLocal() as db:
        assert db.scalar(select(ApiCache).where(ApiCache.key == "skipped-when-busy")) is None


def test_purge_skips_when_write_lock_busy(monkeypatch):
    monkeypatch.setattr("app.cache.WRITE_LOCK_TIMEOUT", 0.2)
    cache._write_lock.acquire()
    try:
        started = time.monotonic()
        assert cache.purge_expired() == 0
        assert time.monotonic() - started < 1.0
    finally:
        cache._write_lock.release()



def test_memoized_reuses_value_within_ttl():
    from app.services.base import memoized

    calls = {"count": 0}

    def load():
        calls["count"] += 1
        return ["item"]

    assert memoized("test:memo", 60, load) == ["item"]
    assert memoized("test:memo", 60, load) == ["item"]
    assert calls["count"] == 1  # второй вызов из кэша


def test_memoized_keys_are_independent():
    from app.services.base import memoized

    assert memoized("test:a", 60, lambda: 1) == 1
    assert memoized("test:b", 60, lambda: 2) == 2


def test_purge_expired_deletes_in_batches():
    """Большой purge не должен идти одной транзакцией: удаляем пачками."""
    from app.cache import DELETE_BATCH

    total = DELETE_BATCH * 2 + 7
    now = utcnow()
    with SessionLocal() as db:
        for index in range(total):
            db.add(
                ApiCache(
                    key=f"purge-{index}",
                    service="tmdb",
                    value_json="{}",
                    expires_at=now - timedelta(seconds=60),
                    created_at=now,
                )
            )
        db.commit()

    assert cache.purge_expired() == total

    with SessionLocal() as db:
        left = db.scalars(select(ApiCache.key).where(ApiCache.key.like("purge-%"))).all()
    assert left == []
