from __future__ import annotations

import random
import re
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from typing import Any

from .circuit import get_breaker
from .config import Settings, get_settings
from .http import CircuitOpen, UpstreamError
from .metrics import Timer, metrics
from .quality import (
    evaluate_release,
    is_relevant_release,
    parse_release_title,
    pick_best_release,
    rank_releases,
)
from .services.prowlarr import ProwlarrClient, prowlarr

SUITABLE_STATES = {"ok"}


@dataclass
class PreflightResult:
    state: str  # ok | no_release | quality_unknown | unavailable | skipped_in_library
    release: dict[str, Any] | None = None
    release_info: dict[str, Any] = field(default_factory=dict)
    all_releases: list[dict[str, Any]] = field(default_factory=list)
    warning: str | None = None
    cached: bool = False
    # релизы, отброшенные фильтром названий, и индексаторы, которые их отдали
    dropped: list[dict[str, Any]] = field(default_factory=list)
    indexers: list[dict[str, Any]] = field(default_factory=list)

    @property
    def preflight_flag(self) -> str:
        return {
            "ok": "ok",
            "no_release": "no_release",
            "quality_unknown": "unavailable",
            "unavailable": "unavailable",
            "skipped": "not_checked",
            "skipped_in_library": "ok",
        }.get(self.state, "unavailable")


def _evaluate(
    releases: list[dict[str, Any]],
    profile: str,
    cached: bool,
    candidate: dict[str, Any] | None = None,
) -> PreflightResult:
    # экранки не рассматриваем никогда: CAM/TS/TC/SCR отбрасываем до рейтинга
    releases = [
        release
        for release in releases
        if not parse_release_title(str(release.get("title") or "")).cam
    ]
    if get_settings().download_exclude_3d:
        releases = [
            release
            for release in releases
            if not parse_release_title(str(release.get("title") or "")).is_3d
        ]
    if not releases:
        return PreflightResult("no_release", cached=cached)
    raw_releases = releases
    if candidate:
        names = [candidate.get("title"), candidate.get("original_title")]
        names.extend(candidate.get("alt_titles") or [])
        releases = [
            release
            for release in releases
            if is_relevant_release(
                str(release.get("title") or ""),
                *names,
                year=candidate.get("year"),
            )
        ]
    if not releases:
        warning = None
        all_releases: list[dict[str, Any]] = []
        dropped: list[dict[str, Any]] = []
        indexers: list[dict[str, Any]] = []
        if candidate and raw_releases:
            warning = (
                f"Релизы есть ({len(raw_releases)}), но название не сопоставилось"
            )
            all_releases = raw_releases
            dropped = [
                {
                    "title": str(release.get("title") or "")[:300],
                    "indexer": str(release.get("indexer") or ""),
                }
                for release in raw_releases[:5]
            ]
            seen: set[tuple[str, str]] = set()
            for release in raw_releases:
                name = str(release.get("indexer") or "").strip()
                raw_id = release.get("indexerId")
                key = (name.lower(), str(raw_id or ""))
                if key in seen or (not name and raw_id is None):
                    continue
                seen.add(key)
                indexers.append({"name": name, "id": raw_id})
        return PreflightResult(
            "no_release",
            warning=warning,
            all_releases=all_releases,
            dropped=dropped,
            indexers=indexers,
            cached=cached,
        )
    ranked = rank_releases(releases, profile)
    release, verdict = pick_best_release(releases, profile)
    if verdict is None:
        return PreflightResult("quality_unknown", cached=cached)
    info = verdict.info.as_dict()
    if verdict.matches is True:
        return PreflightResult(
            "ok",
            release=release,
            release_info=info,
            all_releases=ranked,
            cached=cached,
        )
    if verdict.matches is False:
        return PreflightResult(
            "no_release",
            release=release,
            release_info=info,
            all_releases=ranked,
            cached=cached,
            warning=verdict.reason,
        )
    return PreflightResult(
        "quality_unknown",
        release=release,
        release_info=info,
        all_releases=ranked,
        cached=cached,
        warning=verdict.reason,
    )


