from __future__ import annotations

import io
import json
import logging
import secrets
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..cache import cache
from ..config import get_settings
from ..db import get_db
from ..http import UpstreamError, get_http
from ..models import Setting
from ..schemas import JellyfinUserIn, JellyfinUsersOut, JellyfinUserOut
from ..runtime_settings import (
    save_service,
    save_setting,
    save_settings,
    service_by_id,
    settings_snapshot,
)
from ..services import arr_auth, jellyfin_setup, local_wiring
from ..services.jellyfin import jellyfin

router = APIRouter(prefix="/api/setup", tags=["setup"])

log = logging.getLogger(__name__)

COMPLETE_KEY = "setup_completed"
STARTED_KEY = "setup_started"
LAST_STEP_KEY = "setup_last_step"
WIRED_KEY = "setup_wired"


class SetupStatus(BaseModel):
    complete: bool
    configured: bool
    mock_mode: bool


class SetupState(BaseModel):
    complete: bool
    configured: bool
    mock_mode: bool
    last_step: str | None = None
    services: list[dict[str, Any]]


class ServicePatch(BaseModel):
    url: str | None = None
    api_key: str | None = None
    web_username: str | None = None
    web_password: str | None = None


class WebAuthPatch(BaseModel):
    username: str | None = None
    password: str | None = None


class ProgressIn(BaseModel):
    step: str


class JellyfinProvisionIn(BaseModel):
    url: str
    username: str
    password: str


class ArrAdminIn(BaseModel):
    username: str
    password: str


_RESERVED_PASSWORDS = {"admin", "password", "cinepick", "12345678", "qwerty123"}


def _validate_arr_admin(payload: ArrAdminIn) -> str:
    """Один логин для *arr: без пустых и словарных паролей."""
    username = payload.username.strip()
    if not username:
        raise HTTPException(status_code=400, detail="Укажите логин администратора")
    if len(payload.password) < 8:
        raise HTTPException(
            status_code=400, detail="Пароль администратора — не короче 8 символов"
        )
    if payload.password.lower() in _RESERVED_PASSWORDS:
        raise HTTPException(
            status_code=400, detail="Такой пароль слишком простой — выберите другой"
        )
    return username


class CheckResult(BaseModel):
    ok: bool
    message: str
    # ok | config | auth | not_found | rate_limit | server | timeout | network
    kind: str = "ok"
    status: int | None = None
    hint: str | None = None


class QbittorrentIn(BaseModel):
    url: str | None = None
    username: str | None = None
    password: str | None = None
    download_limit: int | None = None
    upload_limit: int | None = None


class QbittorrentState(BaseModel):
    url: str
    username: str
    password_set: bool
    download: int
    upload: int
    reachable: bool
    message: str | None = None


def _flag(db: Session, key: str) -> bool:
    row = db.get(Setting, key)
    return bool(row and row.value_json == "true")


def _set_flag(db: Session, key: str, value: bool) -> None:
    row = db.get(Setting, key)
    payload = "true" if value else "false"
    if row is None:
        db.add(Setting(key=key, value_json=payload))
    else:
        row.value_json = payload
    db.commit()


def _value(db: Session, key: str) -> Any:
    row = db.get(Setting, key)
    if row is None:
        return None
    try:
        return json.loads(row.value_json)
    except ValueError:
        return None


def _set_value(db: Session, key: str, value: Any) -> None:
    row = db.get(Setting, key)
    payload = json.dumps(value, ensure_ascii=False)
    if row is None:
        db.add(Setting(key=key, value_json=payload))
    else:
        row.value_json = payload
    db.commit()


def _tmdb_configured() -> bool:
    settings = get_settings()
    return bool(
        (settings.tmdb_access_token or "").strip()
        or (settings.tmdb_api_key or "").strip()
    )


def _require_access(request: Request) -> None:
    """Setup доступен с loopback или по bootstrap-ключу из .env.

    Пароль веб-доступа на первом запуске ещё не задан, поэтому обычная
    Basic-авторизация здесь не работает. Ключ задаётся в SETUP_TOKEN и
    присылается заголовком X-Setup-Token.
    """
    client = request.client.host if request.client else ""
    if client in ("127.0.0.1", "::1"):
        return
    token = (get_settings().setup_token or "").strip()
    provided = request.headers.get("x-setup-token", "")
    if token and secrets.compare_digest(provided, token):
        return
    raise HTTPException(
        status_code=403,
        detail=(
            "Setup по сети закрыт: задайте SETUP_TOKEN в .env и передайте его "
            "в заголовке X-Setup-Token"
        ),
    )


