"""Лёгкая диагностика базы: медленные запросы и `database is locked`.

Счётчики живут в памяти процесса: их достаточно, чтобы понять, упирается
ли приложение в SQLite (и стоит ли думать про Postgres), или тормозит
сеть до TMDb/Jellyfin.
"""

from __future__ import annotations

import threading
from typing import Any

from .utils import utcnow

# запрос дольше этого считаем медленным
SLOW_QUERY_MS = 500.0


class DbStats:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._reset_locked()

    def reset(self) -> None:
        with self._lock:
            self._reset_locked()

    def _reset_locked(self) -> None:
        self.queries = 0
        self.slow = 0
        self.locked = 0
        self.max_ms = 0.0
        self.last_slow_at: str | None = None
        self.last_slow_sql: str | None = None
        self.last_locked_at: str | None = None
        self.last_locked_sql: str | None = None

    def record(self, ms: float, statement: str) -> bool:
        """Учесть запрос; True — если он медленный (для лога)."""
        slow = ms >= SLOW_QUERY_MS
        with self._lock:
            self.queries += 1
            if ms > self.max_ms:
                self.max_ms = round(ms, 1)
            if slow:
                self.slow += 1
                self.last_slow_at = utcnow().isoformat(timespec="seconds")
                self.last_slow_sql = " ".join(statement.split())[:300]
        return slow

    def record_locked(self, statement: str | None = None) -> None:
        with self._lock:
            self.locked += 1
            self.last_locked_at = utcnow().isoformat(timespec="seconds")
            if statement:
                self.last_locked_sql = " ".join(statement.split())[:300]

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "queries": self.queries,
                "slow": self.slow,
                "slow_threshold_ms": SLOW_QUERY_MS,
                "locked": self.locked,
                "max_ms": self.max_ms,
                "last_slow_at": self.last_slow_at,
                "last_slow_sql": self.last_slow_sql,
                "last_locked_at": self.last_locked_at,
                "last_locked_sql": self.last_locked_sql,
            }


db_stats = DbStats()
