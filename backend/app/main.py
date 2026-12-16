from __future__ import annotations

import base64
import logging
import secrets
import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from .cache import cache
from .config import get_settings
from .db import SessionLocal, init_db
from .device_auth import verify_token
from .http import UpstreamError, reset_http
from .models import Device, User
from .version import __version__
from .routers import (
    analytics,
    app as app_router,
    catalog,
    downloads,
    history,
    images,
    iptv,
    library,
    pairing,
    people,
    playback,
    previews,
    requests,
    search,
    series,
    sessions,
    settings as settings_router,
    setup as setup_router,
    system,
    torznab,
    watchlist,
    webhooks,
)

log = logging.getLogger(__name__)


def _ensure_user() -> None:
    settings = get_settings()
    with SessionLocal() as db:
        if db.get(User, settings.default_user_id) is None:
            db.add(
                User(
                    id=settings.default_user_id,
                    name=settings.default_user_name,
                    role="admin",
                )
            )
            db.commit()


def _start_cache_purge(stop: threading.Event) -> None:
    """Periodic cleanup so expired rows don't pile up without the worker."""
    interval = get_settings().cache_purge_interval
    if interval <= 0:
        return

    def loop() -> None:
        while not stop.wait(interval):
            try:
                removed = cache.purge_expired()
                if removed:
                    log.info("cache: purged %s expired rows", removed)
            except Exception:  # pragma: no cover - cleanup must never crash the app
                log.exception("cache purge failed")

    threading.Thread(target=loop, name="cache-purge", daemon=True).start()


