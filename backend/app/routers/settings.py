from __future__ import annotations

import io
import logging
import math
import re
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..cache import cache, make_key
from ..config import get_settings
from ..db import get_db
from ..http import UpstreamError, get_http
from ..runtime_settings import (
    mask,
    save_release_check_time,
    save_service,
    save_setting,
    save_settings,
    service_by_id,
    settings_snapshot,
)
from ..schemas import (
    DownloadProfile,
    DownloadSettings,
    JellyfinUserIn,
    JellyfinUserOut,
    JellyfinUsersOut,
    IndexerScheduleIn,
    PreviewSettingsIn,
    PreviewSettingsOut,
    QualityProfiles,
    UiDesign,
    UiSettings,
    WebAuthIn,
    WebAuthOut,
)
from ..services import arr_auth, arr_profiles, diagnostics, indexer_admin, indexer_watch, notify, previews
from ..services.jellyfin import jellyfin

router = APIRouter(prefix="/api/settings", tags=["settings"])
log = logging.getLogger(__name__)


class ServicePatch(BaseModel):
    url: str | None = None
    api_key: str | None = None
    web_username: str | None = None
    web_password: str | None = None


class ArrAdminPatch(BaseModel):
    username: str
    password: str


def _jellyfin_libraries() -> list[dict[str, Any]]:
    client = jellyfin()
    if not client.enabled:
        return []
    try:
        data = get_http().get_json(
            "jellyfin",
            client._url("/Library/VirtualFolders"),
            headers=client._headers,
            timeout=MEDIA_TIMEOUT,
            max_retries=0,
        )
    except UpstreamError:
        return []
    libraries = []
    for item in data if isinstance(data, list) else []:
        for path in item.get("Locations") or []:
            libraries.append(
                {
                    "name": item.get("Name") or "",
                    "path": path,
                    "type": item.get("CollectionType"),
                }
            )
    return libraries


def _arr_roots(service: str) -> list[str]:
    settings = get_settings()
    url = getattr(settings, f"{service}_url", "")
    key = getattr(settings, f"{service}_api_key", "")
    if not url or not key:
        return []
    try:
        data = get_http().get_json(
            service,
            f"{url.rstrip('/')}/api/v3/rootfolder",
            headers={"X-Api-Key": key},
            timeout=MEDIA_TIMEOUT,
            max_retries=0,
        )
    except UpstreamError:
        return []
    return [str(item.get("path")) for item in data if isinstance(item, dict) and item.get("path")]


def _media() -> dict[str, Any]:
    settings = get_settings()
    return {
        "jellyfin": _jellyfin_libraries(),
        "radarr_roots": _arr_roots("radarr"),
        "sonarr_roots": _arr_roots("sonarr"),
        "downloads": settings.radarr_root_folder or None,
    }


MEDIA_TTL = 30
# пути медиатеки — вспомогательные данные: ждать их 10 секунд нельзя
MEDIA_TIMEOUT = 1.5


def _media_cached() -> dict[str, Any]:
    """Пути медиатеки: короткий кэш по адресам сервисов (D-087).

    Опрос Jellyfin и arr занимает секунды, если сервис недоступен,
    поэтому открытие настроек и обновление после сохранения идут через кэш.
    Ключ включает адреса: смена URL сразу даёт новый запрос.
    """
    settings = get_settings()
    key = make_key(
        "settings",
        "media",
        settings.jellyfin_url,
        settings.radarr_url,
        settings.sonarr_url,
        settings.radarr_root_folder or "",
    )
    cached = cache.get(key)
    if isinstance(cached, dict):
        return cached
    value = _media()
    cache.set("settings", key, value, MEDIA_TTL)
    return value


@router.get("")
def get_settings_view() -> dict[str, Any]:
    return {"services": settings_snapshot(), "media": _media_cached()}


@router.get("/media")
def get_media_settings() -> dict[str, Any]:
    """Пути медиатеки отдельным запросом: PATCH больше их не ждёт."""
    return _media_cached()


