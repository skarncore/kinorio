"""Проверка адресов для IPTV-прокси.

Прокси не должен ходить во внутренние сети, на link-local/metadata-адреса
и в loopback. Исключение — хосты из `IPTV_ALLOW_HOSTS` (локальный
плейлист провайдера), если владелец явно их разрешил.

Редиректы следуем вручную: каждый следующий адрес проверяется до запроса,
поэтому 302 на `169.254.169.254` не выполняется вовсе.
"""

from __future__ import annotations

import ipaddress
import socket
import threading
import time
from urllib.parse import urljoin, urlparse

from ..config import get_settings
from ..http import get_http

REDIRECT_STATUSES = {301, 302, 303, 307, 308}
MAX_REDIRECTS = 4
DNS_TTL_SECONDS = 60.0

_dns_cache: dict[str, tuple[float, tuple[str, ...]]] = {}
_dns_lock = threading.Lock()


def reset_dns_cache() -> None:
    with _dns_lock:
        _dns_cache.clear()


def _resolve_addresses(host: str) -> tuple[str, ...]:
    """DNS с коротким кэшем: сегменты HLS идут пачками на один хост."""
    now = time.monotonic()
    with _dns_lock:
        hit = _dns_cache.get(host)
    if hit is not None and hit[0] > now:
        return hit[1]
    infos = socket.getaddrinfo(host, None)
    addresses = tuple(str(info[4][0]).split("%")[0] for info in infos)
    with _dns_lock:
        _dns_cache[host] = (now + DNS_TTL_SECONDS, addresses)
    return addresses


def _allowed_hosts() -> set[str]:
    raw = get_settings().iptv_allow_hosts or ""
    return {part.strip().lower() for part in raw.split(",") if part.strip()}


def _forbidden(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return (
        address.is_loopback
        or address.is_private
        or address.is_link_local
        or address.is_reserved
        or address.is_multicast
        or address.is_unspecified
    )


def assert_allowed_url(url: str, *, resolve: bool = True) -> None:
    """ValueError, если адрес ведёт во внутреннюю сеть или некорректен.

    `resolve=False` — проверка при сохранении настроек: синтаксис и
    литеральные IP, без DNS (хост может быть временно недоступен).
    """
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("Некорректная ссылка")
    host = parsed.hostname.lower()
    if host in _allowed_hosts():
        return
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        literal = None
    if literal is not None:
        if _forbidden(literal):
            raise ValueError("Внутренние адреса запрещены")
        return
    if not resolve:
        return
    try:
        addresses = _resolve_addresses(host)
    except OSError as exc:
        raise ValueError("Хост не найден") from exc
    for raw in addresses:
        try:
            address = ipaddress.ip_address(raw)
        except ValueError:
            continue
        if _forbidden(address):
            raise ValueError("Внутренние адреса запрещены")


def safe_get(service: str, url: str, **kwargs):
    """GET с ручным разбором редиректов: каждый шаг проверяется заранее."""
    current = url
    for _ in range(MAX_REDIRECTS + 1):
        assert_allowed_url(current)
        response = get_http().request(
            service, "GET", current, follow_redirects=False, **kwargs
        )
        if response.status_code not in REDIRECT_STATUSES:
            return response
        location = response.headers.get("location")
        if not location:
            return response
        current = urljoin(current, location)
    raise ValueError("Слишком много перенаправлений")
