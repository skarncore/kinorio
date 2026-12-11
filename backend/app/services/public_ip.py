"""Публичный IP WAN и запись DuckDNS.

Провайдер выдаёт домашнему маршрутизатору динамический IPv4, а WireGuard-
клиенты (телефон, роутер дачи) ходят на `*.duckdns.org:51820`. Если запись
DuckDNS не обновить, туннель отваливается до ручной правки.

Задание раз в 10 минут сверяет текущий адрес с сохранённым; при изменении
обновляет DuckDNS и сообщает об этом в Telegram, при ошибке — отдельным
сообщением. Первый запуск запоминает адрес молча, чтобы после деплоя не
приходило уведомление о «смене» с пустого значения.

Если DuckDNS не настроен, задача сразу выходит: внешний IP не запрашивается,
чтобы сервер не ходил в сторонний сервис ради функции, которой не пользуются.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from ..config import get_settings
from ..db import SessionLocal
from ..http import get_http
from ..models import Setting
from ..utils import utcnow

log = logging.getLogger(__name__)

STATE_KEY = "public_ip_state"

# Порядок важен: первый валидный ответ считается истиной.
IP_SOURCES: tuple[tuple[str, str], ...] = (
    ("ipify", "https://api.ipify.org"),
    ("ifconfig", "https://ifconfig.me/ip"),
)

DUCKDNS_UPDATE_URL = "https://www.duckdns.org/update"


def is_ipv4(value: str) -> bool:
    """Строгая проверка: иначе `502` или HTML-страница уедут в DuckDNS."""
    parts = (value or "").strip().split(".")
    if len(parts) != 4:
        return False
    return all(part.isdigit() and 0 <= int(part) <= 255 for part in parts)


def current_ip() -> str | None:
    """Публичный IPv4 глазами NAS. None — если все источники молчат."""
    for service, url in IP_SOURCES:
        try:
            response = get_http().request(service, "GET", url, timeout=10)
            value = (response.text or "").strip()
        except Exception:
            log.warning("public ip lookup failed via %s", service, exc_info=True)
            continue
        if is_ipv4(value):
            return value
        log.warning("public ip lookup via %s returned %r", service, value[:60])
    return None


def _load_state() -> dict[str, Any]:
    with SessionLocal() as db:
        row = db.get(Setting, STATE_KEY)
        if row is None:
            return {}
        try:
            data = json.loads(row.value_json)
        except ValueError:
            return {}
    return data if isinstance(data, dict) else {}


def _save_state(state: dict[str, Any]) -> None:
    payload = json.dumps(state, ensure_ascii=False)
    with SessionLocal() as db:
        row = db.get(Setting, STATE_KEY)
        if row is None:
            db.add(Setting(key=STATE_KEY, value_json=payload))
        else:
            row.value_json = payload
        db.commit()


def update_duckdns(subdomain: str, token: str, ip: str) -> tuple[bool, str]:
    """Отправить адрес в DuckDNS. `OK` — запись обновлена."""
    try:
        response = get_http().request(
            "duckdns",
            "GET",
            DUCKDNS_UPDATE_URL,
            params={"domains": subdomain, "token": token, "ip": ip},
            timeout=15,
            max_retries=1,
        )
    except Exception as exc:  # noqa: BLE001 — ошибка DuckDNS не должна ронять джобу
        return False, str(exc)
    text = (response.text or "").strip()
    if text.upper() == "OK":
        return True, text
    return False, text or f"HTTP {response.status_code}"


def _notify(text: str) -> bool:
    from .notify import _telegram_send

    try:
        return _telegram_send(text)
    except Exception:
        log.warning("public ip notification failed", exc_info=True)
        return False


def run() -> dict[str, Any]:
    """Проверить IP, обновить DuckDNS, уведомить при изменении."""
    settings = get_settings()
    subdomain = (settings.duckdns_subdomain or "").strip()
    token = (settings.duckdns_token or "").strip()
    if not subdomain or not token:
        # DuckDNS не настроен: функция не используется, поэтому внешний IP
        # не запрашиваем — иначе каждый такой сервер раз в 10 минут ходил бы
        # в сторонний сервис без пользы для владельца.
        return {"ok": True, "duckdns": "not configured"}

    state = _load_state()
    previous = str(state.get("ip") or "")
    checked_at = utcnow().isoformat(timespec="seconds")

    ip = current_ip()
    if ip is None:
        # сеть или оба источника недоступны: тихо ждём следующего запуска,
        # иначе при каждом обрыве уходило бы сообщение в Telegram
        _save_state({**state, "checked_at": checked_at, "error": "ip lookup failed"})
        log.warning("public ip: все источники недоступны")
        return {"ok": False, "reason": "lookup failed"}

    # повторяем обновление, если прошлая попытка не удалась; при повторной
    # ошибке не шлём одно и то же сообщение каждые 10 минут
    retry = bool(state.get("error"))
    if ip == previous and not retry:
        _save_state({**state, "checked_at": checked_at, "error": None})
        return {"ok": True, "ip": ip, "changed": False}

    changed = bool(previous and previous != ip)
    result: dict[str, Any] = {
        "ok": True,
        "ip": ip,
        "previous": previous,
        "changed": changed,
    }

    ok, message = update_duckdns(subdomain, token, ip)
    result.update(duckdns="ok" if ok else "error", message=message)
    if ok:
        log.info("duckdns %s обновлён на %s", subdomain, ip)
        duckdns_line = f"DuckDNS: {subdomain}.duckdns.org обновлён"
    else:
        log.warning("duckdns %s не обновился: %s", subdomain, message)
        duckdns_line = f"DuckDNS: ошибка — {message}"

    # Смена IP — отдельное событие: сообщаем о ней даже если DuckDNS не
    # ответил, иначе владелец не узнает, что внешний адрес изменился.
    if changed:
        _notify(f"🌐 Публичный IP сменился: {previous} → {ip}\n{duckdns_line}")
    elif ok and retry:
        # запись починилась после серии ошибок — одно сообщение
        _notify(f"✅ DuckDNS снова обновляется: {subdomain}.duckdns.org → {ip}")
    elif not ok and message != str(state.get("error") or ""):
        # одинаковую ошибку сообщаем один раз, пока текст не изменится
        _notify(
            f"⚠️ DuckDNS не обновился: {message}\nIP: {ip}, поддомен {subdomain}.duckdns.org"
        )

    _save_state(
        {
            "ip": ip,
            "checked_at": checked_at,
            "updated_at": checked_at if ok else state.get("updated_at"),
            "duckdns": "ok" if ok else "error",
            "error": None if ok else message,
        }
    )
    return result
