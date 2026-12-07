from __future__ import annotations

import threading
import time
from typing import Callable, TypeVar

from .config import Settings, get_settings
from .http import CircuitOpen, UpstreamError
from .metrics import metrics

T = TypeVar("T")

BREAKER_SERVICES = ("tmdb", "jellyfin", "prowlarr", "radarr", "sonarr", "jellyseerr")


class CircuitBreaker:
    """Per-service breaker: threshold failures -> cooldown -> one probe."""

    def __init__(
        self,
        service: str,
        *,
        threshold: int = 4,
        cooldown: float = 600,
        max_cooldown: float = 1800,
    ) -> None:
        self.service = service
        self.threshold = max(1, threshold)
        self.cooldown = max(0.001, cooldown)
        self.max_cooldown = max(self.cooldown, max_cooldown)
        self._lock = threading.Lock()
        self._failures = 0
        self._open_until = 0.0
        self._open_count = 0
        self._probing = False

    @property
    def is_open(self) -> bool:
        with self._lock:
            return self._open_until > time.monotonic()

    def retry_after(self) -> float:
        with self._lock:
            return max(0.0, self._open_until - time.monotonic())

    def call(self, fn: Callable[[], T]) -> T:
        trial = False
        with self._lock:
            now = time.monotonic()
            if self._open_until > now:
                raise CircuitOpen(self.service, self._open_until - now)
            if self._open_until and not self._probing:
                # cooldown elapsed: allow exactly one probe request
                self._probing = True
                trial = True

        try:
            result = fn()
        except UpstreamError as exc:
            with self._lock:
                self._probing = False
                if trial:
                    self._trip(exc.retry_after)
                else:
                    self._failures += 1
                    if self._failures >= self.threshold:
                        self._trip(exc.retry_after)
            raise
        except Exception:
            with self._lock:
                self._probing = False
            raise
        else:
            with self._lock:
                self._failures = 0
                self._open_until = 0.0
                self._open_count = 0
                self._probing = False
            return result

    def _trip(self, retry_after: float | None) -> None:
        self._open_count += 1
        cooldown = self.cooldown
        if retry_after and retry_after > 0:
            cooldown = max(cooldown, retry_after)
        cooldown = min(self.max_cooldown, cooldown * (2 ** (self._open_count - 1)))
        self._open_until = time.monotonic() + cooldown
        self._failures = 0
        metrics.inc("circuit_opens_total", service=self.service)

    def reset(self) -> None:
        with self._lock:
            self._failures = 0
            self._open_until = 0.0
            self._open_count = 0
            self._probing = False


_breakers: dict[str, CircuitBreaker] = {}
_guard = threading.Lock()


def get_breaker(service: str, settings: Settings | None = None) -> CircuitBreaker:
    settings = settings or get_settings()
    with _guard:
        breaker = _breakers.get(service)
        if breaker is None:
            breaker = CircuitBreaker(
                service,
                threshold=settings.breaker_failure_threshold,
                cooldown=settings.breaker_cooldown_seconds,
                max_cooldown=settings.breaker_max_cooldown_seconds,
            )
            _breakers[service] = breaker
        return breaker


def reset_breakers() -> None:
    with _guard:
        for breaker in _breakers.values():
            breaker.reset()
        _breakers.clear()


def breaker_snapshot() -> list[dict[str, object]]:
    with _guard:
        items = list(_breakers.items())
    snapshot = [
        {
            "service": service,
            "open": breaker.is_open,
            "retry_after": round(breaker.retry_after(), 1),
        }
        for service, breaker in items
    ]
    snapshot.sort(key=lambda item: str(item["service"]))
    return snapshot


def reset_breaker(service: str | None = None) -> list[str]:
    """Reset one breaker by service name, or every breaker when None."""
    with _guard:
        if service is None:
            names = list(_breakers)
            for breaker in _breakers.values():
                breaker.reset()
            return sorted(names)
        breaker = _breakers.get(service)
        if breaker is None:
            return []
        breaker.reset()
        return [service]
