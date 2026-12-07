#!/usr/bin/env python3
"""Проверка подключений CinePick без вывода секретов.

Запуск из корня репозитория:
    .venv/bin/python scripts/check_upstreams.py

Читает .env, проверяет только настроенные сервисы. Не печатает ключи.
"""

from __future__ import annotations

import ipaddress
import socket
import sys
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

import httpx  # noqa: E402

from app.config import get_settings  # noqa: E402

TIMEOUT = 8.0
results: list[tuple[str, str]] = []


def probe(name: str, fn: Callable[[], str]) -> None:
    try:
        detail = fn()
        results.append((name, "ok"))
        print(f"[ok]   {name}: {detail}")
    except httpx.HTTPStatusError as exc:
        body = exc.response.text[:180].replace("\n", " ")
        results.append((name, "fail"))
        print(f"[fail] {name}: HTTP {exc.response.status_code} — {body}")
    except Exception as exc:  # noqa: BLE001 - diagnostic script
        results.append((name, "fail"))
        print(f"[fail] {name}: {type(exc).__name__}: {exc}")


def _tmdb() -> str:
    settings = get_settings()
    if not (settings.tmdb_access_token or settings.tmdb_api_key):
        raise RuntimeError("не настроен (нет TMDB_API_KEY / TMDB_ACCESS_TOKEN)")
    headers = {}
    params: dict[str, str] = {}
    if settings.tmdb_access_token:
        headers["Authorization"] = f"Bearer {settings.tmdb_access_token}"
    else:
        params["api_key"] = settings.tmdb_api_key
    response = httpx.get(
        f"{settings.tmdb_base_url.rstrip('/')}/configuration",
        headers=headers,
        params=params,
        timeout=TIMEOUT,
    )
    response.raise_for_status()
    return f"ключ принят, язык {settings.tmdb_language}"


def _jellyfin() -> str:
    settings = get_settings()
    base = settings.jellyfin_url.rstrip("/")
    if not base:
        raise RuntimeError("не настроен (нет JELLYFIN_URL)")
    public = httpx.get(f"{base}/System/Info/Public", timeout=TIMEOUT)
    public.raise_for_status()
    info = public.json()
    if not settings.jellyfin_api_key:
        return f"сервер {info.get('ServerName')} {info.get('Version')}; API-ключ не задан"
    headers = {"Authorization": f'MediaBrowser Token="{settings.jellyfin_api_key}"'}
    users = httpx.get(f"{base}/Users", headers=headers, timeout=TIMEOUT)
    users.raise_for_status()
    payload = users.json()
    user_id = settings.jellyfin_user_id
    if not user_id:
        admins = [u for u in payload if (u.get("Policy") or {}).get("IsAdministrator")]
        picked = admins[0] if admins else (payload[0] if payload else None)
        user_id = (picked or {}).get("Id", "")
    if not user_id:
        return f"сервер {info.get('ServerName')}; пользователи не найдены"
    items = httpx.get(
        f"{base}/Users/{user_id}/Items",
        headers=headers,
        params={"Recursive": "true", "IncludeItemTypes": "Movie,Series", "Limit": 1},
        timeout=TIMEOUT,
    )
    items.raise_for_status()
    total = items.json().get("TotalRecordCount")
    name = next((u.get("Name") for u in payload if u.get("Id") == user_id), "?")
    link = settings.jellyfin_external_url or settings.jellyfin_url
    return (
        f"сервер {info.get('ServerName')} {info.get('Version')}; "
        f"пользователь {name}; элементов в библиотеке ~{total}; deep-link {link}"
    )


def _prowlarr() -> str:
    settings = get_settings()
    response = httpx.get(
        f"{settings.prowlarr_url.rstrip('/')}/api/v1/system/status",
        headers={"X-Api-Key": settings.prowlarr_api_key},
        timeout=TIMEOUT,
    )
    response.raise_for_status()
    return f"версия {response.json().get('version', '?')}"


