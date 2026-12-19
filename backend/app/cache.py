from __future__ import annotations

import hashlib
import json
import logging
import threading
from contextlib import contextmanager
from datetime import timedelta
from typing import Any, Callable, Iterator

from sqlalchemy import case, delete, func, select
from sqlalchemy.exc import OperationalError

from .db import session_scope
from .metrics import metrics
from .models import ApiCache
from .utils import utcnow

log = logging.getLogger(__name__)

_MISS = object()

# Запись в кэш — best-effort. Если другой поток уже пишет, лучше пропустить
# запись, чем блокировать запрос на минуты: раньше общий _write_lock
# удерживался всё время ретраев и превращал кэш в точку зависания API.
WRITE_LOCK_TIMEOUT = 2.0

# Один DELETE на 500 ключей: раньше purge/invalidate удаляли всё одной
# транзакцией, и такая запись держала блокировку до 14 секунд.
DELETE_BATCH = 500

# Services that write to api_cache; used by /api/system/cache.
CACHE_SERVICES = ("tmdb", "jellyfin", "prowlarr", "sonarr", "status", "iptv")


def make_key(service: str, *parts: Any, **params: Any) -> str:
    payload = json.dumps(
        {"parts": parts, "params": params}, sort_keys=True, ensure_ascii=False, default=str
    )
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:40]
    return f"{service}:{digest}"