def _state(db: Session) -> SetupState:
    complete = _flag(db, COMPLETE_KEY)
    configured = _tmdb_configured()

    # Существующая установка: TMDb уже настроен, а флага setup ещё нет.
    # Помечаем её завершённой, чтобы обновление не гоняло через мастер.
    if not complete and configured and not _flag(db, STARTED_KEY):
        _set_flag(db, COMPLETE_KEY, True)
        complete = True
    elif not complete and not _flag(db, STARTED_KEY):
        # первый запуск: запоминаем, что мастер начат, чтобы перезапуск
        # API посреди настройки не считал установку «уже настроенной»
        _set_flag(db, STARTED_KEY, True)

    return SetupState(
        complete=complete,
        configured=configured,
        mock_mode=get_settings().is_mock,
        last_step=_value(db, LAST_STEP_KEY),
        services=settings_snapshot(),
    )


@router.get("/status", response_model=SetupStatus)
def setup_status(db: Session = Depends(get_db)) -> SetupStatus:
    """Публичный минимум для гейта приложения: без URL и списка сервисов."""
    state = _state(db)
    return SetupStatus(
        complete=state.complete,
        configured=state.configured,
        mock_mode=state.mock_mode,
    )


@router.get("/state", response_model=SetupState)
def setup_state(request: Request, db: Session = Depends(get_db)) -> SetupState:
    _require_access(request)
    return _state(db)


def _ensure_not_complete(db: Session) -> None:
    if _flag(db, COMPLETE_KEY):
        raise HTTPException(
            status_code=409,
            detail="Настройка уже завершена — измените параметры в разделе «Настройки»",
        )
    if not _flag(db, STARTED_KEY):
        _set_flag(db, STARTED_KEY, True)


