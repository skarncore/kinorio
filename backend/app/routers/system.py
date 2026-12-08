from __future__ import annotations

import html
import random
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from sqlalchemy import text
from sqlalchemy.orm import Session

from ..cache import CACHE_SERVICES, cache
from ..circuit import BREAKER_SERVICES, breaker_snapshot, reset_breaker
from .. import torznab_config
from ..config import get_settings
from ..db import engine, get_db
from ..db_stats import db_stats
from ..feature_flags import flags
from ..metrics import metrics
from ..mocks import fixtures
from ..quality import PROFILE_LABELS
from ..schemas import ConfigOut, HealthOut
from ..services.tmdb import tmdb
from ..version import __version__

router = APIRouter(prefix="/api", tags=["system"])


@router.get("/health", response_model=HealthOut)
def health(db: Session = Depends(get_db)) -> HealthOut:
    settings = get_settings()
    try:
        db.execute(text("SELECT 1"))
        database = "ok"
    except Exception as exc:  # pragma: no cover
        database = f"error: {exc}"

    def state(value: str) -> str:
        if settings.is_mock:
            return "mock"
        return "configured" if value else "missing"

    return HealthOut(
        status="ok" if database == "ok" else "degraded",
        app=settings.app_name,
        version=__version__,
        mock_mode=settings.is_mock,
        database=database,
        upstreams={
            "tmdb": state(settings.tmdb_access_token or settings.tmdb_api_key),
            "jellyfin": state(settings.jellyfin_url and settings.jellyfin_api_key),
            "prowlarr": state(settings.prowlarr_url and settings.prowlarr_api_key),
            "radarr": state(settings.radarr_url and settings.radarr_api_key),
            "sonarr": state(settings.sonarr_url and settings.sonarr_api_key),
            "jellyseerr": state(settings.jellyseerr_url and settings.jellyseerr_api_key),
            "torznab": state(bool(torznab_config.indexers())),
        },
    )


@router.get("/system/db")
def database_stats() -> dict:
    """Счётчики запросов: медленные и блокировки базы."""
    settings = get_settings()
    snapshot = db_stats.snapshot()
    url = settings.database_url
    if url.startswith("sqlite:///"):
        path = Path(url.removeprefix("sqlite:///"))
        for suffix, key in (("", "file_bytes"), ("-wal", "wal_bytes")):
            try:
                snapshot[key] = path.with_name(path.name + suffix).stat().st_size
            except OSError:
                snapshot[key] = None
    elif url.startswith("postgresql"):
        try:
            with engine.connect() as connection:
                snapshot["database_bytes"] = int(
                    connection.exec_driver_sql(
                        "select pg_database_size(current_database())"
                    ).scalar()
                    or 0
                )
        except Exception:  # noqa: BLE001 — диагностика не должна ломать страницу
            snapshot["database_bytes"] = None
    snapshot["backend"] = "sqlite" if url.startswith("sqlite") else "postgresql"
    return snapshot


@router.get("/config", response_model=ConfigOut)
def config() -> ConfigOut:
    settings = get_settings()
    try:
        genres = tmdb().genres()
    except Exception:
        genres = fixtures.GENRES if settings.is_mock else []
    return ConfigOut(
        app_name=settings.app_name,
        mock_mode=settings.is_mock,
        genres=[{"id": int(g["id"]), "name": g["name"]} for g in genres],
        quality_profiles=[
            {"id": key, "label": label} for key, label in PROFILE_LABELS.items()
        ],
        feature_flags=flags.as_dict(),
        score_weights=settings.weights,
        preflight_budget=settings.prowlarr_max_candidates,
        default_user=settings.default_user_id,
    )


@router.get("/metrics")
def prometheus_metrics() -> Response:
    return Response(metrics.render(), media_type="text/plain; version=0.0.4")


@router.get("/system/connectivity")
def connectivity_check(force: bool = False) -> dict:
    """Внешние хосты: DNS, IP, HTTP-код и задержка (кэш на минуту)."""
    from ..services import connectivity

    return connectivity.run(force=force)


@router.get("/system/checks")
def service_checks() -> dict:
    """Проверка qBittorrent и эндпоинта серий Sonarr (кэш на час)."""
    from ..services import service_checks as checks

    return checks.get()


@router.post("/system/checks/run")
def service_checks_run() -> dict:
    from ..services import service_checks as checks

    return checks.get(force=True)


@router.get("/system/cache")
def cache_stats() -> dict:
    """Entries per cached service, including expired ones awaiting purge."""
    return cache.stats()


@router.get("/system/breakers")
def breakers() -> dict:
    """Circuit breaker state per upstream service."""
    return {"breakers": breaker_snapshot()}


@router.post("/system/breakers/reset")
def breakers_reset(service: str | None = None) -> dict:
    """Close open breakers now instead of waiting for the cooldown."""
    if service is not None and service not in BREAKER_SERVICES:
        allowed = ", ".join(BREAKER_SERVICES)
        raise HTTPException(
            status_code=400,
            detail=f"unknown service, expected one of: {allowed}",
        )
    return {"reset": reset_breaker(service), "breakers": breaker_snapshot()}


@router.post("/system/cache/purge")
def cache_purge() -> dict:
    """Delete expired cache rows now."""
    return {"removed": cache.purge_expired()}


@router.post("/system/cache/invalidate")
def cache_invalidate(service: str | None = None) -> dict:
    """Drop all rows of one service (or every service with service=all)."""
    if service == "all":
        removed = sum(cache.invalidate_service(item) for item in CACHE_SERVICES)
        return {"service": "all", "removed": removed}
    if service not in CACHE_SERVICES:
        allowed = ", ".join(("all",) + CACHE_SERVICES)
        raise HTTPException(
            status_code=400,
            detail=f"unknown service, expected one of: {allowed}",
        )
    return {"service": service, "removed": cache.invalidate_service(service)}



@router.get("/mock/poster/{tmdb_id}.svg")
def mock_poster(tmdb_id: int) -> Response:
    if not get_settings().is_mock:
        raise HTTPException(status_code=404, detail="mock mode is disabled")
    movie = fixtures.find(tmdb_id)
    title = movie["title"] if movie else f"TMDb {tmdb_id}"
    year = movie.get("year") if movie else ""
    rng = random.Random(tmdb_id)
    hue = rng.randint(0, 359)
    hue2 = (hue + rng.randint(20, 70)) % 360
    safe_title = html.escape(title[:30])
    initial = html.escape((title.strip()[:1] or "?").upper())
    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="500" height="750" viewBox="0 0 500 750">
  <defs>
    <linearGradient id="g" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="hsl({hue},45%,22%)"/>
      <stop offset="100%" stop-color="hsl({hue2},55%,9%)"/>
    </linearGradient>
  </defs>
  <rect width="500" height="750" fill="url(#g)"/>
  <circle cx="420" cy="120" r="150" fill="hsl({hue2},60%,30%)" opacity="0.35"/>
  <circle cx="90" cy="640" r="120" fill="hsl({hue},55%,26%)" opacity="0.25"/>
  <text x="250" y="430" text-anchor="middle" fill="#f4f4f5" opacity="0.92"
        font-family="Georgia, serif" font-size="190" font-weight="700">{initial}</text>
  <rect x="0" y="640" width="500" height="110" fill="black" opacity="0.35"/>
  <text x="40" y="712" fill="#d4d4d8" font-family="Helvetica, Arial, sans-serif" font-size="22">{year} · {safe_title}</text>
</svg>"""
    return Response(content=svg, media_type="image/svg+xml")
