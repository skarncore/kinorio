from __future__ import annotations

import re
import threading
import time
from collections import defaultdict
from typing import Any

_LABEL_CLEAN = re.compile(r"[^a-zA-Z0-9_]")


def _clean(value: Any) -> str:
    return _LABEL_CLEAN.sub("_", str(value))[:80]


class Metrics:
    """Minimal in-process Prometheus registry (no external dependency)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._counters: dict[tuple[str, tuple[tuple[str, str], ...]], float] = defaultdict(float)
        self._observations: dict[tuple[str, tuple[tuple[str, str], ...]], list[float]] = defaultdict(list)

    def inc(self, name: str, value: float = 1.0, **labels: str) -> None:
        key = (name, tuple(sorted((k, _clean(v)) for k, v in labels.items())))
        with self._lock:
            self._counters[key] += value

    def observe(self, name: str, seconds: float, **labels: str) -> None:
        key = (name, tuple(sorted((k, _clean(v)) for k, v in labels.items())))
        with self._lock:
            bucket = self._observations[key]
            bucket.append(seconds)
            if len(bucket) > 1000:
                bucket.pop(0)

    def counter_value(self, name: str, **labels: str) -> float:
        key = (name, tuple(sorted((k, _clean(v)) for k, v in labels.items())))
        with self._lock:
            return self._counters.get(key, 0.0)

    def render(self) -> str:
        lines: list[str] = []
        with self._lock:
            counters = dict(self._counters)
            observations = {k: list(v) for k, v in self._observations.items()}

        known = {
            "api_calls_total",
            "cache_hits_total",
            "rate_limit_hits_total",
            "preflight_unknown_total",
            "circuit_opens_total",
        }
        counter_names = sorted(known | {name for name, _ in counters})
        for name in counter_names:
            lines.append(f"# TYPE {name} counter")
            for (counter_name, labels), value in sorted(counters.items()):
                if counter_name == name:
                    lines.append(f"{name}{_fmt(labels)} {value:g}")

        summarised: dict[str, list[tuple[tuple[tuple[str, str], ...], list[float]]]] = {}
        for (name, labels), values in observations.items():
            summarised.setdefault(name, []).append((labels, values))
        for name in sorted(summarised):
            lines.append(f"# TYPE {name} summary")
            for labels, values in summarised[name]:
                lines.append(f"{name}_count{_fmt(labels)} {len(values)}")
                lines.append(f"{name}_sum{_fmt(labels)} {sum(values):.6f}")

        return "\n".join(lines) + ("\n" if lines else "")

    def reset(self) -> None:
        with self._lock:
            self._counters.clear()
            self._observations.clear()


def _fmt(labels: tuple[tuple[str, str], ...]) -> str:
    if not labels:
        return ""
    body = ",".join(f'{k}="{v}"' for k, v in labels)
    return "{" + body + "}"


metrics = Metrics()


class Timer:
    def __init__(self, name: str, **labels: str) -> None:
        self.name = name
        self.labels = labels
        self.started = 0.0

    def __enter__(self) -> "Timer":
        self.started = time.monotonic()
        return self

    def __exit__(self, *exc: object) -> None:
        metrics.observe(self.name, time.monotonic() - self.started, **self.labels)