@router.patch("/services/{service_id}", response_model=SetupState)
def setup_service(
    service_id: str,
    payload: ServicePatch,
    request: Request,
    db: Session = Depends(get_db),
) -> SetupState:
    _require_access(request)
    _ensure_not_complete(db)
    if service_by_id(service_id) is None:
        raise HTTPException(status_code=404, detail="unknown service")
    try:
        save_service(
            db,
            service_id,
            url=payload.url,
            api_key=payload.api_key,
            web_username=payload.web_username,
            web_password=payload.web_password,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _state(db)


@router.post("/web-auth", response_model=SetupState)
def setup_web_auth(
    payload: WebAuthPatch,
    request: Request,
    db: Session = Depends(get_db),
) -> SetupState:
    _require_access(request)
    _ensure_not_complete(db)
    if payload.username is not None:
        save_setting(db, "web_auth_user", payload.username.strip() or "cinepick")
    if payload.password is not None:
        save_setting(db, "web_auth_password", payload.password)
    return _state(db)


def _qbittorrent_state(message: str | None = None) -> QbittorrentState:
    from ..services.qbittorrent import qbittorrent

    settings = get_settings()
    if settings.is_mock:
        return QbittorrentState(
            url=settings.qbittorrent_url or "",
            username=settings.qbittorrent_username or "",
            password_set=bool(settings.qbittorrent_password),
            download=0,
            upload=0,
            reachable=True,
            message="mock-режим: проверка пропущена",
        )
    limits: dict[str, int] = {}
    reachable = False
    error = message
    if (
        settings.qbittorrent_url
        and settings.qbittorrent_username
        and settings.qbittorrent_password
    ):
        try:
            limits = qbittorrent().limits()
            reachable = True
        except Exception as exc:  # noqa: BLE001 — состояние не должно падать
            error = str(exc)
    return QbittorrentState(
        url=settings.qbittorrent_url or "",
        username=settings.qbittorrent_username or "",
        password_set=bool(settings.qbittorrent_password),
        download=int(limits.get("download") or 0),
        upload=int(limits.get("upload") or 0),
        reachable=reachable,
        message=error,
    )


@router.get("/qbittorrent", response_model=QbittorrentState)
def setup_qbittorrent_state(
    request: Request, db: Session = Depends(get_db)
) -> QbittorrentState:
    _require_access(request)
    _ensure_not_complete(db)
    return _qbittorrent_state()


@router.post("/jellyfin/provision", response_model=JellyfinUsersOut)
def provision_jellyfin(
    payload: JellyfinProvisionIn,
    request: Request,
    db: Session = Depends(get_db),
) -> JellyfinUsersOut:
    _require_access(request)
    _ensure_not_complete(db)
    url = payload.url.strip().rstrip("/")
    if not url:
        raise HTTPException(status_code=400, detail="Укажите адрес Jellyfin")
    try:
        result = jellyfin_setup.provision(url, payload.username, payload.password)
    except UpstreamError as exc:
        raise HTTPException(status_code=400, detail=f"Jellyfin: {exc.message}") from exc

    save_settings(
        db,
        {
            "jellyfin_url": url,
            "jellyfin_api_key": result["api_key"],
            "jellyfin_user_id": result["user_id"],
        },
    )
    cache.invalidate_service("jellyfin")
    settings = get_settings()
    return JellyfinUsersOut(
        users=[JellyfinUserOut(**item) for item in jellyfin().users()],
        selected=settings.jellyfin_user_id or "",
    )


@router.get("/jellyfin/users", response_model=JellyfinUsersOut)
def setup_jellyfin_users(
    request: Request, db: Session = Depends(get_db)
) -> JellyfinUsersOut:
    _require_access(request)
    _ensure_not_complete(db)
    settings = get_settings()
    return JellyfinUsersOut(
        users=[JellyfinUserOut(**item) for item in jellyfin().users()],
        selected=settings.jellyfin_user_id or "",
    )


@router.post("/jellyfin/user", response_model=JellyfinUsersOut)
def setup_jellyfin_user(
    payload: JellyfinUserIn,
    request: Request,
    db: Session = Depends(get_db),
) -> JellyfinUsersOut:
    _require_access(request)
    _ensure_not_complete(db)
    save_setting(db, "jellyfin_user_id", payload.user_id.strip())
    cache.invalidate_service("jellyfin")
    settings = get_settings()
    return JellyfinUsersOut(
        users=[JellyfinUserOut(**item) for item in jellyfin().users()],
        selected=settings.jellyfin_user_id or "",
    )


@router.post("/qbittorrent", response_model=QbittorrentState)
def setup_qbittorrent(
    payload: QbittorrentIn,
    request: Request,
    db: Session = Depends(get_db),
) -> QbittorrentState:
    _require_access(request)
    _ensure_not_complete(db)
    from ..services.qbittorrent import qbittorrent, reset_session

    values: dict[str, Any] = {}
    if payload.url is not None:
        values["qbittorrent_url"] = payload.url.strip().rstrip("/")
    if payload.username is not None:
        values["qbittorrent_username"] = payload.username.strip()
    if payload.password:
        values["qbittorrent_password"] = payload.password
    if values:
        save_settings(db, values)
        reset_session()

    limit_values = {
        key: value
        for key, value in (
            ("download", payload.download_limit),
            ("upload", payload.upload_limit),
        )
        if value is not None
    }
    message = None
    if limit_values and not get_settings().is_mock:
        try:
            qbittorrent().set_limits(**limit_values)
        except Exception as exc:  # noqa: BLE001 — лимиты не блокируют мастер
            message = f"Лимиты не применены: {exc}"
    return _qbittorrent_state(message)


_HINTS = {
    "config": "Проверьте, что адрес и ключ заполнены.",
    "auth": "Ключ не принят. Для TMDb подойдёт API Key (v3) или Read Access Token (v4).",
    "not_found": "Адрес отвечает, но нужного API нет. Проверьте порт и что это тот сервис.",
    "rate_limit": "Слишком много запросов. Подождите минуту и проверьте снова.",
    "server": "Ошибка на стороне сервиса или прокси. Ключ, скорее всего, ни при чём.",
    "timeout": (
        "Сервис не ответил за 4 секунды. Возможные причины: сервис занят или "
        "ещё запускается, медленный диск, VPN/прокси или блокировка на пути."
    ),
    "network": (
        "Нет соединения. Проверьте: сервис запущен, адрес и порт верны, из "
        "контейнера CinePick есть доступ в эту сеть, DNS и VPN/прокси не мешают."
    ),
    "unknown": "Проверьте адрес, ключ и доступность сервиса.",
}


def _classify(exc: UpstreamError) -> tuple[str, str | None]:
    status = exc.status
    text = (exc.message or "").lower()
    if status in (401, 403):
        return "auth", _HINTS["auth"]
    if status == 404:
        return "not_found", _HINTS["not_found"]
    if status == 429:
        return "rate_limit", _HINTS["rate_limit"]
    if status is not None and 500 <= status < 600:
        return "server", _HINTS["server"]
    if "timed out" in text or "timeout" in text:
        return "timeout", _HINTS["timeout"]
    if (
        "network error" in text
        or "connection" in text
        or "name or service" in text
        or "refused" in text
    ):
        return "network", _HINTS["network"]
    return "unknown", _HINTS["unknown"]


@router.get("/logs")
def setup_logs(request: Request) -> StreamingResponse:
    """ZIP с логами во время мастера: пароля веб-доступа ещё может не быть.

    Доступ — как у остальных setup-эндпоинтов: loopback или X-Setup-Token.
    """
    _require_access(request)
    from ..services import log_bundle

    data, filename = log_bundle.build()
    return StreamingResponse(
        io.BytesIO(data),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/connectivity")
def setup_connectivity(request: Request, force: bool = False) -> dict[str, Any]:
    """Внешние адреса на шаге TMDb: доступ по setup-ключу, не по паролю."""
    _require_access(request)
    from ..services import connectivity

    return connectivity.run(force=force)


@router.post("/check/{service_id}", response_model=CheckResult)
def setup_check(
    service_id: str, request: Request, db: Session = Depends(get_db)
) -> CheckResult:
    _require_access(request)
    _ensure_not_complete(db)
    service = service_by_id(service_id)
    if service is None:
        raise HTTPException(status_code=404, detail="unknown service")
    settings = get_settings()
    if settings.is_mock:
        return CheckResult(ok=True, message="mock-режим: проверка пропущена")
    if not getattr(settings, service["url"], ""):
        return CheckResult(
            ok=False,
            kind="config",
            message="Адрес не задан",
            hint=_HINTS["config"],
        )

    http = get_http()
    try:
        if service_id == "tmdb":
            from ..services.tmdb import TMDbClient

            TMDbClient()._get("/configuration")
        elif service_id == "jellyfin":
            from ..services.jellyfin import jellyfin

            client = jellyfin()
            http.get_json(
                "jellyfin",
                client._url("/System/Info"),
                headers=client._headers,
                timeout=4,
                max_retries=0,
            )
        else:
            url = str(getattr(settings, service["url"])).rstrip("/")
            key = str(getattr(settings, service["keys"][0]) or "")
            if not key:
                return CheckResult(
                    ok=False,
                    kind="config",
                    message="Ключ не задан",
                    hint=_HINTS["config"],
                )
            path = (
                "/api/v3/system/status"
                if service_id in ("radarr", "sonarr")
                else "/api/v1/status"
            )
            if service_id == "prowlarr":
                path = "/api/v1/system/status"
            http.get_json(
                service_id,
                f"{url}{path}",
                headers={"X-Api-Key": key},
                timeout=4,
                max_retries=0,
            )
    except UpstreamError as exc:
        kind, hint = _classify(exc)
        return CheckResult(
            ok=False, message=exc.message, kind=kind, status=exc.status, hint=hint
        )
    except Exception as exc:  # noqa: BLE001 — проверка не должна падать 500
        return CheckResult(
            ok=False, message=str(exc), kind="unknown", hint=_HINTS["unknown"]
        )
    return CheckResult(ok=True, message="Сервис ответил")


@router.post("/progress", response_model=SetupState)
def setup_progress(
    payload: ProgressIn, request: Request, db: Session = Depends(get_db)
) -> SetupState:
    _require_access(request)
    _ensure_not_complete(db)
    step = payload.step.strip()
    if step:
        _set_value(db, LAST_STEP_KEY, step)
    return _state(db)


def _public_base(request: Request, value: str | None = None) -> str:
    base = (value or "").strip().rstrip("/")
    if base:
        return base
    proto = request.headers.get("x-forwarded-proto") or request.url.scheme
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or ""
    return f"{proto}://{host}" if host else ""


@router.post("/arr-admin")
def setup_arr_admin(
    payload: ArrAdminIn,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Один логин/пароль для Radarr, Sonarr и Prowlarr.

    linuxserver-образы стартуют без авторизации. Мастер включает Forms-auth
    через API и сохраняет те же учётные данные в CinePick, чтобы их можно
    было показать в настройках сервиса.
    """
    _require_access(request)
    _ensure_not_complete(db)
    username = _validate_arr_admin(payload)
    items = arr_auth.apply_admin(username, payload.password)
    saved = False
    for service_id in ("prowlarr", "radarr", "sonarr"):
        if service_by_id(service_id) is None:
            continue
        service = next(
            (item for item in settings_snapshot() if item["id"] == service_id), None
        )
        if service is None or not service["configured"]:
            continue
        save_service(
            db,
            service_id,
            web_username=username,
            web_password=payload.password,
        )
        saved = True
    return {"state": _state(db).model_dump(), "items": items, "saved": saved}


@router.post("/wire")
def setup_wire(
    request: Request, db: Session = Depends(get_db)
) -> dict[str, Any]:
    """Идемпотентно связать *arr, qBittorrent, Prowlarr и Jellyfin.

    Мастер вызывает шаг сам после проверки сервисов: пользователю не нужно
    открывать четыре веб-интерфейса и настраивать папки, клиент загрузки,
    приложения Prowlarr и библиотеки Jellyfin вручную.
    """
    _require_access(request)
    _ensure_not_complete(db)
    report = local_wiring.run(db, _public_base(request))
    _set_flag(db, WIRED_KEY, bool(report.get("ok")))
    return report


@router.post("/complete", response_model=SetupState)
def complete_setup(request: Request, db: Session = Depends(get_db)) -> SetupState:
    _require_access(request)
    if _flag(db, COMPLETE_KEY):
        raise HTTPException(status_code=409, detail="Настройка уже завершена")
    if not _tmdb_configured() and not get_settings().is_mock:
        raise HTTPException(
            status_code=400,
            detail="Сначала укажите ключ TMDb — без него CinePick не работает",
        )
    # Обвязка идемпотентна. Если мастер не успел вызвать /wire (или вкладку
    # закрыли на последнем шаге), доделываем её здесь. Ошибки не должны
    # мешать завершению: их видно в разделе «Сервисы».
    wired = False
    if not _flag(db, WIRED_KEY):
        try:
            report = local_wiring.run(db, _public_base(request))
            _set_flag(db, WIRED_KEY, bool(report.get("ok")))
            wired = True
        except Exception:
            log.warning("local wiring after wizard failed", exc_info=True)
    _set_flag(db, COMPLETE_KEY, True)
    _set_flag(db, STARTED_KEY, False)
    _set_value(db, LAST_STEP_KEY, None)
    # Вебхуки необязательны, но с ними статусы приходят сразу. Ошибки
    # подключения не должны мешать завершению мастера.
    if not wired:
        try:
            from ..services import webhook_setup

            webhook_setup.ensure(_public_base(request))
        except Exception:
            log.warning("webhook setup after wizard failed", exc_info=True)
    return _state(db)


@router.post("/reset", response_model=SetupState)
def reset_setup(request: Request, db: Session = Depends(get_db)) -> SetupState:
    """Сбросить флаг завершения (сам по себе ключи не удаляет)."""
    client = request.client.host if request.client else ""
    if client not in ("127.0.0.1", "::1"):
        raise HTTPException(
            status_code=403, detail="Сброс setup доступен только с самого сервера"
        )
    _set_flag(db, COMPLETE_KEY, False)
    _set_flag(db, STARTED_KEY, True)
    _set_flag(db, WIRED_KEY, False)
    _set_value(db, LAST_STEP_KEY, None)
    return _state(db)
