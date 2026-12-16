"""Идемпотентная обвязка локального стека после мастера первого запуска.

Мастер подключает сервисы по API-ключам, но *arr остаются пустыми: Radarr
не знает, куда складывать фильмы и кому отдавать торренты, Prowlarr не
синхронизирует индексаторы в Radarr/Sonarr, Jellyfin не видит медиатеку.
Здесь та же логика выполняется сервером и возвращает отчёт по каждому
пункту, чтобы мастер мог показать результат и дать повторить.

Модуль ничего не удаляет и не перезаписывает существующие настройки:
повторный запуск только досоздаёт отсутствующее.
"""

from __future__ import annotations

import copy
import logging
import time
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy.orm import Session

from ..config import get_settings
from ..http import UpstreamError, get_http
from . import arr_profiles, webhook_setup
from .jellyfin import jellyfin

log = logging.getLogger(__name__)

ARR_SERVICES = ("prowlarr", "radarr", "sonarr")
ROOT_FOLDERS = {"radarr": "radarr_root_folder", "sonarr": "sonarr_root_folder"}
DOWNLOADS = {"radarr": "radarr", "sonarr": "sonarr"}
REQUEST_TIMEOUT = 6.0
# Общий бюджет обвязки: синхронный шаг мастера не должен упираться в
# proxy_read_timeout nginx (120 с). Каждый запрос получает min(свой таймаут,
# оставшееся время); после исчерпания бюджета пункты сразу получают ошибку.
WIRING_BUDGET_SECONDS = 75.0
_deadline = 0.0


def _timeout(service: str, default: float) -> float:
    if _deadline <= 0:
        return default
    remaining = _deadline - time.monotonic()
    if remaining <= 0:
        raise UpstreamError(service, "не хватило времени на обвязку", status=504)
    return max(0.2, min(default, remaining))


def _item(
    item_id: str, title: str, status: str, message: str | None = None
) -> dict[str, Any]:
    return {
        "id": item_id,
        "title": title,
        "status": status,  # ok | skipped | error
        "message": message,
    }


def _headers(key: str) -> dict[str, str]:
    return {"X-Api-Key": key, "Content-Type": "application/json"}


def _arr(service: str) -> tuple[str, str]:
    settings = get_settings()
    return (
        str(getattr(settings, f"{service}_url", "") or "").rstrip("/"),
        str(getattr(settings, f"{service}_api_key", "") or ""),
    )


def _request(
    service: str,
    method: str,
    url: str,
    *,
    key: str = "",
    payload: Any = None,
    params: Any = None,
    timeout: float = REQUEST_TIMEOUT,
) -> Any:
    response = get_http().request(
        service,
        method,
        url,
        json=payload,
        params=params,
        headers=_headers(key) if key else None,
        timeout=_timeout(service, timeout),
        max_retries=0,
    )
    if not response.content:
        return {}
    try:
        return response.json()
    except ValueError:
        return {}


def _qbit() -> tuple[str, int, bool, str, str]:
    """Внутренний адрес qBittorrent для download client и учётные данные."""
    settings = get_settings()
    parts = urlsplit(settings.qbittorrent_url or "")
    secure = (parts.scheme or "http").lower() == "https"
    return (
        parts.hostname or "qbittorrent",
        parts.port or (443 if secure else 8080),
        secure,
        settings.qbittorrent_username or "",
        settings.qbittorrent_password or "",
    )


def _root_path(service: str) -> str:
    settings = get_settings()
    field = ROOT_FOLDERS[service]
    path = str(getattr(settings, field, "") or "").strip()
    if not path:
        path = "/movies" if service == "radarr" else "/tv"
    return path.rstrip("/") or "/"


