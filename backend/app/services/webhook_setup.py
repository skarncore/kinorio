"""Автоматическое подключение вебхуков Radarr/Sonarr к CinePick.

Пользователю не нужно вручную создавать Connection → Webhook: после
мастера настройки (и по кнопке в разделе «Сервисы») CinePick сам заводит
подключение с нужным URL и токеном.
"""

from __future__ import annotations

import copy
import logging
import secrets
import time
from typing import Any
from urllib.parse import urlparse

from ..config import get_settings
from ..http import UpstreamError, get_http

log = logging.getLogger(__name__)

NAME = "CinePick"


def _request(
    service: str,
    method: str,
    url: str,
    key: str,
    payload: Any = None,
    *,
    deadline: float | None = None,
) -> Any:
    timeout = 25.0
    if deadline is not None:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise UpstreamError(service, "не хватило времени на обвязку", status=504)
        timeout = max(0.2, min(timeout, remaining))
    response = get_http().request(
        service,
        method,
        url,
        json=payload,
        headers={"X-Api-Key": key, "Content-Type": "application/json"},
        timeout=timeout,
        max_retries=0,
    )
    if not response.content:
        return {}
    try:
        return response.json()
    except ValueError:
        return {}


def ensure_token() -> str:
    settings = get_settings()
    token = (settings.webhook_token or "").strip()
    if token:
        return token
    token = secrets.token_hex(24)
    from ..db import SessionLocal
    from ..runtime_settings import save_setting

    with SessionLocal() as db:
        save_setting(db, "webhook_token", token)
    return token


def _webhook_payload(schema: list[dict[str, Any]], url: str) -> dict[str, Any]:
    item = copy.deepcopy(
        next(x for x in schema if x.get("implementation") == "Webhook")
    )
    for field in list(item):
        if field.startswith("on") and isinstance(item[field], bool):
            item[field] = True
    item["name"] = NAME
    item["fields"] = [dict(f) for f in item.get("fields") or []]
    for field in item["fields"]:
        if field.get("name") == "url":
            field["value"] = url
        elif field.get("name") == "method":
            # select в Radarr/Sonarr: 1 — POST, 2 — PUT.
            field["value"] = 1
    item.pop("id", None)
    return item


def _find_existing(items: Any) -> dict[str, Any] | None:
    """Найти уже созданное подключение CinePick.

    Radarr/Sonarr переименовывают получателя в «CinePick Webhook», поэтому
    ориентируемся на URL вебхука, а имя — только как запасной признак.
    """
    if not isinstance(items, list):
        return None
    for item in items:
        if not isinstance(item, dict) or item.get("implementation") != "Webhook":
            continue
        url = str(
            next(
                (
                    field.get("value")
                    for field in item.get("fields") or []
                    if field.get("name") == "url"
                ),
                "",
            )
        )
        if "/api/webhooks/arr" in url:
            return item
    for item in items:
        if not isinstance(item, dict):
            continue
        if str(item.get("name") or "") in {NAME, f"{NAME} Webhook"}:
            return item
    return None


def _candidates(service_base: str, public_base: str) -> list[str]:
    """Куда Radarr/Sonarr могут достучаться до CinePick.

    В установке по умолчанию оба живут в одной compose-сети, и имя `web`
    надёжнее внешнего адреса: из macvlan адрес NAS недоступен. Для внешних
    инсталляций первым пробуем адрес из браузера.
    """
    host = (urlparse(service_base or "").hostname or "").lower()
    internal = host in {"radarr", "sonarr", "localhost", "127.0.0.1"}
    public = public_base.rstrip("/")
    internal_url = "http://web"
    seen: list[str] = []
    for value in ([internal_url, public] if internal else [public, internal_url]):
        if value and value not in seen:
            seen.append(value)
    return seen


def _looks_unreachable(exc: Exception) -> bool:
    text = str(exc).lower()
    return any(
        word in text
        for word in ("unreachable", "timed out", "timeout", "connection", "connect")
    )


def _ensure_one(
    service: str,
    base: str,
    key: str,
    token: str,
    public_base: str,
    deadline: float | None = None,
) -> dict[str, Any]:
    last_error = ""
    extra: dict[str, Any] = {} if deadline is None else {"deadline": deadline}
    for root in _candidates(base, public_base):
        url = f"{root}/api/webhooks/arr?token={token}"
        try:
            schema = _request(
                service,
                "GET",
                f"{base.rstrip('/')}/api/v3/notification/schema",
                key,
                **extra,
            )
            payload = _webhook_payload(schema, url)
            existing = _request(
                service,
                "GET",
                f"{base.rstrip('/')}/api/v3/notification",
                key,
                **extra,
            )
            current = _find_existing(existing)
            if current:
                payload["id"] = current.get("id")
                _request(
                    service,
                    "PUT",
                    f"{base.rstrip('/')}/api/v3/notification/{current.get('id')}",
                    key,
                    payload,
                    **extra,
                )
                return {"service": service, "ok": True, "action": "updated", "url": root}
            _request(
                service,
                "POST",
                f"{base.rstrip('/')}/api/v3/notification",
                key,
                payload,
                **extra,
            )
            return {"service": service, "ok": True, "action": "created", "url": root}
        except Exception as exc:  # noqa: BLE001 — переходим к следующему адресу
            last_error = str(exc)[:200]
            if _looks_unreachable(exc):
                continue
            break
    return {
        "service": service,
        "ok": False,
        "message": last_error or "не удалось подключить",
    }


def ensure(public_base: str, *, deadline: float | None = None) -> list[dict[str, Any]]:
    settings = get_settings()
    token = ensure_token()
    results: list[dict[str, Any]] = []
    for service, base, key in (
        ("radarr", settings.radarr_url, settings.radarr_api_key),
        ("sonarr", settings.sonarr_url, settings.sonarr_api_key),
    ):
        if not base or not key:
            results.append(
                {"service": service, "ok": False, "message": "сервис не настроен"}
            )
            continue
        result = _ensure_one(
            service, base, key, token, public_base, deadline=deadline
        )
        log.info(
            "webhook setup %s: %s",
            service,
            "ok" if result.get("ok") else result.get("message"),
        )
        results.append(result)
    return results
