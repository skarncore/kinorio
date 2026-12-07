from __future__ import annotations

import time

import pytest

from app.circuit import CircuitBreaker
from app.http import CircuitOpen, UpstreamError, parse_retry_after


def test_breaker_opens_after_threshold_and_probes():
    breaker = CircuitBreaker("test", threshold=2, cooldown=0.05, max_cooldown=0.1)
    calls = {"n": 0}

    def failing():
        calls["n"] += 1
        raise UpstreamError("test", "boom", status=500)

    with pytest.raises(UpstreamError):
        breaker.call(failing)
    with pytest.raises(UpstreamError):
        breaker.call(failing)
    assert breaker.is_open is True

    with pytest.raises(CircuitOpen):
        breaker.call(failing)
    assert calls["n"] == 2

    time.sleep(0.2)

    def ok():
        calls["n"] += 1
        return "ok"

    assert breaker.call(ok) == "ok"
    assert breaker.is_open is False
    assert calls["n"] == 3


def test_breaker_ignores_non_upstream_errors():
    breaker = CircuitBreaker("test", threshold=1)
    with pytest.raises(ValueError):
        breaker.call(lambda: (_ for _ in ()).throw(ValueError("bug")))
    assert breaker.is_open is False


def test_parse_retry_after():
    assert parse_retry_after("12") == 12
    assert parse_retry_after(None) is None
    assert parse_retry_after("Wed, 21 Oct 2015 07:28:00 GMT") == 0
    assert parse_retry_after("nonsense") is None