def _ensure_root_folder(service: str, path: str | None = None) -> dict[str, Any]:
    base, key = _arr(service)
    title = service.capitalize()
    path = path or _root_path(service)
    if not base or not key:
        return _item(
            f"root:{service}", f"{title}: папка {path}", "skipped", "сервис не настроен"
        )
    try:
        roots = _request(service, "GET", f"{base}/api/v3/rootfolder", key=key)
        if isinstance(roots, list) and any(
            str(item.get("path") or "").rstrip("/") == path.rstrip("/")
            for item in roots
            if isinstance(item, dict)
        ):
            return _item(f"root:{service}", f"{title}: папка {path}", "ok", "уже есть")
        _request(
            service,
            "POST",
            f"{base}/api/v3/rootfolder",
            key=key,
            payload={"path": path},
        )
        return _item(f"root:{service}", f"{title}: папка {path}", "ok", "создана")
    except UpstreamError as exc:
        return _item(f"root:{service}", f"{title}: папка {path}", "error", exc.message)
    except Exception as exc:  # noqa: BLE001 — отчёт важнее падения шага
        return _item(f"root:{service}", f"{title}: папка {path}", "error", str(exc)[:200])


def _download_client_payload(schema: dict[str, Any], service: str) -> dict[str, Any]:
    item = copy.deepcopy(schema)
    host, port, secure, username, password = _qbit()
    values = {
        "host": host,
        "port": port,
        "useSsl": secure,
        "username": username,
        "password": password,
        "apiKey": "",
        "movieCategory": DOWNLOADS.get(service, ""),
        "tvCategory": DOWNLOADS.get(service, ""),
    }
    item["enable"] = True
    item["name"] = "qBittorrent"
    for field in item.get("fields") or []:
        name = field.get("name")
        if name in values:
            field["value"] = values[name]
    return item


def _ensure_download_client(service: str) -> dict[str, Any]:
    base, key = _arr(service)
    title = service.capitalize()
    item_id = f"download-client:{service}"
    if not base or not key:
        return _item(item_id, f"{title}: qBittorrent", "skipped", "сервис не настроен")
    _, _, _, username, password = _qbit()
    if not username or not password:
        return _item(
            item_id, f"{title}: qBittorrent", "skipped", "пароль qBittorrent не задан"
        )
    try:
        current = _request(service, "GET", f"{base}/api/v3/downloadclient", key=key)
        if isinstance(current, list) and any(
            str(item.get("implementation") or "") == "QBittorrent"
            for item in current
            if isinstance(item, dict)
        ):
            return _item(item_id, f"{title}: qBittorrent", "ok", "уже настроен")
        schema = _request(
            service, "GET", f"{base}/api/v3/downloadclient/schema", key=key
        )
        chosen = next(
            (
                item
                for item in (schema if isinstance(schema, list) else [])
                if isinstance(item, dict)
                and str(item.get("implementation") or "") == "QBittorrent"
            ),
            None,
        )
        if chosen is None:
            raise UpstreamError(service, "в схеме нет qBittorrent", status=502)
        payload = _download_client_payload(chosen, service)
        tested = _request(
            service,
            "POST",
            f"{base}/api/v3/downloadclient/test",
            key=key,
            payload=payload,
        )
        if isinstance(tested, dict) and tested.get("isValid") is False:
            raise UpstreamError(service, "qBittorrent не прошёл проверку", status=400)
        _request(
            service,
            "POST",
            f"{base}/api/v3/downloadclient",
            key=key,
            payload=payload,
        )
        return _item(item_id, f"{title}: qBittorrent", "ok", "добавлен")
    except UpstreamError as exc:
        return _item(item_id, f"{title}: qBittorrent", "error", exc.message)
    except Exception as exc:  # noqa: BLE001
        return _item(item_id, f"{title}: qBittorrent", "error", str(exc)[:200])