@asynccontextmanager
async def lifespan(app: FastAPI):
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    from .logging_utils import install_file_logging, install_log_redaction

    install_log_redaction()
    install_file_logging("api")
    init_db()
    _ensure_user()
    from .runtime_settings import load_overrides

    load_overrides()
    removed = cache.purge_expired()
    if removed:
        log.info("cache: purged %s expired rows on startup", removed)
    purge_stop = threading.Event()
    _start_cache_purge(purge_stop)
    # Прогрев каталога IPTV в фоне: не блокирует старт приложения.
    if not get_settings().is_mock:
        def warm_iptv() -> None:
            try:
                from .services import iptv

                iptv.channels()
            except Exception:
                pass

        threading.Thread(target=warm_iptv, name="iptv-warmup", daemon=True).start()

        # Ленты главной собираем сразу, чтобы первый заход не ждал TMDb.
        def warm_home() -> None:
            # даём приложению подняться и обслужить первые запросы
            import time as _time

            _time.sleep(20)
            try:
                from .services import calendar_feed, title_feed
                from .services.home_feed import warm

                warm()
                title_feed.warm_trending()
                calendar_feed.warm()
            except Exception:
                pass

        threading.Thread(target=warm_home, name="home-feed-warmup", daemon=True).start()

    # Незавершённая переиндексация продолжается с того же места.
    if not get_settings().is_mock:
        from .services.calendar_checks import resume_if_needed

        resume_if_needed()

    scheduler = None
    if get_settings().enable_worker:
        from .worker import start_worker

        scheduler = start_worker()
    yield
    purge_stop.set()
    if scheduler is not None:
        scheduler.shutdown(wait=False)
    reset_http()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        version=__version__,
        description="Три трейлера — один выбор. Self-hosted помощник для Jellyfin.",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def basic_auth(request: Request, call_next):
        """Пароль на доступ по локальной сети.

        Без пароля наружу не пускаем: только loopback и явный флаг
        WEB_ALLOW_ANONYMOUS. Torznab-прокси и APK не трогаем — у них свои
        механизмы, а healthcheck нужен мониторингу.

        `/api/auth/basic` — служебный подзапрос nginx (`auth_request`) перед
        отдачей HTML-документа. 204 разрешает страницу, 401 заставляет
        браузер спросить логин и пароль и запомнить их для всего origin.
        Без этого интерфейс ходит с заголовком из JS, а `<img>` и `<video>`
        его не получают: постеры и обложки отвечали 401.
        """
        settings = get_settings()
        password = (settings.web_auth_password or "").strip()
        path = request.url.path
        request.state.auth_type = "public"
        probe = path == "/api/auth/basic"
        if not probe and (
            path.startswith("/torznab")
            or path.startswith("/api/webhooks")
            or path.startswith("/api/app/")
            or path.startswith("/api/setup")
            or path == "/api/pair/claim"
            or path == "/api/health"
        ):
            return await call_next(request)
        client = request.client.host if request.client else ""
        if client in ("127.0.0.1", "::1"):
            request.state.auth_type = "local"
            if probe:
                return Response(status_code=204)
            return await call_next(request)

        user = ""
        pwd = ""
        header = request.headers.get("authorization", "")
        if header.startswith("Basic "):
            try:
                decoded = base64.b64decode(header[6:]).decode("utf-8", "ignore")
            except Exception:
                decoded = ""
            user, _, pwd = decoded.partition(":")

        def allow() -> Response | None:
            """Подзапросу nginx отвечаем кодом, обычный запрос пропускаем дальше."""
            return Response(status_code=204) if probe else None

        if user.startswith("tv-"):
            with SessionLocal() as db:
                device = (
                    db.query(Device)
                    .filter(Device.username == user, Device.revoked.is_(False))
                    .first()
                )
                if device is not None and verify_token(pwd, device.password_hash):
                    request.state.auth_type = "device"
                    request.state.device_id = device.id
                    return allow() or await call_next(request)
            return Response(
                status_code=401,
                content="Устройство отозвано или пароль неверен",
                headers={"WWW-Authenticate": 'Basic realm="CinePick"'},
            )

        if not password:
            if settings.web_allow_anonymous:
                request.state.auth_type = "anonymous"
                return allow() or await call_next(request)
            if probe:
                # Пароля ещё нет (мастер не пройден): документ должен
                # открываться, иначе до мастера не добраться. Сам API
                # остаётся закрытым — fail-closed.
                return Response(status_code=204)
            # fail-closed: без пароля админ-API доступен только с loopback
            return Response(
                status_code=401,
                content=(
                    "Доступ по сети закрыт: задайте пароль в настройках "
                    "(WEB_AUTH_PASSWORD) или включите WEB_ALLOW_ANONYMOUS=true"
                ),
                media_type="text/plain",
            )
        username = settings.web_auth_user or "cinepick"
        if user and secrets.compare_digest(user, username) and secrets.compare_digest(
            pwd, password
        ):
            request.state.auth_type = "web"
            return allow() or await call_next(request)
        return Response(
            status_code=401,
            content="Требуется авторизация",
            headers={"WWW-Authenticate": 'Basic realm="CinePick"'},
        )

    @app.exception_handler(UpstreamError)
    async def upstream_error_handler(_request: Request, exc: UpstreamError) -> JSONResponse:
        return JSONResponse(
            status_code=502,
            content={"detail": f"Внешний сервис недоступен: {exc.service} ({exc.message})"},
        )

    for module in (
        app_router,
        system,
        search,
        sessions,
        requests,
        history,
        images,
        iptv,
        watchlist,
        analytics,
        library,
        pairing,
        people,
        playback,
        previews,
        webhooks,
        settings_router,
        setup_router,
        downloads,
        series,
        catalog,
        torznab,
    ):
        app.include_router(module.router)

    dist = Path(settings.frontend_dist)
    if dist.exists():
        assets = dist / "assets"
        if assets.exists():
            app.mount("/assets", StaticFiles(directory=assets), name="assets")

        @app.get("/{full_path:path}", include_in_schema=False)
        async def spa(full_path: str):
            if full_path.startswith("api/"):
                return JSONResponse(status_code=404, content={"detail": "not found"})
            # путь может прийти как //etc/passwd или с ..: отдаём только то,
            # что реально лежит внутри dist, иначе это чтение любого файла
            root = dist.resolve()
            candidate = (dist / full_path).resolve()
            if (
                full_path
                and candidate.is_file()
                and candidate.is_relative_to(root)
            ):
                return FileResponse(candidate)
            return FileResponse(
                dist / "index.html",
                headers={"Cache-Control": "no-cache, must-revalidate"},
            )

    return app


app = create_app()
