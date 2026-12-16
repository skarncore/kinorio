from __future__ import annotations

import json
from typing import Any
from urllib.parse import urlparse

from sqlalchemy.orm import Session

from .config import get_settings
from .db import SessionLocal
from .models import Setting
from .secrets import decrypt_secrets, encrypt_secrets

OVERRIDES_KEY = "runtime_overrides"

# Every service CinePick can talk to: display name, URL field, key fields.
SERVICES: tuple[dict[str, Any], ...] = (
    {"id": "tmdb", "name": "TMDb", "url": "tmdb_base_url", "keys": ("tmdb_access_token",)},
    {"id": "jellyfin", "name": "Jellyfin", "url": "jellyfin_url", "keys": ("jellyfin_api_key",)},
    {
        "id": "prowlarr",
        "name": "Prowlarr",
        "url": "prowlarr_url",
        "keys": ("prowlarr_api_key",),
        "web": ("prowlarr_web_username", "prowlarr_web_password"),
        "web_auth": "prowlarr_web_auth_enabled",
    },
    {
        "id": "radarr",
        "name": "Radarr",
        "url": "radarr_url",
        "keys": ("radarr_api_key",),
        "web": ("radarr_web_username", "radarr_web_password"),
        "web_auth": "radarr_web_auth_enabled",
    },
    {
        "id": "sonarr",
        "name": "Sonarr",
        "url": "sonarr_url",
        "keys": ("sonarr_api_key",),
        "web": ("sonarr_web_username", "sonarr_web_password"),
        "web_auth": "sonarr_web_auth_enabled",
    },
    {
        "id": "jellyseerr",
        "name": "Jellyseerr",
        "url": "jellyseerr_url",
        "keys": ("jellyseerr_api_key",),
        "web": ("jellyseerr_web_username", "jellyseerr_web_password"),
    },
)

_originals: dict[str, Any] = {}


def _origin(url: str) -> tuple[str, str, int]:
    """origin для проверки «ключ уходит на другой хост»."""
    parsed = urlparse((url or "").strip())
    scheme = (parsed.scheme or "").lower()
    host = (parsed.hostname or "").lower()
    try:
        port = parsed.port
    except ValueError:
        port = None
    if port is None:
        port = 443 if scheme == "https" else 80 if scheme == "http" else 0
    return scheme, host, port


def service_by_id(service_id: str) -> dict[str, Any] | None:
    return next((item for item in SERVICES if item["id"] == service_id), None)


def mask(value: str | None) -> str:
    value = value or ""
    if not value:
        return ""
    if len(value) <= 4:
        return "••••"
    return f"••••{value[-4:]}"


def _set(settings: Any, field: str, value: Any) -> None:
    _originals.setdefault(field, getattr(settings, field))
    setattr(settings, field, value)


def apply_overrides(overrides: dict[str, Any]) -> None:
    settings = get_settings()
    for field, value in overrides.items():
        if not hasattr(settings, field):
            continue
        _set(settings, field, value)


def _load_overrides(db: Session) -> dict[str, Any]:
    row = db.get(Setting, OVERRIDES_KEY)
    if row is None:
        return {}
    try:
        data = json.loads(row.value_json)
    except ValueError:
        return {}
    if not isinstance(data, dict):
        return {}
    return decrypt_secrets(data)


def load_overrides() -> dict[str, Any]:
    with SessionLocal() as db:
        data = _load_overrides(db)
    apply_overrides(data)
    return data


def _save_overrides(db: Session, overrides: dict[str, Any]) -> None:
    row = db.get(Setting, OVERRIDES_KEY)
    payload = json.dumps(overrides, ensure_ascii=False)
    if row is None:
        db.add(Setting(key=OVERRIDES_KEY, value_json=payload))
    else:
        row.value_json = payload
    db.commit()


def save_settings(db: Session, values: dict[str, Any]) -> None:
    """Сохраняет пачку переопределений одной записью (атомарно)."""
    if not values:
        return
    overrides = _load_overrides(db)
    overrides.update(values)
    apply_overrides(overrides)
    _save_overrides(db, encrypt_secrets(overrides))


def save_setting(db: Session, field: str, value: Any) -> None:
    """Сохраняет одно runtime-переопределение (плейлист IPTV и т. п.)."""
    save_settings(db, {field: value})


def save_release_check_time(db: Session, value: str) -> None:
    overrides = _load_overrides(db)
    overrides["release_check_time"] = value
    apply_overrides(overrides)
    _save_overrides(db, encrypt_secrets(overrides))


def save_service(
    db: Session,
    service_id: str,
    *,
    url: str | None = None,
    api_key: str | None = None,
    web_username: str | None = None,
    web_password: str | None = None,
) -> dict[str, Any]:
    service = service_by_id(service_id)
    if service is None:
        raise ValueError(f"unknown service '{service_id}'")

    overrides = _load_overrides(db)

    if url is not None:
        new_url = url.strip().rstrip("/")
        current = str(getattr(get_settings(), service["url"], "") or "").rstrip("/")
        # сохранённый ключ нельзя отправлять на другой хост: при смене
        # origin требуем ввести ключ заново
        if (
            new_url
            and current
            and not (api_key or "").strip()
            and _origin(new_url) != _origin(current)
        ):
            raise ValueError(
                "Адрес сервиса указывает на другой хост — введите ключ заново"
            )
        overrides[service["url"]] = new_url
    web = service.get("web")
    if web and web_username is not None:
        overrides[web[0]] = web_username.strip()
    if web and web_password:
        overrides[web[1]] = web_password

    if api_key:
        key = api_key.strip()
        if service_id == "tmdb":
            # v3 keys are 32 hex chars, v4 tokens are longer and start with eyJ.
            if len(key) <= 40 and all(ch in "0123456789abcdefABCDEF" for ch in key):
                overrides["tmdb_api_key"] = key
                overrides["tmdb_access_token"] = ""
            else:
                overrides["tmdb_access_token"] = key
                overrides["tmdb_api_key"] = ""
        else:
            overrides[service["keys"][0]] = key

    apply_overrides(overrides)
    _save_overrides(db, encrypt_secrets(overrides))
    return service_view(service, overrides)


def service_view(service: dict[str, Any], overrides: dict[str, Any] | None = None) -> dict[str, Any]:
    settings = get_settings()
    url = str(getattr(settings, service["url"], "") or "")
    key = ""
    if service["id"] == "tmdb":
        key = settings.tmdb_access_token or settings.tmdb_api_key
    elif service["id"] == "jellyfin":
        key = settings.jellyfin_api_key or settings.jellyfin_user_token
    else:
        key = str(getattr(settings, service["keys"][0], "") or "")
    configured = bool(url and key)
    web = service.get("web")
    web_username = str(getattr(settings, web[0], "") or "") if web else ""
    web_password = str(getattr(settings, web[1], "") or "") if web else ""
    web_auth_field = service.get("web_auth")
    web_auth_enabled = (
        bool(getattr(settings, web_auth_field, False)) if web_auth_field else False
    )
    return {
        "id": service["id"],
        "name": service["name"],
        "url": url,
        "key_set": bool(key),
        "key_masked": mask(key),
        "configured": configured,
        "web_username": web_username,
        "web_password_set": bool(web_password),
        "web_password_masked": mask(web_password),
        "web_auth_enabled": web_auth_enabled,
    }


def settings_snapshot() -> list[dict[str, Any]]:
    return [service_view(service) for service in SERVICES]


def reset_runtime_overrides() -> None:
    """Restore values captured before overrides (used by tests)."""
    settings = get_settings()
    for field, value in _originals.items():
        setattr(settings, field, value)
    _originals.clear()