def _ensure_prowlarr_app(service: str, implementation: str) -> dict[str, Any]:
    base, key = _arr("prowlarr")
    app_base, app_key = _arr(service)
    title = service.capitalize()
    item_id = f"prowlarr-app:{service}"
    if not base or not key:
        return _item(item_id, f"Prowlarr: {title}", "skipped", "Prowlarr не настроен")
    if not app_base or not app_key:
        return _item(item_id, f"Prowlarr: {title}", "skipped", f"{title} не настроен")
    try:
        current = _request("prowlarr", "GET", f"{base}/api/v1/applications", key=key)
        if isinstance(current, list) and any(
            str(item.get("implementation") or "") == implementation
            for item in current
            if isinstance(item, dict)
        ):
            return _item(item_id, f"Prowlarr: {title}", "ok", "уже подключён")
        schema = _request(
            "prowlarr", "GET", f"{base}/api/v1/applications/schema", key=key
        )
        chosen = next(
            (
                item
                for item in (schema if isinstance(schema, list) else [])
                if isinstance(item, dict)
                and str(item.get("implementation") or "") == implementation
            ),
            None,
        )
        if chosen is None:
            raise UpstreamError("prowlarr", f"в схеме нет {implementation}", status=502)
        payload = copy.deepcopy(chosen)
        payload["name"] = title
        payload["enable"] = True
        payload["syncLevel"] = "fullSync"
        values = {
            "prowlarrUrl": base,
            "baseUrl": app_base,
            "apiKey": app_key,
        }
        for field in payload.get("fields") or []:
            name = field.get("name")
            if name in values:
                field["value"] = values[name]
        tested = _request(
            "prowlarr",
            "POST",
            f"{base}/api/v1/applications/test",
            key=key,
            payload=payload,
        )
        warning = ""
        if isinstance(tested, dict) and tested.get("isValid") is False:
            # Prowlarr может не достучаться до *arr из своей сети; приложение
            # всё равно добавляем, иначе синхронизация не заработает никогда.
            warning = "проверка не прошла, добавлено как есть"
            log.warning("prowlarr application %s test failed", service)
        _request(
            "prowlarr",
            "POST",
            f"{base}/api/v1/applications",
            key=key,
            payload=payload,
        )
        return _item(
            item_id,
            f"Prowlarr: {title}",
            "ok",
            warning or "подключён с fullSync",
        )
    except UpstreamError as exc:
        return _item(item_id, f"Prowlarr: {title}", "error", exc.message)
    except Exception as exc:  # noqa: BLE001
        return _item(item_id, f"Prowlarr: {title}", "error", str(exc)[:200])