@router.patch("/services/{service_id}")
def patch_service(
    service_id: str, payload: ServicePatch, db: Session = Depends(get_db)
) -> dict[str, Any]:
    if service_by_id(service_id) is None:
        raise HTTPException(status_code=404, detail="unknown service")
    try:
        service = save_service(
            db,
            service_id,
            url=payload.url,
            api_key=payload.api_key,
            web_username=payload.web_username,
            web_password=payload.web_password,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    # media не отдаём: опрос Jellyfin/arr при недоступном адресе занимал
    # до 10 секунд, а сохранение должно отвечать сразу
    return {"service": service, "services": settings_snapshot()}


@router.post("/arr-auth")
def apply_arr_auth(
    payload: ArrAdminPatch, db: Session = Depends(get_db)
) -> dict[str, Any]:
    """Явно включить общий Forms-вход во все подключённые *arr (D-109).

    Обычное сохранение пароля в карточке сервиса вход не меняет — только
    эта кнопка. Пароль сохраняется у сервисов, где вход применился.
    """
    try:
        username = arr_auth.validate_admin(payload.username, payload.password)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    items = arr_auth.apply_admin(username, payload.password)
    by_service = {
        str(item.get("service") or ""): item for item in items if item.get("service")
    }
    saved = False
    for service_id in arr_auth.ARR_SERVICES:
        view = next(
            (item for item in settings_snapshot() if item["id"] == service_id), None
        )
        if view is None or not view["configured"]:
            continue
        result = by_service.get(service_id)
        if result is None or result.get("status") == "error":
            continue
        save_service(
            db,
            service_id,
            web_username=username,
            web_password=payload.password,
        )
        if result.get("status") == "ok":
            save_setting(db, f"{service_id}_web_auth_enabled", True)
        saved = True
    return {"items": items, "saved": saved, "services": settings_snapshot()}


@router.get("/services")
def list_services() -> list[dict[str, Any]]:
    return settings_snapshot()


@router.get("/services/{service_id}")
def get_service(service_id: str) -> dict[str, Any]:
    service = service_by_id(service_id)
    if service is None:
        raise HTTPException(status_code=404, detail="unknown service")
    return next(item for item in settings_snapshot() if item["id"] == service_id)


@router.get("/services/{service_id}/web-password")
def get_service_web_password(service_id: str) -> dict[str, str]:
    """Показать пароль веб-интерфейса по явному запросу пользователя.

    Пароль хранится зашифрованным и нужен только для входа в сам сервис:
    CinePick не использует его для API-запросов.
    """
    service = service_by_id(service_id)
    web = service.get("web") if service else None
    if service is None or web is None:
        raise HTTPException(status_code=404, detail="web credentials not supported")
    password = str(getattr(get_settings(), web[1], "") or "")
    if not password:
        raise HTTPException(status_code=404, detail="password not set")
    return {"password": password}


def _prowlarr() -> tuple[str, str]:
    settings = get_settings()
    url = (settings.prowlarr_url or "").rstrip("/")
    key = settings.prowlarr_api_key or ""
    if not url or not key:
        raise HTTPException(status_code=503, detail="Prowlarr не настроен")
    return url, key


def _indexer_fields(item: dict[str, Any]) -> dict[str, Any]:
    return {field["name"]: field.get("value") for field in item.get("fields") or []}


def _indexer_view(item: dict[str, Any]) -> dict[str, Any]:
    values = _indexer_fields(item)
    auth_fields = [name for name in ("username", "password", "cookie") if name in values]
    return {
        "id": item.get("id"),
        "name": item.get("name"),
        "enable": bool(item.get("enable")),
        "privacy": item.get("privacy"),
        "needs_auth": bool(auth_fields),
        "username": values.get("username") or "",
        "password_set": bool(values.get("password")),
    }


class IndexerPatch(BaseModel):
    username: str | None = None
    password: str | None = None
    enable: bool | None = None


@router.get("/indexers")
def list_indexers() -> list[dict[str, Any]]:
    """Prowlarr indexers that require credentials."""
    url, key = _prowlarr()
    try:
        data = get_http().get_json(
            "prowlarr", f"{url}/api/v1/indexer", headers={"X-Api-Key": key}
        )
    except UpstreamError as exc:
        raise HTTPException(status_code=502, detail=f"Prowlarr: {exc.message}") from exc
    items = data if isinstance(data, list) else []
    return [
        view
        for view in (_indexer_view(item) for item in items)
        if view["needs_auth"]
    ]


_TIMESTAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T[\d:.+Z-]+$")


def _is_timestamp(value: str) -> bool:
    return bool(_TIMESTAMP.match((value or "").strip()))


def _human_indexer_reason(message: str | None) -> str:
    """Переводит типовые ошибки Prowlarr в понятную причину."""
    text = (message or "").strip()
    low = text.lower()
    if not text:
        return "Prowlarr отключил индексатор, но не сохранил текст ошибки"
    rules = (
        (
            ("cloudflare", "captcha", "challenge", "ddos"),
            "Трекер требует капчу или Cloudflare — обновите cookie в Prowlarr",
        ),
        (
            ("429", "too many requests", "rate limit", "rate-limit"),
            "Слишком много запросов — Prowlarr временно ограничил трекер",
        ),
        (
            ("401", "403", "unauthorized", "forbidden", "login", "auth", "credential"),
            "Не удалось авторизоваться — проверьте логин, пароль или cookie в Prowlarr",
        ),
        (
            ("timeout", "timed out", "deadline"),
            "Трекер не ответил вовремя — проверьте доступность сайта",
        ),
        (
            ("dns", "name or service not known", "connection", "connect", "unreachable", "refused"),
            "Нет соединения с трекером — проверьте DNS, сеть или зеркало",
        ),
        (
            ("404", "not found"),
            "Трекер вернул 404 — возможно, изменился адрес",
        ),
        (
            ("500", "502", "503", "504", "server error"),
            "Трекер временно недоступен — ошибка на стороне сервера",
        ),
    )
    for needles, reason in rules:
        if any(needle in low for needle in needles):
            return reason
    if _is_timestamp(text):
        # Prowlarr иногда кладёт в mostRecentFailure только ISO-время сбоя.
        return "Prowlarr отключил индексатор после повторных сбоев"
    return text[:240]


@router.get("/indexers/status")
def indexers_status() -> dict[str, Any]:
    """Автоматически отключённые Prowlarr индексаторы и причины."""
    url, key = _prowlarr()
    headers = {"X-Api-Key": key}
    try:
        items = get_http().get_json(
            "prowlarr", f"{url}/api/v1/indexer", headers=headers
        )
        statuses = get_http().get_json(
            "prowlarr", f"{url}/api/v1/indexerstatus", headers=headers
        )
        health = get_http().get_json(
            "prowlarr", f"{url}/api/v1/health", headers=headers
        )
    except UpstreamError as exc:
        raise HTTPException(status_code=502, detail=f"Prowlarr: {exc.message}") from exc

    by_id = {
        int(item["id"]): item
        for item in (items if isinstance(items, list) else [])
        if isinstance(item, dict) and item.get("id") is not None
    }
    now = datetime.now(timezone.utc)
    disabled: list[dict[str, Any]] = []
    for status in statuses if isinstance(statuses, list) else []:
        if not isinstance(status, dict):
            continue
        indexer = by_id.get(int(status.get("indexerId") or 0))
        if indexer is None or not status.get("disabledTill"):
            continue
        try:
            till = datetime.fromisoformat(
                str(status["disabledTill"]).replace("Z", "+00:00")
            )
        except ValueError:
            continue
        if till.tzinfo is None:
            till = till.replace(tzinfo=timezone.utc)
        if till <= now:
            continue
        detail = str(
            status.get("mostRecentFailure")
            or status.get("initialFailure")
            or ""
        ).strip()
        disabled.append(
            {
                "id": indexer["id"],
                "name": str(indexer.get("name") or f"#{indexer['id']}"),
                "reason": _human_indexer_reason(detail),
                # ISO-время сбоя пользователю ничего не даёт: ниже уже есть
                # понятное «включит снова автоматически».
                "detail": detail[:400] if detail and not _is_timestamp(detail) else "",
                "disabled_till": till.isoformat(),
                "escalation_level": int(status.get("escalationLevel") or 0),
            }
        )

    messages = [
        {
            "source": item.get("source"),
            "type": item.get("type"),
            "message": item.get("message"),
        }
        for item in (health if isinstance(health, list) else [])
        if isinstance(item, dict)
        and "indexer" in str(item.get("source") or "").lower()
    ]
    return {"disabled": disabled, "health": messages}


class IndexerProxyIn(BaseModel):
    enabled: bool = True
    media: str = "movie"
    profile: str = "movie_title"
    slug: str = ""
    channel_title: str = "CinePick"
    priority: int = 100
    watch: bool = False


class IndexerCreateIn(BaseModel):
    schema_id: int
    name: str | None = None
    fields: dict[str, Any] = {}
    proxy: IndexerProxyIn | None = None


class IndexerUpdateIn(BaseModel):
    name: str | None = None
    fields: dict[str, Any] = {}
    enable: bool | None = None
    proxy: IndexerProxyIn | None = None


class IndexerTestIn(BaseModel):
    name: str | None = None
    fields: dict[str, Any] = {}


def _proxy_slug(proxy: IndexerProxyIn, definition_name: str) -> str:
    slug = proxy.slug.strip().lower()
    if slug:
        return slug
    import re

    base = re.sub(r"[^a-z0-9-]+", "-", definition_name.strip().lower()).strip("-")
    return base[:32] or "indexer"


def _apply_proxy(
    db: Session,
    *,
    indexer_id: int,
    name: str,
    definition_name: str,
    proxy: IndexerProxyIn | None,
) -> None:
    if proxy is None:
        return
    if not proxy.enabled:
        indexer_admin.remove_proxy(db, indexer_id, proxy.media)
        return
    allowed = indexer_admin.profiles().get(proxy.media)
    if not allowed:
        raise HTTPException(status_code=400, detail="media должен быть movie или tv")
    if proxy.profile not in allowed:
        raise HTTPException(
            status_code=400,
            detail=f"profile для {proxy.media}: {', '.join(allowed)}",
        )
    try:
        indexer_admin.upsert_proxy(
            db,
            indexer_id=indexer_id,
            name=name,
            media=proxy.media,
            profile=proxy.profile,
            slug=_proxy_slug(proxy, definition_name),
            channel_title=proxy.channel_title,
            priority=proxy.priority,
            watch=proxy.watch,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _admin_error(exc: Exception) -> HTTPException:
    if isinstance(exc, UpstreamError):
        return HTTPException(status_code=502, detail=f"Prowlarr: {exc.message}")
    return HTTPException(status_code=400, detail=str(exc))


@router.get("/indexers/schema")
def indexer_schema() -> list[dict[str, Any]]:
    try:
        return indexer_admin.schema_summaries()
    except Exception as exc:  # noqa: BLE001
        raise _admin_error(exc) from exc


@router.get("/indexers/schema/{schema_id}")
def indexer_schema_detail(schema_id: int) -> dict[str, Any]:
    try:
        return indexer_admin.schema_detail(schema_id)
    except Exception as exc:  # noqa: BLE001
        raise _admin_error(exc) from exc


@router.post("/indexers/schema/{schema_id}/test")
def indexer_schema_test(schema_id: int, payload: IndexerTestIn) -> dict[str, Any]:
    try:
        built = indexer_admin.build_payload(schema_id, payload.name, payload.fields)
        return indexer_admin.test_payload(built)
    except Exception as exc:  # noqa: BLE001
        if isinstance(exc, UpstreamError):
            return {"ok": False, "message": exc.message}
        raise _admin_error(exc) from exc


class WebhookAutoIn(BaseModel):
    base_url: str | None = None


@router.get("/diagnostics/logs")
def diagnostics_logs() -> StreamingResponse:
    """ZIP с логами всех сервисов; секреты вырезаются."""
    from ..services import log_bundle

    data, filename = log_bundle.build()
    return StreamingResponse(
        io.BytesIO(data),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/webhooks/auto")
def webhooks_auto(payload: WebhookAutoIn, request: Request) -> dict[str, Any]:
    """Создать или обновить подключения Radarr/Sonarr к CinePick."""
    from ..services import webhook_setup

    base = (payload.base_url or "").strip().rstrip("/")
    if not base:
        proto = request.headers.get("x-forwarded-proto") or request.url.scheme
        host = request.headers.get("x-forwarded-host") or request.headers.get("host") or ""
        base = f"{proto}://{host}" if host else ""
    return {"results": webhook_setup.ensure(base)}


@router.get("/indexers/diagnostics")
def indexer_diagnostics(days: int = 14) -> dict[str, Any]:
    from ..db import SessionLocal

    with SessionLocal() as db:
        return {"events": diagnostics.list_events(db, days)}


@router.patch("/indexers/diagnostics/{event_id}/resolve")
def indexer_diagnostic_resolve(
    event_id: str, db: Session = Depends(get_db)
) -> dict[str, Any]:
    from ..models import IndexerEvent

    row = db.get(IndexerEvent, event_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Событие не найдено")
    from ..utils import utcnow

    row.resolved_at = utcnow()
    db.commit()
    return {"ok": True}


@router.get("/indexers/all")
def indexers_all() -> list[dict[str, Any]]:
    try:
        return indexer_admin.all_indexers()
    except Exception as exc:  # noqa: BLE001
        raise _admin_error(exc) from exc


class IndexerEditTestIn(BaseModel):
    name: str | None = None
    fields: dict[str, Any] = {}


@router.post("/indexers/{indexer_id}/test")
def indexer_test_existing(indexer_id: int, payload: IndexerEditTestIn) -> dict[str, Any]:
    try:
        current = indexer_admin.existing_payload(indexer_id)
        merged = indexer_admin._merge_edit_payload(current, payload.fields)
        if payload.name is not None:
            merged["name"] = payload.name.strip() or merged.get("name")
        return indexer_admin.test_payload(merged)
    except Exception as exc:  # noqa: BLE001
        if isinstance(exc, UpstreamError):
            return {"ok": False, "message": exc.message}
        raise _admin_error(exc) from exc


@router.get("/indexers/{indexer_id}/edit")
def indexer_edit(indexer_id: int) -> dict[str, Any]:
    try:
        return indexer_admin.edit_view(indexer_id)
    except Exception as exc:  # noqa: BLE001
        raise _admin_error(exc) from exc


@router.post("/indexers")
def indexer_create(
    payload: IndexerCreateIn, db: Session = Depends(get_db)
) -> dict[str, Any]:
    try:
        built = indexer_admin.build_payload(payload.schema_id, payload.name, payload.fields)
        if payload.proxy and payload.proxy.enabled:
            indexer_admin.validate_proxy(
                indexer_id=1,
                name=str(built.get("name") or ""),
                media=payload.proxy.media,
                profile=payload.proxy.profile,
                slug=_proxy_slug(payload.proxy, str(built.get("definitionName") or "")),
            )
        created = indexer_admin.create_indexer(built)
    except Exception as exc:  # noqa: BLE001
        raise _admin_error(exc) from exc
    indexer_id = int(created.get("id") or 0)
    if indexer_id:
        _apply_proxy(
            db,
            indexer_id=indexer_id,
            name=str(created.get("name") or built.get("name") or ""),
            definition_name=str(built.get("definitionName") or ""),
            proxy=payload.proxy,
        )
    return {"indexer": created, "items": indexer_admin.all_indexers()}


@router.put("/indexers/{indexer_id}")
def indexer_update(
    indexer_id: int, payload: IndexerUpdateIn, db: Session = Depends(get_db)
) -> dict[str, Any]:
    try:
        current = indexer_admin.existing_payload(indexer_id)
        merged = indexer_admin._merge_edit_payload(current, payload.fields)
        if payload.name is not None:
            merged["name"] = payload.name.strip() or merged.get("name")
        if payload.enable is not None:
            merged["enable"] = payload.enable
        if payload.proxy and payload.proxy.enabled:
            indexer_admin.validate_proxy(
                indexer_id=indexer_id,
                name=str(merged.get("name") or ""),
                media=payload.proxy.media,
                profile=payload.proxy.profile,
                slug=_proxy_slug(payload.proxy, str(merged.get("definitionName") or "")),
            )
        updated = indexer_admin.update_indexer(indexer_id, merged)
    except Exception as exc:  # noqa: BLE001
        raise _admin_error(exc) from exc
    _apply_proxy(
        db,
        indexer_id=indexer_id,
        name=str(updated.get("name") or merged.get("name") or ""),
        definition_name=str(merged.get("definitionName") or ""),
        proxy=payload.proxy,
    )
    return {"indexer": updated, "items": indexer_admin.all_indexers()}


@router.delete("/indexers/{indexer_id}")
def indexer_delete(indexer_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    try:
        indexer_admin.delete_indexer(indexer_id)
    except Exception as exc:  # noqa: BLE001
        raise _admin_error(exc) from exc
    indexer_admin.remove_proxy(db, indexer_id)
    return {"items": indexer_admin.all_indexers()}


@router.patch("/indexers/{indexer_id}")
def patch_indexer(indexer_id: int, payload: IndexerPatch) -> dict[str, Any]:
    url, key = _prowlarr()
    headers = {"X-Api-Key": key, "Content-Type": "application/json"}
    try:
        item = get_http().get_json(
            "prowlarr", f"{url}/api/v1/indexer/{indexer_id}", headers=headers
        )
    except UpstreamError as exc:
        raise HTTPException(status_code=502, detail=f"Prowlarr: {exc.message}") from exc

    if not isinstance(item, dict):
        raise HTTPException(status_code=404, detail="indexer not found")

    for field in item.get("fields") or []:
        if field.get("name") == "username" and payload.username is not None:
            field["value"] = payload.username.strip()
        elif field.get("name") == "password" and payload.password:
            field["value"] = payload.password
    if payload.enable is not None:
        item["enable"] = payload.enable

    try:
        response = get_http().request(
            "prowlarr",
            "PUT",
            f"{url}/api/v1/indexer/{indexer_id}?forceSave=true",
            json=item,
            headers=headers,
        )
        updated = response.json() if response.content else item
    except UpstreamError as exc:
        raise HTTPException(status_code=502, detail=f"Prowlarr: {exc.message}") from exc
    return _indexer_view(updated if isinstance(updated, dict) else item)


MOVIE_QUALITIES = ("1080p", "4k")
SERIES_QUALITIES = ("720p", "1080p", "4k")
SOURCES = ("web-dl", "webrip", "hdtv", "bdrip", "bluray", "remux")
CODECS = ("h264", "h265", "av1")
CHANNELS = ("2.0", "5.1", "7.1")


def _download_profile(prefix: str, settings: Any) -> DownloadProfile:
    return DownloadProfile(
        quality=str(getattr(settings, f"download_{prefix}_quality")),
        sources=[
            item
            for item in str(getattr(settings, f"download_{prefix}_sources")).split(",")
            if item
        ],
        codecs=[
            item
            for item in str(getattr(settings, f"download_{prefix}_codecs")).split(",")
            if item
        ],
        channels=str(getattr(settings, f"download_{prefix}_channels")),
        channels_only=bool(
            getattr(settings, f"download_{prefix}_channels_only", False)
        ),
        lossless=bool(getattr(settings, f"download_{prefix}_lossless")),
        lossless_only=bool(getattr(settings, f"download_{prefix}_lossless_only")),
    )


def _download_settings() -> DownloadSettings:
    settings = get_settings()
    return DownloadSettings(
        movie=_download_profile("movie", settings),
        series=_download_profile("series", settings),
        ru_studios=[
            item.strip()
            for item in (settings.download_ru_studios or "").split(",")
            if item.strip()
        ],
        ru_studio_options=[
            {"id": studio, "label": label}
            for studio, label in arr_profiles.RU_STUDIOS
        ],
        ru_types=[
            item.strip()
            for item in (settings.download_ru_types or "").split(",")
            if item.strip()
        ],
        ru_type_options=[
            {"id": type_id, "label": label}
            for type_id, label, _pattern in arr_profiles.RU_AUDIO_TYPES
        ],
        ru_priority_studios=[
            item.strip()
            for item in (getattr(settings, "download_ru_priority_studios", "") or "").split(",")
            if item.strip()
        ],
        ru_priority_score=int(getattr(settings, "download_ru_priority_score", 20) or 0),
        ru_dub_score=int(getattr(settings, "download_ru_dub_score", 20) or 0),
        ru_mvo_score=int(getattr(settings, "download_ru_mvo_score", 10) or 0),
        ru_dvo_score=int(getattr(settings, "download_ru_dvo_score", 5) or 0),
        ru_avo_score=int(getattr(settings, "download_ru_avo_score", -20) or 0),
        profiles={
            "radarr": int(settings.radarr_quality_profile_id),
            "radarr_4k": int(settings.radarr_quality_profile_4k_id),
            "radarr_animation": int(settings.radarr_quality_profile_animation_id),
            "radarr_animation_4k": int(
                settings.radarr_quality_profile_animation_4k_id
            ),
            "radarr_anime": int(settings.radarr_quality_profile_anime_id),
            "radarr_anime_4k": int(settings.radarr_quality_profile_anime_4k_id),
            "sonarr": int(settings.sonarr_quality_profile_id),
            "sonarr_720p": int(getattr(settings, "sonarr_quality_profile_720p_id", 0) or 0),
            "sonarr_4k": int(settings.sonarr_quality_profile_4k_id),
            "sonarr_anime": int(settings.sonarr_quality_profile_anime_id),
            "sonarr_anime_4k": int(settings.sonarr_quality_profile_anime_4k_id),
        },
        exclude_3d=bool(settings.download_exclude_3d),
    )


@router.get("/ui", response_model=UiSettings)
def get_ui_settings() -> UiSettings:
    settings = get_settings()
    return UiSettings(
        scale=settings.ui_scale,
        text_size=settings.text_size,
        design=settings.design,
    )


@router.patch("/ui", response_model=UiSettings)
def update_ui_settings(
    payload: UiSettings, db: Session = Depends(get_db)
) -> UiSettings:
    save_settings(
        db,
        {
            "ui_scale": payload.scale,
            "text_size": payload.text_size,
            "design": payload.design,
        },
    )
    return get_ui_settings()


@router.patch("/ui/design", response_model=UiSettings)
def update_ui_design(payload: UiDesign, db: Session = Depends(get_db)) -> UiSettings:
    """Оформление по умолчанию: локальный выбор на устройстве важнее."""
    save_settings(db, {"design": payload.design})
    return get_ui_settings()


def _preview_settings_state() -> dict[str, Any]:
    settings = get_settings()
    directory = previews.previews_dir()
    used_bytes = 0
    clips = 0
    if directory.is_dir():
        for path in directory.iterdir():
            try:
                if not path.is_file():
                    continue
                used_bytes += path.stat().st_size
                clips += 1
            except OSError:
                continue
    max_mb = max(0, int(getattr(settings, "preview_max_total_mb", 0) or 0))
    return {
        "enabled": bool(getattr(settings, "preview_enabled", True)),
        "max_total_gb": round(max_mb / 1024, 3) if max_mb else 0.0,
        "build_time": str(
            getattr(settings, "preview_build_time", "02:30") or "02:30"
        ),
        "used_bytes": used_bytes,
        "clips": clips,
    }


@router.get("/previews", response_model=PreviewSettingsOut)
def get_preview_settings() -> PreviewSettingsOut:
    """Настройки превью-клипов (D-108) и фактический размер папки превью."""
    return PreviewSettingsOut(**_preview_settings_state())


@router.patch("/previews", response_model=PreviewSettingsOut)
def update_preview_settings(
    payload: PreviewSettingsIn, db: Session = Depends(get_db)
) -> PreviewSettingsOut:
    fields = payload.model_fields_set
    changes: dict[str, Any] = {}
    if "enabled" in fields:
        if payload.enabled is None:
            raise HTTPException(status_code=400, detail="enabled must be a boolean")
        changes["preview_enabled"] = bool(payload.enabled)
    if "max_total_gb" in fields:
        if payload.max_total_gb is None:
            raise HTTPException(status_code=400, detail="max_total_gb is required")
        gb = float(payload.max_total_gb)
        if not math.isfinite(gb) or gb < 0 or gb > 100000:
            raise HTTPException(
                status_code=400, detail="max_total_gb must be between 0 and 100000"
            )
        changes["preview_max_total_mb"] = int(round(gb * 1024))
    build_hour = build_minute = None
    if "build_time" in fields:
        value = (payload.build_time or "").strip()
        try:
            hour_text, minute_text = value.split(":")
            build_hour, build_minute = int(hour_text), int(minute_text)
        except (ValueError, AttributeError):
            raise HTTPException(
                status_code=400, detail="Время должно быть в формате HH:MM"
            )
        if not (0 <= build_hour <= 23 and 0 <= build_minute <= 59):
            raise HTTPException(status_code=400, detail="Некорректное время")
        changes["preview_build_time"] = f"{build_hour:02d}:{build_minute:02d}"
    if changes:
        save_settings(db, changes)
    if build_hour is not None and build_minute is not None:
        from ..worker import reschedule_previews

        reschedule_previews(build_hour, build_minute)
    if "preview_max_total_mb" in changes:
        try:
            from ..preview_worker import enforce_storage_limit

            enforce_storage_limit(db)
        except Exception:
            log.warning("preview limit enforcement failed", exc_info=True)
    return get_preview_settings()


@router.post("/previews/clear", response_model=PreviewSettingsOut)
def clear_previews(db: Session = Depends(get_db)) -> PreviewSettingsOut:
    """Удалить все готовые клипы и очередь превью, освободить место."""
    previews.clear_all(db)
    return get_preview_settings()


@router.get("/downloads", response_model=DownloadSettings)
def get_download_settings() -> DownloadSettings:
    return _download_settings()


def _validate_profile(profile: DownloadProfile, prefix: str) -> None:
    allowed_quality = MOVIE_QUALITIES if prefix == "movie" else SERIES_QUALITIES
    if profile.quality not in allowed_quality:
        raise HTTPException(
            status_code=400, detail=f"quality must be one of {allowed_quality}"
        )
    if not profile.sources or any(item not in SOURCES for item in profile.sources):
        raise HTTPException(status_code=400, detail="unknown source")
    if not profile.codecs or any(item not in CODECS for item in profile.codecs):
        raise HTTPException(status_code=400, detail="unknown codec")
    if profile.channels not in CHANNELS:
        raise HTTPException(status_code=400, detail="unknown channel layout")
    if profile.lossless_only and not profile.lossless:
        raise HTTPException(
            status_code=400, detail="lossless_only requires lossless"
        )


@router.patch("/downloads", response_model=DownloadSettings)
def update_download_settings(
    payload: DownloadSettings, db: Session = Depends(get_db)
) -> DownloadSettings:
    # Сначала валидируем всё, потом пишем одной записью: при ошибке
    # в любом поле не применяется ничего.
    changes: dict[str, Any] = {}
    for prefix, profile in (("movie", payload.movie), ("series", payload.series)):
        _validate_profile(profile, prefix)
        changes[f"download_{prefix}_quality"] = profile.quality
        changes[f"download_{prefix}_sources"] = ",".join(profile.sources)
        changes[f"download_{prefix}_codecs"] = ",".join(profile.codecs)
        changes[f"download_{prefix}_channels"] = profile.channels
        changes[f"download_{prefix}_channels_only"] = bool(profile.channels_only)
        changes[f"download_{prefix}_lossless"] = bool(profile.lossless)
        changes[f"download_{prefix}_lossless_only"] = bool(profile.lossless_only)
    if "exclude_3d" in payload.model_fields_set:
        changes["download_exclude_3d"] = bool(payload.exclude_3d)
    if "ru_types" in payload.model_fields_set:
        known_types = {type_id for type_id, _label, _p in arr_profiles.RU_AUDIO_TYPES}
        unknown = [item for item in payload.ru_types if item not in known_types]
        if unknown:
            raise HTTPException(status_code=400, detail=f"unknown audio type: {unknown[0]}")
        changes["download_ru_types"] = ",".join(payload.ru_types)
    if "ru_studios" in payload.model_fields_set:
        known = {studio for studio, _label in arr_profiles.RU_STUDIOS}
        unknown = [item for item in payload.ru_studios if item not in known]
        if unknown:
            raise HTTPException(status_code=400, detail=f"unknown studio: {unknown[0]}")
        changes["download_ru_studios"] = ",".join(payload.ru_studios)
    if "ru_priority_studios" in payload.model_fields_set:
        known = {studio for studio, _label in arr_profiles.RU_STUDIOS}
        unknown = [item for item in payload.ru_priority_studios if item not in known]
        if unknown:
            raise HTTPException(
                status_code=400, detail=f"unknown priority studio: {unknown[0]}"
            )
        changes["download_ru_priority_studios"] = ",".join(payload.ru_priority_studios)
    for field in (
        "ru_priority_score",
        "ru_dub_score",
        "ru_mvo_score",
        "ru_dvo_score",
        "ru_avo_score",
    ):
        if field not in payload.model_fields_set:
            continue
        value = int(getattr(payload, field))
        if value < -50 or value > 100:
            raise HTTPException(
                status_code=400, detail=f"{field} must be between -50 and 100"
            )
        changes[f"download_{field}"] = value
    if payload.profiles:
        mapping = {
            "radarr": "radarr_quality_profile_id",
            "radarr_4k": "radarr_quality_profile_4k_id",
            "radarr_animation": "radarr_quality_profile_animation_id",
            "radarr_animation_4k": "radarr_quality_profile_animation_4k_id",
            "radarr_anime": "radarr_quality_profile_anime_id",
            "radarr_anime_4k": "radarr_quality_profile_anime_4k_id",
            "sonarr": "sonarr_quality_profile_id",
            "sonarr_720p": "sonarr_quality_profile_720p_id",
            "sonarr_4k": "sonarr_quality_profile_4k_id",
            "sonarr_anime": "sonarr_quality_profile_anime_id",
            "sonarr_anime_4k": "sonarr_quality_profile_anime_4k_id",
        }
        for key, field in mapping.items():
            if key in payload.profiles:
                changes[field] = int(payload.profiles[key])
    save_settings(db, changes)
    return _download_settings()


@router.get("/downloads/plan")
def download_plan() -> dict[str, Any]:
    """Что изменится в Radarr/Sonarr — без записи."""
    plans = arr_profiles.plan_all()
    return {
        key: {field: value for field, value in plan.items() if field != "items"}
        for key, plan in plans.items()
    }


@router.post("/downloads/apply")
def download_apply(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Создаёт/обновляет управляемые профили и запоминает их id."""
    result = arr_profiles.apply_all(db)
    return {
        "applied": result["applied"],
        "failed": result["failed"],
        "profiles": _download_settings().profiles,
    }


class QbittorrentPatch(BaseModel):
    url: str | None = None
    username: str | None = None
    password: str | None = None
    download_limit: int | None = None
    upload_limit: int | None = None


def _qbittorrent_view(message: str | None = None) -> dict[str, Any]:
    from ..services.qbittorrent import qbittorrent

    settings = get_settings()
    if settings.is_mock:
        return {
            "url": settings.qbittorrent_url or "",
            "username": settings.qbittorrent_username or "",
            "password_set": bool(settings.qbittorrent_password),
            "download": 0,
            "upload": 0,
            "reachable": True,
            "message": "mock-режим: проверка пропущена",
        }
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
        except Exception as exc:  # noqa: BLE001 — настройки не должны падать
            error = str(exc)
    return {
        "url": settings.qbittorrent_url or "",
        "username": settings.qbittorrent_username or "",
        "password_set": bool(settings.qbittorrent_password),
        "download": int(limits.get("download") or 0),
        "upload": int(limits.get("upload") or 0),
        "reachable": reachable,
        "message": error,
    }


@router.get("/qbittorrent")
def get_qbittorrent() -> dict[str, Any]:
    return _qbittorrent_view()


@router.patch("/qbittorrent")
def update_qbittorrent(
    payload: QbittorrentPatch, db: Session = Depends(get_db)
) -> dict[str, Any]:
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
        except Exception as exc:  # noqa: BLE001 — лимиты не блокируют настройки
            message = f"Лимиты не применены: {exc}"
    return _qbittorrent_view(message)


@router.get("/quality-profiles", response_model=QualityProfiles)
def quality_profiles() -> QualityProfiles:
    """Профили качества из Radarr и Sonarr для выпадающих списков."""
    settings = get_settings()
    result = QualityProfiles()
    for service in ("radarr", "sonarr"):
        url = str(getattr(settings, f"{service}_url") or "").rstrip("/")
        key = str(getattr(settings, f"{service}_api_key") or "")
        if not url or not key:
            continue
        try:
            data = get_http().get_json(
                service,
                f"{url}/api/v3/qualityprofile",
                headers={"X-Api-Key": key},
            )
        except UpstreamError:
            continue
        setattr(
            result,
            service,
            [
                {"id": int(item["id"]), "name": str(item.get("name") or item["id"])}
                for item in data
                if isinstance(item, dict) and item.get("id") is not None
            ],
        )
    return result


class NotificationSettingsIn(BaseModel):
    token: str | None = None
    chat_ids: str | None = None
    my_chat_id: str | None = None
    enabled: bool | None = None


def _notifications_view() -> dict[str, Any]:
    settings = get_settings()
    mapping = settings.telegram_user_chats or {}
    return {
        "enabled": bool(settings.telegram_notifications),
        "admin_chat_ids": settings.telegram_chat_ids or settings.telegram_chat_id or "",
        "my_chat_id": str(mapping.get(get_settings().default_user_id) or ""),
        "token_set": bool(settings.telegram_bot_token),
        "token_masked": mask(settings.telegram_bot_token),
    }


@router.get("/indexer-watch")
def indexer_watch_state(days: int = 7) -> dict[str, Any]:
    return indexer_watch.summary(max(1, min(days, 30)))


@router.post("/indexer-watch/check")
def indexer_watch_check(slug: str | None = None) -> dict[str, Any]:
    return indexer_watch.check_now(slug)


@router.post("/indexer-watch/schedule")
def indexer_watch_schedule(
    payload: IndexerScheduleIn, db: Session = Depends(get_db)
) -> dict[str, Any]:
    if not 0 <= payload.start <= 23 or not 0 <= payload.end <= 24:
        raise HTTPException(status_code=400, detail="часы должны быть 0–24")
    save_setting(db, "indexer_schedule_enabled", bool(payload.enabled))
    save_setting(db, "indexer_hours_start", int(payload.start))
    save_setting(db, "indexer_hours_end", int(payload.end))
    indexer_watch.apply_schedule()
    return indexer_watch.summary(7)


@router.get("/web-auth", response_model=WebAuthOut)
def web_auth() -> WebAuthOut:
    settings = get_settings()
    password = settings.web_auth_password or ""
    return WebAuthOut(
        enabled=bool(password),
        username=settings.web_auth_user or "",
        password_set=bool(password),
        password_masked=mask(password),
    )


@router.post("/web-auth", response_model=WebAuthOut)
def set_web_auth(payload: WebAuthIn, db: Session = Depends(get_db)) -> WebAuthOut:
    if payload.username is not None:
        save_setting(db, "web_auth_user", payload.username.strip() or "cinepick")
    if payload.password is not None:
        save_setting(db, "web_auth_password", payload.password)
    return web_auth()


@router.get("/jellyfin/users", response_model=JellyfinUsersOut)
def jellyfin_users() -> JellyfinUsersOut:
    settings = get_settings()
    return JellyfinUsersOut(
        users=[JellyfinUserOut(**item) for item in jellyfin().users()],
        selected=settings.jellyfin_user_id or "",
    )


@router.post("/jellyfin/user", response_model=JellyfinUsersOut)
def set_jellyfin_user(
    payload: JellyfinUserIn, db: Session = Depends(get_db)
) -> JellyfinUsersOut:
    save_setting(db, "jellyfin_user_id", payload.user_id.strip())
    cache.invalidate_service("jellyfin")
    settings = get_settings()
    return JellyfinUsersOut(
        users=[JellyfinUserOut(**item) for item in jellyfin().users()],
        selected=settings.jellyfin_user_id or "",
    )


@router.get("/notifications")
def get_notifications() -> dict[str, Any]:
    return _notifications_view()


@router.patch("/notifications")
def update_notifications(
    payload: NotificationSettingsIn, db: Session = Depends(get_db)
) -> dict[str, Any]:
    if payload.token is not None:
        save_setting(db, "telegram_bot_token", payload.token.strip())
    if payload.chat_ids is not None:
        save_setting(db, "telegram_chat_ids", payload.chat_ids.strip())
    if payload.my_chat_id is not None:
        settings = get_settings()
        mapping = dict(settings.telegram_user_chats or {})
        user_id = settings.default_user_id
        value = payload.my_chat_id.strip()
        if value:
            mapping[user_id] = value
        else:
            mapping.pop(user_id, None)
        save_setting(db, "telegram_user_chats", mapping)
    if payload.enabled is not None:
        save_setting(db, "telegram_notifications", bool(payload.enabled))
    return _notifications_view()


@router.post("/notifications/test")
def test_notifications() -> dict[str, Any]:
    settings = get_settings()
    photo = notify.test_poster()
    if not notify._telegram_send(
        "CinePick: проверка уведомлений",
        notify.recipients(settings.default_user_id),
        photo=photo,
    ):
        raise HTTPException(status_code=400, detail="Telegram не настроен или недоступен")
    return {"ok": True, "photo": bool(photo)}


@router.get("/notifications/chat-id")
def notifications_chat_id() -> dict[str, Any]:
    chat_id = notify.telegram_updates_chat_id()
    if not chat_id:
        raise HTTPException(
            status_code=404,
            detail="Не нашли chat id: напишите боту сообщение и повторите",
        )
    return {"chat_id": chat_id}


class ReleaseScheduleIn(BaseModel):
    time: str


@router.get("/release-check")
def release_check_state() -> dict[str, Any]:
    """Состояние переиндексации релизов (тот же проход, что у воркера)."""
    from ..services import calendar_checks

    settings = get_settings()
    return {
        **calendar_checks.state(),
        "schedule_time": settings.release_check_time,
        "timezone": "Europe/Moscow",
    }


@router.post("/release-check", status_code=202)
def release_check_start() -> dict[str, Any]:
    """Принудительный переиндексация: календарь и тренды, пауза 30–45 с."""
    from ..services import calendar_checks

    if not calendar_checks.start_manual():
        raise HTTPException(status_code=409, detail="Переиндексация уже идёт")
    return release_check_state()


@router.patch("/release-check")
def release_check_schedule(
    payload: ReleaseScheduleIn, db: Session = Depends(get_db)
) -> dict[str, Any]:
    """Время суточного запуска в московском часовом поясе (HH:MM)."""
    value = payload.time.strip()
    try:
        hour_text, minute_text = value.split(":")
        hour, minute = int(hour_text), int(minute_text)
    except (ValueError, AttributeError):
        raise HTTPException(status_code=400, detail="Время должно быть в формате HH:MM")
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise HTTPException(status_code=400, detail="Некорректное время")

    normalized = f"{hour:02d}:{minute:02d}"
    save_release_check_time(db, normalized)

    from ..worker import reschedule_calendar

    reschedule_calendar(hour, minute)
    return release_check_state()
