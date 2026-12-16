"""Единый администратор Radarr/Sonarr/Prowlarr из мастера первого запуска.

linuxserver-образы *arr по умолчанию стартуют без аутентификации. Мастер
спрашивает один логин и пароль и через API включает Forms-аутентификацию,
чтобы интерфейсы не оставались открытыми для всей локальной сети. Пароль
хранится в runtime-настройках CinePick (как и остальные веб-пароли) и
используется только для входа в сами сервисы.
"""

from __future__ import annotations

from typing import Any

from ..config import get_settings
from ..http import UpstreamError, get_http

# Путь к config/host различается только версией API: v1 у Prowlarr,
# v3 у Radarr/Sonarr.
SERVICES: tuple[tuple[str, str], ...] = (
    ("prowlarr", "/api/v1/config/host"),
    ("radarr", "/api/v3/config/host"),
    ("sonarr", "/api/v3/config/host"),
)

ARR_SERVICES: tuple[str, ...] = ("prowlarr", "radarr", "sonarr")

RESERVED_PASSWORDS = {"admin", "password", "cinepick", "12345678", "qwerty123"}


def validate_admin(username: str, password: str) -> str:
    """Проверить общий логин администратора *arr; вернуть очищенный логин."""
    user = (username or "").strip()
    if not user:
        raise ValueError("Укажите логин администратора")
    if len(password or "") < 8:
        raise ValueError("Пароль администратора — не короче 8 символов")
    if (password or "").lower() in RESERVED_PASSWORDS:
        raise ValueError("Такой пароль слишком простой — выберите другой")
    return user


def _headers(key: str) -> dict[str, str]:
    return {"X-Api-Key": key, "Content-Type": "application/json"}


def _item(service: str) -> dict[str, Any]:
    return {
        "id": f"arr-auth:{service}",
        "title": service.capitalize(),
        "service": service,
    }


def apply_admin(
    username: str,
    password: str,
    *,
    services: tuple[str, ...] | None = None,
) -> list[dict[str, Any]]:
    """Включает Forms-аутентификацию в настроенных *arr.

    Возвращает отчёт по каждому сервису: ok / skipped / error. Ошибка одного
    сервиса не мешает остальным — мастер показывает её и даёт повторить.
    ``services`` ограничивает список: настройки сервиса меняют вход только у
    него самого, а не раздают его пароль остальным *arr.
    """
    settings = get_settings()
    user = username.strip()
    results: list[dict[str, Any]] = []
    for service, path in SERVICES:
        if services is not None and service not in services:
            continue
        base = _item(service)
        if settings.is_mock:
            results.append(
                {**base, "status": "skipped", "message": "mock-режим: проверка пропущена"}
            )
            continue
        url = str(getattr(settings, f"{service}_url", "") or "").rstrip("/")
        key = str(getattr(settings, f"{service}_api_key", "") or "")
        if not url or not key:
            results.append(
                {**base, "status": "skipped", "message": "сервис не настроен"}
            )
            continue
        try:
            current = get_http().get_json(
                service,
                f"{url}{path}",
                headers=_headers(key),
                timeout=20,
                max_retries=0,
            )
            if not isinstance(current, dict):
                raise UpstreamError(service, "unexpected config response", status=502)
            payload = dict(current)
            payload.update(
                {
                    "authenticationMethod": "forms",
                    "authenticationRequired": "enabled",
                    "username": user,
                    "password": password,
                    # config/host требует подтверждение пароля; без него
                    # Radarr/Sonarr отвечают 400 и вход остаётся выключенным.
                    "passwordConfirmation": password,
                }
            )
            get_http().request(
                service,
                "PUT",
                f"{url}{path}",
                json=payload,
                headers=_headers(key),
                timeout=20,
                max_retries=0,
            )
            results.append(
                {**base, "status": "ok", "message": "включён вход по логину и паролю"}
            )
        except UpstreamError as exc:
            results.append({**base, "status": "error", "message": exc.message})
        except Exception as exc:  # noqa: BLE001 — отчёт важнее падения шага
            results.append({**base, "status": "error", "message": str(exc)[:200]})
    return results
