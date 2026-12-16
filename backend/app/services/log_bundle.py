"""Архив логов для разбора инцидентов.

Собирает CinePick (api/worker), Prowlarr, Radarr, Sonarr, Jellyfin и
qBittorrent, вырезает секреты и отдаёт ZIP. Ничего не пишет на диск.
"""

from __future__ import annotations

import io
import json
import re
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any

from ..config import data_root, get_settings
from ..http import get_http
from ..secrets import SECRET_FIELDS
from ..version import __version__
from .jellyfin import jellyfin
from .qbittorrent import qbittorrent

MAX_FILE = 300_000
MAX_TOTAL = 3_000_000

_SECRET_PATTERNS = (
    re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._\-]+"),
    re.compile(r"(?i)(basic\s+)[A-Za-z0-9+/=]+"),
    re.compile(r'(?i)(token=")[^"]+'),
    re.compile(r"(?i)(SID=)[^;\s]+"),
    re.compile(r"enc:v1:[A-Za-z0-9_\-=]+"),
    re.compile(
        r"(?i)((?:api[_-]?key|apikey|access[_-]?token|token|password|passkey|"
        r"rsskey|cookie|authorization|x-api-key|set-cookie)\s*[:=]\s*)"
        r"([^\s\"'&,;]+)"
    ),
)

def _known_secrets() -> list[str]:
    settings = get_settings()
    values: list[str] = []
    for field in SECRET_FIELDS:
        value = getattr(settings, field, "") or ""
        if isinstance(value, str) and len(value) >= 6:
            values.append(value)
    return sorted(set(values), key=len, reverse=True)


def redact(text: str) -> str:
    """Убрать известные секреты и типовые заголовки/параметры."""
    if not text:
        return text
    for value in _known_secrets():
        text = text.replace(value, "***")
    for pattern in _SECRET_PATTERNS:
        text = pattern.sub(lambda match: match.group(1) + "***" if match.groups() else "***", text)
    return text


def _tail(path: Path, limit: int = MAX_FILE) -> str:
    try:
        size = path.stat().st_size
        with path.open("rb") as handle:
            if size > limit:
                handle.seek(-limit, 2)
            data = handle.read()
        return data.decode("utf-8", "replace")
    except OSError:
        return ""


def _cinepick_logs() -> list[tuple[str, str]]:
    folder = Path(data_root()) / "logs"
    items: list[tuple[str, str]] = []
    if not folder.is_dir():
        return items
    for path in sorted(folder.glob("*.log")):
        items.append((f"cinepick/{path.name}", _tail(path)))
    return items


def _arr_logs(service: str, base: str, key: str, api: str) -> str:
    if not base or not key:
        return f"{service}: не настроен"
    try:
        data = get_http().get_json(
            service,
            f"{base.rstrip('/')}/api/{api}/log",
            params={
                "page": 1,
                "pageSize": 500,
                "sortKey": "time",
                "sortDirection": "descending",
            },
            headers={"X-Api-Key": key},
            timeout=30,
        )
    except Exception as exc:  # noqa: BLE001 — лог не должен ломать архив
        return f"{service}: логи недоступны ({type(exc).__name__})"
    records = data.get("records") if isinstance(data, dict) else []
    lines: list[str] = []
    for record in records or []:
        if not isinstance(record, dict):
            continue
        stamp = record.get("time") or record.get("timestamp") or ""
        lines.append(
            f"{stamp} [{record.get('level')}] {record.get('logger')}: "
            f"{record.get('message')}"
        )
        exception = record.get("exception")
        if exception:
            lines.append(str(exception)[:2000])
    return "\n".join(lines) or f"{service}: записей нет"


def _jellyfin_logs() -> str:
    client = jellyfin()
    if client.mock or not client.enabled:
        return "jellyfin: не настроен"
    try:
        entries = get_http().get_json(
            "jellyfin",
            client._url("/System/Logs"),
            headers=client._headers,
            timeout=25,
        )
    except Exception as exc:  # noqa: BLE001
        return f"jellyfin: логи недоступны ({type(exc).__name__})"
    names = [
        str(item.get("Name"))
        for item in entries or []
        if isinstance(item, dict) and item.get("Name")
    ][:5]
    parts: list[str] = []
    for name in names:
        try:
            response = get_http().request(
                "jellyfin",
                "GET",
                client._url("/System/Logs/Log"),
                params={"name": name},
                headers=client._headers,
                timeout=30,
            )
            parts.append(f"===== {name} =====\n{response.text[:MAX_FILE]}")
        except Exception as exc:  # noqa: BLE001
            parts.append(f"===== {name} =====\nнедоступен ({type(exc).__name__})")
    return "\n\n".join(parts) or "jellyfin: файлов нет"


def _qbittorrent_logs() -> str:
    client = qbittorrent()
    try:
        records = client.logs(limit=500)
    except Exception as exc:  # noqa: BLE001
        return f"qbittorrent: логи недоступны ({type(exc).__name__})"
    lines = [
        f"{item.get('timestamp', '')} [{item.get('level', '')}] {item.get('message', '')}"
        for item in records or []
        if isinstance(item, dict)
    ]
    return "\n".join(lines) or "qbittorrent: записей нет"


def _meta() -> dict[str, Any]:
    settings = get_settings()
    return {
        "version": __version__,
        "generated_at": datetime.now().astimezone().isoformat(),
        "mock_mode": settings.is_mock,
        "services": {
            "prowlarr": bool(settings.prowlarr_url and settings.prowlarr_api_key),
            "radarr": bool(settings.radarr_url and settings.radarr_api_key),
            "sonarr": bool(settings.sonarr_url and settings.sonarr_api_key),
            "jellyfin": bool(settings.jellyfin_url),
            "qbittorrent": bool(settings.qbittorrent_url),
        },
    }


def build() -> tuple[bytes, str]:
    """Собрать ZIP с логами и вернуть (данные, имя файла)."""
    settings = get_settings()
    parts: list[tuple[str, str]] = []
    parts.extend(_cinepick_logs())
    parts.append(
        (
            "prowlarr/log.txt",
            _arr_logs(
                "prowlarr", settings.prowlarr_url, settings.prowlarr_api_key, "v1"
            ),
        )
    )
    parts.append(
        ("radarr/log.txt", _arr_logs("radarr", settings.radarr_url, settings.radarr_api_key, "v3"))
    )
    parts.append(
        ("sonarr/log.txt", _arr_logs("sonarr", settings.sonarr_url, settings.sonarr_api_key, "v3"))
    )
    parts.append(("jellyfin/log.txt", _jellyfin_logs()))
    parts.append(("qbittorrent/log.txt", _qbittorrent_logs()))

    buffer = io.BytesIO()
    total = 0
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("meta.json", json.dumps(_meta(), ensure_ascii=False, indent=2))
        for name, text in parts:
            cleaned = redact(text or "")
            total += len(cleaned.encode("utf-8"))
            if total > MAX_TOTAL:
                break
            archive.writestr(name, cleaned)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    return buffer.getvalue(), f"cinepick-logs-{stamp}.zip"