def run_preflight(
    candidates: list[dict[str, Any]],
    profile: str,
    *,
    client: ProwlarrClient | None = None,
    settings: Settings | None = None,
    budget: int | None = None,
    concurrency: int | None = None,
    jitter_ms: int | None = None,
    initial_suitable: int = 0,
    force: bool = False,
) -> dict[int, PreflightResult]:
    """Budgeted, cached, breaker-aware release check (FR-4 / §5.5)."""
    settings = settings or get_settings()
    client = client or prowlarr()
    budget = settings.prowlarr_max_candidates if budget is None else budget
    concurrency = max(1, (concurrency if concurrency is not None else settings.prowlarr_concurrency))
    jitter_ms = settings.prowlarr_jitter_ms if jitter_ms is None else jitter_ms

    results: dict[int, PreflightResult] = {}
    pending: list[dict[str, Any]] = []

    for candidate in candidates:
        if candidate.get("in_library"):
            results[candidate["tmdb_id"]] = PreflightResult("skipped_in_library")
            continue
        if force:
            pending.append(candidate)
            continue
        try:
            cached_hit = client.is_cached(
                candidate["title"],
                candidate.get("year"),
                str(candidate.get("media_type") or "movie"),
            )
        except Exception:
            cached_hit = False
        if cached_hit:
            results[candidate["tmdb_id"]] = PreflightResult("unavailable")
        else:
            pending.append(candidate)

    # Evaluate cached entries for free (no network, no budget).
    for candidate in [c for c in candidates if c["tmdb_id"] in results and results[c["tmdb_id"]].state == "unavailable"]:
        try:
            releases = client.releases(
                candidate["title"],
                candidate.get("year"),
                str(candidate.get("media_type") or "movie"),
            )
            results[candidate["tmdb_id"]] = _evaluate(
                releases, profile, cached=True, candidate=candidate
            )
        except Exception:
            results[candidate["tmdb_id"]] = PreflightResult("unavailable", cached=True)

    suitable = initial_suitable + sum(1 for r in results.values() if r.state in SUITABLE_STATES)
    used_budget = 0
    degraded = False

    def mark_unavailable(rest: list[dict[str, Any]]) -> None:
        nonlocal degraded
        degraded = True
        for candidate in rest:
            results[candidate["tmdb_id"]] = PreflightResult(
                "unavailable", warning="Проверка недоступна"
            )

    with Timer("preflight_duration_seconds"):
        queue = list(pending)
        with ThreadPoolExecutor(max_workers=concurrency) as pool:
            futures: dict[Any, dict[str, Any]] = {}

            def submit_next() -> bool:
                nonlocal used_budget
                if not queue or used_budget >= budget or suitable >= 3 or degraded:
                    return False
                candidate = queue.pop(0)
                if used_budget > 0 and jitter_ms:
                    time.sleep(random.uniform(jitter_ms * 0.7, jitter_ms * 1.3) / 1000)
                used_budget += 1
                futures[pool.submit(_search_one, client, candidate, profile, force)] = candidate
                return True

            for _ in range(concurrency):
                if not submit_next():
                    break

            while futures:
                done, _ = wait(list(futures.keys()), return_when=FIRST_COMPLETED)
                for future in done:
                    candidate = futures.pop(future)
                    try:
                        outcome = future.result()
                    except (UpstreamError, CircuitOpen):
                        results[candidate["tmdb_id"]] = PreflightResult(
                            "unavailable", warning="Проверка недоступна"
                        )
                        mark_unavailable(queue)
                        queue = []
                        continue
                    except Exception:
                        results[candidate["tmdb_id"]] = PreflightResult(
                            "unavailable", warning="Проверка недоступна"
                        )
                        mark_unavailable(queue)
                        queue = []
                        continue

                    results[candidate["tmdb_id"]] = outcome
                    if outcome.state in SUITABLE_STATES:
                        suitable += 1

                while len(futures) < concurrency and submit_next():
                    pass

    for candidate in pending:
        results.setdefault(
            candidate["tmdb_id"],
            PreflightResult("skipped", warning="Проверка не выполнялась (бюджет preflight)"),
        )

    unknown = sum(1 for r in results.values() if r.state in ("quality_unknown", "unavailable"))
    if unknown:
        metrics.inc("preflight_unknown_total", value=unknown)
    return results


def _search_titles(candidate: dict[str, Any]) -> list[str]:
    """Порядок запросов: английское название, затем русское.

    Индексаторы индексируют латиницу, поэтому английское
    название из TMDb находит больше: «My Neighbor Totoro» вместо
    «Мой сосед Тоторо». Русское остаётся фолбэком — часть релизов есть
    только под ним («Брат»), а у отечественного кино английского
    названия может не быть вовсе.

    Результаты всех запросов объединяются: останавливаться на первом
    непустом нельзя. Nyaa отвечает на английское название всегда, и тогда
    до индексатора с русским дубляжом запрос бы не дошёл.
    """
    names: list[str] = []

    def add(value: Any) -> None:
        name = str(value or "").strip()
        if name and all(name.lower() != existing.lower() for existing in names):
            names.append(name)

    for alt in candidate.get("alt_titles") or []:
        add(alt)
    add(candidate.get("title"))
    original = str(candidate.get("original_title") or "").strip()
    if original and re.search(r"[A-Za-z]", original):
        add(original)
    return names


def _search_one(
    client: ProwlarrClient, candidate: dict[str, Any], profile: str, force: bool = False
) -> PreflightResult:
    media_type = str(candidate.get("media_type") or "movie")
    year = candidate.get("year")

    def call() -> list[dict[str, Any]]:
        merged: list[dict[str, Any]] = []
        seen: set[tuple[str, str]] = set()
        for index, title in enumerate(_search_titles(candidate)):
            try:
                releases = client.releases(title, year, media_type, force=force)
            except Exception:
                # основной запрос должен падать как раньше, дополнительный —
                # не должен ломать проверку целиком
                if index == 0:
                    raise
                continue
            for release in releases:
                key = (str(release.get("title")), str(release.get("indexer")))
                if key in seen:
                    continue
                seen.add(key)
                merged.append(release)
        return merged

    releases = get_breaker("prowlarr").call(call)
    return _evaluate(releases, profile, cached=False, candidate=candidate)


def describe_candidate(candidate: dict[str, Any], profile: str) -> dict[str, Any]:
    """Debug helper: parse a synthetic release title without calling Prowlarr."""
    verdict = evaluate_release(str(candidate.get("release_title", "")), profile)
    info = verdict.info
    return {
        "matches": verdict.matches,
        "reason": verdict.reason,
        "resolution": info.resolution_label,
        "audio": info.audio_language,
        "hdr": info.hdr,
        "parsed": parse_release_title(str(candidate.get("release_title", ""))).as_dict(),
    }
