"""Проверка внешних хостов, без которых CinePick не работает.

Список фиксированный (allowlist): подставить произвольный URL нельзя,
поэтому проверка не может превратиться в SSRF. Единственное исключение —
хост TMDb: он берётся из `TMDB_BASE_URL`, потому что при блокировке
пользователь переключается на `api.tmdb.org`, и проверять надо именно тот
адрес, которым CinePick реально пользуется.

Успех — любой HTTP-ответ, включая 401/403/404: он доказывает, что DNS,
TCP и TLS дошли до сервера. Красный статус только при сетевой ошибке,
таймауте или неразрешимом имени. Результат кэшируется на минуту, чтобы
открытый экран не дёргал внешние сервисы чаще, чем нужно.

Роли:
- `baseline` — контрольные сайты, нужны только для диагностики;
- `required` — то, что CinePick запрашивает сам;
- `companion` — то, что запрашивают Radarr и Sonarr: без этого не
  добавляются новые фильмы и сериалы;
- `optional` — дополнительные функции (уведомления): на вердикт не влияют.
"""

from __future__ import annotations

import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from typing import Any

import httpx

from ..config import get_settings
from ..utils import utcnow

TTL = 60.0
REQUEST_TIMEOUT = 4.0
PROBE_DEADLINE = 8.0

# Список хостов. YouTube грузит браузер/телевизор, поэтому его проверяет
# клиент, а не сервер: иначе красная строка на NAS ничего не говорила бы о
# доступности YouTube на телевизоре.
def hosts() -> tuple[dict[str, str], ...]:
    settings = get_settings()
    base = (settings.tmdb_base_url or "https://api.themoviedb.org/3").rstrip("/")
    tmdb_host = httpx.URL(base).host or "api.themoviedb.org"
    return (
        {
            "id": "google",
            "name": "Google",
            "host": "www.google.com",
            "url": "https://www.google.com/generate_204",
            "role": "baseline",
        },
        {
            "id": "yandex",
            "name": "Яндекс",
            "host": "ya.ru",
            "url": "https://ya.ru/",
            "role": "baseline",
        },
        {
            "id": "tmdb_api",
            "name": "TMDb API",
            "host": tmdb_host,
            "url": f"{base}/configuration",
            "role": "required",
        },
        {
            "id": "tmdb_images",
            "name": "Постеры TMDb",
            "host": "image.tmdb.org",
            "url": "https://image.tmdb.org/t/p/w92/",
            "role": "required",
        },
        {
            "id": "wikidata",
            "name": "Wikidata",
            "host": "www.wikidata.org",
            "url": "https://www.wikidata.org/w/api.php?action=query&meta=siteinfo&format=json",
            "role": "required",
        },
        {
            "id": "wikipedia",
            "name": "Википедия",
            "host": "ru.wikipedia.org",
            "url": "https://ru.wikipedia.org/w/api.php?action=query&meta=siteinfo&format=json",
            "role": "required",
        },
        {
            "id": "radarr_metadata",
            "name": "Метаданные Radarr",
            "host": "api.radarr.video",
            "url": "https://api.radarr.video/",
            "role": "companion",
        },
        {
            "id": "sonarr_metadata",
            "name": "Метаданные Sonarr",
            "host": "skyhook.sonarr.tv",
            "url": "https://skyhook.sonarr.tv/",
            "role": "companion",
        },
        {
            "id": "tvdb_images",
            "name": "Постеры TVDB",
            "host": "artworks.thetvdb.com",
            "url": "https://artworks.thetvdb.com/",
            "role": "companion",
        },
        {
            "id": "telegram",
            "name": "Telegram (уведомления)",
            "host": "api.telegram.org",
            "url": "https://api.telegram.org/",
            "role": "optional",
        },
    )


_cache: dict[str, Any] | None = None
_cache_at = 0.0
_lock = threading.Lock()


def _resolve(host: str) -> tuple[list[str], str | None]:
    try:
        infos = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    except OSError as exc:
        return [], str(exc)
    ips: list[str] = []
    for info in infos:
        address = info[4][0]
        if address not in ips:
            ips.append(address)
    return ips[:6], None


def _reason(exc: Exception) -> str:
    text = str(exc)
    low = text.lower()
    if "name or service not known" in low or "nodename nor servname" in low:
        return "DNS не разрешает имя"
    if "timed out" in low or "timeout" in low:
        return "нет ответа за 4 секунды"
    if "connection refused" in low or "connect error" in low:
        return "соединение отклонено"
    if "certificate" in low or "ssl" in low or "tls" in low:
        return "ошибка TLS-сертификата"
    return text[:200] or exc.__class__.__name__


def _probe(host: dict[str, str]) -> dict[str, Any]:
    started = time.monotonic()
    ips, ip_error = _resolve(host["host"])
    result: dict[str, Any] = {
        "id": host["id"],
        "name": host["name"],
        "host": host["host"],
        "url": host["url"],
        "role": host.get("role", "required"),
        "ips": ips,
        "ok": False,
        "status": None,
        "latency_ms": 0,
        "message": None,
    }
    try:
        response = httpx.get(
            host["url"],
            timeout=REQUEST_TIMEOUT,
            follow_redirects=False,
            headers={"User-Agent": "CinePick/0.1"},
        )
    except Exception as exc:  # noqa: BLE001 — диагностика не должна падать
        result["message"] = _reason(exc)
    else:
        # любой код значит, что запрос дошёл: 401/403/404 — тоже успех
        result["ok"] = True
        result["status"] = response.status_code
    if ip_error and result["ok"]:
        result["message"] = f"IP не определился: {ip_error}"
    result["latency_ms"] = int((time.monotonic() - started) * 1000)
    return result


def _failed(host: dict[str, str], message: str) -> dict[str, Any]:
    return {
        "id": host["id"],
        "name": host["name"],
        "host": host["host"],
        "url": host["url"],
        "role": host.get("role", "required"),
        "ips": [],
        "ok": False,
        "status": None,
        "latency_ms": 0,
        "message": message,
    }


def run(force: bool = False) -> dict[str, Any]:
    global _cache, _cache_at

    now = time.monotonic()
    with _lock:
        if not force and _cache is not None and now - _cache_at < TTL:
            return _cache

    checks = hosts()
    with ThreadPoolExecutor(max_workers=len(checks)) as pool:
        futures = [pool.submit(_probe, host) for host in checks]
        results: list[dict[str, Any]] = []
        for host, future in zip(checks, futures):
            try:
                results.append(future.result(timeout=PROBE_DEADLINE))
            except FutureTimeout:
                results.append(_failed(host, "проверка не завершилась вовремя"))
            except Exception as exc:  # noqa: BLE001
                results.append(_failed(host, _reason(exc)))

    payload = {"checked_at": utcnow().isoformat(), "hosts": results}
    with _lock:
        _cache = payload
        _cache_at = time.monotonic()
    return payload


def reset_cache() -> None:
    global _cache, _cache_at
    with _lock:
        _cache = None
        _cache_at = 0.0