def _norm_path(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    return text.rstrip("/") or "/"


def _ensure_jellyfin_library(name: str, collection: str, path: str) -> dict[str, Any]:
    client = jellyfin()
    item_id = f"jellyfin:{collection}"
    if get_settings().is_mock:
        return _item(item_id, f"Jellyfin: {name}", "skipped", "mock-режим")
    if not client.enabled:
        return _item(item_id, f"Jellyfin: {name}", "skipped", "Jellyfin не настроен")
    target = _norm_path(path)
    try:
        folders = get_http().get_json(
            "jellyfin",
            client._url("/Library/VirtualFolders"),
            headers=client._headers,
            timeout=_timeout("jellyfin", 10),
            max_retries=0,
        )
        if isinstance(folders, list):
            for item in folders:
                if not isinstance(item, dict):
                    continue
                locations = {_norm_path(loc) for loc in item.get("Locations") or []}
                if target in locations:
                    return _item(
                        item_id,
                        f"Jellyfin: {item.get('Name') or name}",
                        "ok",
                        "уже есть",
                    )
            for item in folders:
                if not isinstance(item, dict):
                    continue
                if str(item.get("Name") or "").strip().casefold() == name.casefold():
                    return _item(
                        item_id,
                        f"Jellyfin: {name}",
                        "skipped",
                        "библиотека с таким именем уже есть (другой путь)",
                    )
        get_http().request(
            "jellyfin",
            "POST",
            client._url("/Library/VirtualFolders"),
            params=[
                ("name", name),
                ("collectionType", collection),
                ("paths", path),
                ("refreshLibrary", "false"),
            ],
            json={
                "Name": name,
                "CollectionType": collection,
                "Paths": [path],
                "LibraryOptions": {},
            },
            headers=client._headers,
            timeout=_timeout("jellyfin", 15),
            max_retries=0,
        )
        return _item(item_id, f"Jellyfin: {name}", "ok", f"создана ({path})")
    except UpstreamError as exc:
        return _item(item_id, f"Jellyfin: {name}", "error", exc.message)
    except Exception as exc:  # noqa: BLE001
        return _item(item_id, f"Jellyfin: {name}", "error", str(exc)[:200])


def _service_ready(service: str) -> tuple[bool, str]:
    base, key = _arr(service)
    if not base or not key:
        return False, "сервис не настроен"
    try:
        _request(
            service,
            "GET",
            f"{base}/api/v3/system/status",
            key=key,
            timeout=5.0,
        )
        return True, ""
    except UpstreamError as exc:
        return False, exc.message
    except Exception as exc:  # noqa: BLE001
        return False, str(exc)[:200]


def _profiles(db: Session) -> list[dict[str, Any]]:
    configured = [service for service in ("radarr", "sonarr") if all(_arr(service))]
    if not configured:
        return [
            _item("profiles", "Профили качества", "skipped", "Radarr/Sonarr не настроены")
        ]
    ready: set[str] = set()
    items: list[dict[str, Any]] = []
    for service in configured:
        ok, message = _service_ready(service)
        if ok:
            ready.add(service)
        else:
            items.append(
                _item(
                    f"profiles:{service}",
                    f"Профили {service.capitalize()}",
                    "error",
                    message,
                )
            )
    if not ready:
        return items
    try:
        result = arr_profiles.apply_all(db, services=ready)
    except Exception as exc:  # noqa: BLE001 — обвязка не должна падать целиком
        items.append(_item("profiles", "Профили качества", "error", str(exc)[:200]))
        return items
    items.append(
        _item(
            "profiles",
            "Профили качества",
            "ok" if result["applied"] else "skipped",
            f"применено: {len(result['applied'])}",
        )
    )
    for key, message in result["failed"].items():
        items.append(
            _item(
                f"profiles:{key}",
                f"Профиль {key}",
                "error",
                message,
            )
        )
    return items


def run(db: Session, public_base: str = "") -> dict[str, Any]:
    """Выполнить все шаги и вернуть отчёт для экрана мастера."""
    global _deadline
    settings = get_settings()
    if settings.is_mock:
        return {
            "ok": True,
            "items": [
                _item(
                    "wiring",
                    "Локальная обвязка",
                    "skipped",
                    "mock-режим: проверка пропущена",
                )
            ],
        }

    _deadline = time.monotonic() + WIRING_BUDGET_SECONDS
    try:
        items: list[dict[str, Any]] = []
        for service in ("radarr", "sonarr"):
            items.append(_ensure_root_folder(service))
        for service in DOWNLOADS:
            items.append(_ensure_download_client(service))
        items.append(_ensure_prowlarr_app("radarr", "Radarr"))
        items.append(_ensure_prowlarr_app("sonarr", "Sonarr"))
        items.append(
            _ensure_jellyfin_library(
                settings.jellyfin_movies_name or "Movies",
                "movies",
                settings.jellyfin_movies_path or "/media/movies",
            )
        )
        items.append(
            _ensure_jellyfin_library(
                settings.jellyfin_tv_name or "TV",
                "tvshows",
                settings.jellyfin_tv_path or "/media/tv",
            )
        )
        items.extend(_profiles(db))

        for hook in webhook_setup.ensure(public_base, deadline=_deadline):
            title = f"Вебхук {str(hook.get('service') or '').capitalize()}"
            if hook.get("ok"):
                items.append(
                    _item(
                        f"webhook:{hook.get('service')}",
                        title,
                        "ok",
                        str(hook.get("action") or "подключён"),
                    )
                )
            else:
                items.append(
                    _item(
                        f"webhook:{hook.get('service')}",
                        title,
                        "error",
                        str(hook.get("message") or "не подключён"),
                    )
                )

        return {
            "ok": not any(item["status"] == "error" for item in items),
            "items": items,
        }
    finally:
        _deadline = 0.0