class TTLCache:
    """SQLite-backed TTL cache with single-flight per key."""

    def __init__(self) -> None:
        self._locks: dict[str, threading.Lock] = {}
        self._guard = threading.Lock()
        self._write_lock = threading.Lock()

    # -- low level ---------------------------------------------------------
    @contextmanager
    def _write_guard(self) -> Iterator[bool]:
        """Короткая попытка взять общий write-lock. Не ждём бесконечно."""
        if not self._write_lock.acquire(timeout=WRITE_LOCK_TIMEOUT):
            yield False
            return
        try:
            yield True
        finally:
            self._write_lock.release()

    def get(self, key: str) -> object:
        try:
            with session_scope() as db:
                row = db.get(ApiCache, key)
                if row is None:
                    return _MISS
                if row.expires_at <= utcnow():
                    # Не удаляем просроченную строку на месте: DELETE — это
                    # запись, она ждала бы SQLite-lock под общим локом и
                    # блокировала остальные чтения кэша. Чистит purge_cache.
                    return _MISS
                value = json.loads(row.value_json)
                metrics.inc("cache_hits_total", service=row.service)
                return value
        except Exception:  # pragma: no cover - cache must never break requests
            log.exception("cache read failed for %s", key)
            return _MISS

    def get_many(self, keys: list[str]) -> dict[str, Any]:
        """Читает много ключей одним запросом к api_cache.

        Нужно для горячих путей, которые иначе делают сотни отдельных
        SELECT-ов (например, статусы проб потоков IPTV на странице каналов).
        """
        unique = list(dict.fromkeys(key for key in keys if key))
        if not unique:
            return {}
        now = utcnow()
        result: dict[str, Any] = {}
        chunk_size = 500
        for start in range(0, len(unique), chunk_size):
            chunk = unique[start : start + chunk_size]
            try:
                with session_scope() as db:
                    rows = db.execute(
                        select(
                            ApiCache.key,
                            ApiCache.service,
                            ApiCache.value_json,
                            ApiCache.expires_at,
                        ).where(ApiCache.key.in_(chunk))
                    ).all()
                    for key, service, value_json, expires_at in rows:
                        if expires_at <= now:
                            continue
                        result[key] = json.loads(value_json)
                        metrics.inc("cache_hits_total", service=service)
            except Exception:  # pragma: no cover - cache must never break requests
                log.exception("cache bulk read failed for %s keys", len(chunk))
        return result

    def contains(self, key: str) -> bool:
        return self.get(key) is not _MISS

    def set(self, service: str, key: str, value: Any, ttl: int) -> None:
        if ttl <= 0:
            return
        expires_at = utcnow() + timedelta(seconds=ttl)
        payload = json.dumps(value, ensure_ascii=False, default=str)
        with self._write_guard() as locked:
            if not locked:
                log.debug("cache write skipped: write lock is busy (%s)", key)
                return
            try:
                with session_scope() as db:
                    row = db.get(ApiCache, key)
                    if row is None:
                        db.add(
                            ApiCache(
                                key=key,
                                service=service,
                                value_json=payload,
                                expires_at=expires_at,
                            )
                        )
                    else:
                        row.value_json = payload
                        row.service = service
                        row.expires_at = expires_at
                        row.created_at = utcnow()
                    db.commit()
            except OperationalError:
                # SQLite занят длинной записью: кэш — не повод ждать
                # очередные 15 секунд, следующий запрос запишет заново.
                log.warning("cache write skipped: database is busy (%s)", key)
            except Exception:  # pragma: no cover
                log.exception("cache write failed for %s", key)

    def delete(self, key: str) -> None:
        with self._write_guard() as locked:
            if not locked:
                log.debug("cache delete skipped: write lock is busy (%s)", key)
                return
            try:
                with session_scope() as db:
                    row = db.get(ApiCache, key)
                    if row is not None:
                        db.delete(row)
                        db.commit()
            except Exception:  # pragma: no cover
                log.exception("cache delete failed for %s", key)

    def _delete_batched(self, condition) -> int:
        """Удаляет строки пачками по DELETE_BATCH с отдельными коммитами."""
        table = ApiCache.__table__
        total = 0
        while True:
            with self._write_guard() as locked:
                if not locked:
                    log.debug("cache delete skipped: write lock is busy")
                    return total
                try:
                    with session_scope() as db:
                        keys = (
                            db.execute(
                                select(table.c.key).where(condition).limit(DELETE_BATCH)
                            )
                            .scalars()
                            .all()
                        )
                        if not keys:
                            return total
                        deleted = db.execute(
                            delete(table).where(table.c.key.in_(keys))
                        )
                        db.commit()
                        total += int(deleted.rowcount or 0)
                except OperationalError:
                    # база занята: остаток удалит следующий проход
                    log.warning("cache delete skipped: database is busy")
                    return total
                except Exception:  # pragma: no cover
                    log.exception("cache delete failed")
                    return total
            if len(keys) < DELETE_BATCH:
                return total

    def invalidate_service(self, service: str) -> int:
        return self._delete_batched(ApiCache.service == service)

    def stats(self) -> dict[str, object]:
        now = utcnow()
        with session_scope() as db:
            rows = (
                db.query(
                    ApiCache.service,
                    func.count(ApiCache.key),
                    func.sum(case((ApiCache.expires_at <= now, 1), else_=0)),
                    func.sum(func.length(ApiCache.value_json)),
                )
                .group_by(ApiCache.service)
                .all()
            )
        services = [
            {
                "service": service,
                "entries": int(entries or 0),
                "expired": int(expired or 0),
                "bytes": int(size or 0),
            }
            for service, entries, expired, size in rows
        ]
        services.sort(key=lambda item: str(item["service"]))
        return {
            "services": services,
            "entries": sum(int(item["entries"]) for item in services),
            "expired": sum(int(item["expired"]) for item in services),
            "bytes": sum(int(item["bytes"]) for item in services),
        }

    def purge_expired(self) -> int:
        return self._delete_batched(ApiCache.expires_at <= utcnow())

    # -- single flight -----------------------------------------------------
    def _lock_for(self, key: str) -> threading.Lock:
        with self._guard:
            lock = self._locks.get(key)
            if lock is None:
                if len(self._locks) > 4000:
                    self._locks = {k: v for k, v in self._locks.items() if v.locked()}
                lock = threading.Lock()
                self._locks[key] = lock
            return lock

    def get_or_load(
        self,
        service: str,
        key: str,
        ttl: int,
        loader: Callable[[], Any],
        *,
        ttl_for: Callable[[Any], int] | None = None,
    ) -> Any:
        cached = self.get(key)
        if cached is not _MISS:
            return cached

        lock = self._lock_for(key)
        with lock:
            cached = self.get(key)
            if cached is not _MISS:
                return cached
            value = loader()
            effective_ttl = ttl_for(value) if ttl_for else ttl
            self.set(service, key, value, effective_ttl)
            return value


cache = TTLCache()