def _jellyseerr() -> str:
    settings = get_settings()
    response = httpx.get(
        f"{settings.jellyseerr_url.rstrip('/')}/api/v1/status",
        headers={"X-Api-Key": settings.jellyseerr_api_key},
        timeout=TIMEOUT,
    )
    response.raise_for_status()
    return f"версия {response.json().get('version', '?')}"


def _radarr() -> str:
    settings = get_settings()
    response = httpx.get(
        f"{settings.radarr_url.rstrip('/')}/api/v3/system/status",
        headers={"X-Api-Key": settings.radarr_api_key},
        timeout=TIMEOUT,
    )
    response.raise_for_status()
    return f"версия {response.json().get('version', '?')}"


def _sonarr() -> str:
    settings = get_settings()
    response = httpx.get(
        f"{settings.sonarr_url.rstrip('/')}/api/v3/system/status",
        headers={"X-Api-Key": settings.sonarr_api_key},
        timeout=TIMEOUT,
    )
    response.raise_for_status()
    return f"версия {response.json().get('version', '?')}"


def _enabled(service: str) -> bool:
    settings = get_settings()
    if service == "tmdb":
        return bool(settings.tmdb_access_token or settings.tmdb_api_key)
    if service == "jellyfin":
        return bool(settings.jellyfin_url)
    if service == "prowlarr":
        return bool(settings.prowlarr_url and settings.prowlarr_api_key)
    if service == "jellyseerr":
        return bool(settings.jellyseerr_url and settings.jellyseerr_api_key)
    if service == "radarr":
        return bool(settings.radarr_url and settings.radarr_api_key)
    if service == "sonarr":
        return bool(settings.sonarr_url and settings.sonarr_api_key)
    return False


CHECKS: dict[str, Callable[[], str]] = {
    "TMDb": _tmdb,
    "Jellyfin": _jellyfin,
    "Prowlarr": _prowlarr,
    "Jellyseerr": _jellyseerr,
    "Radarr": _radarr,
    "Sonarr": _sonarr,
}


def _dns_diagnostic() -> None:
    """Read-only DNS check: catch loopback answers without changing anything."""
    hosts = ("api.tmdb.org", "api.themoviedb.org", "image.tmdb.org")
    problem = False
    for host in hosts:
        try:
            infos = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        except socket.gaierror as exc:
            print(f"[fail] DNS {host}: {exc}")
            problem = True
            continue
        addresses = sorted({info[4][0] for info in infos})
        loopback = [
            address
            for address in addresses
            if ipaddress.ip_address(address).is_loopback
        ]
        if loopback:
            print(
                f"[fail] DNS {host}: {', '.join(addresses)} — loopback/DNS-петля. "
                "Проверьте DNS на роутере; приложение это не обходит."
            )
            problem = True
        else:
            print(f"[ok]   DNS {host}: {', '.join(addresses[:3])}")
    if problem:
        results.append(("DNS", "fail"))


def main() -> int:
    settings = get_settings()
    print("CinePick — проверка подключений")
    print(f"mock_mode: {'ВКЛ' if settings.is_mock else 'выкл'} (MOCK_MODE={settings.mock_mode})")
    env_path = ROOT / ".env"
    print(f".env: {'найден' if env_path.exists() else 'НЕ найден — скопируйте .env.example'}")
    print()
    _dns_diagnostic()
    print()

    for name, check in CHECKS.items():
        if _enabled(name.lower()):
            probe(name, check)
        else:
            results.append((name, "skip"))
            print(f"[skip] {name}: не настроен")

    print()
    failed = [name for name, state in results if state == "fail"]
    configured = [name for name, state in results if state == "ok"]
    if failed:
        print(f"Итог: {len(failed)} с ошибкой ({', '.join(failed)}), работает: {len(configured)}")
        return 1
    if not configured:
        print("Итог: ни один сервис не настроен. Заполните .env (шаг 1: TMDb + Jellyfin).")
        return 2
    print(f"Итог: всё настроенное отвечает ({', '.join(configured)}).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
