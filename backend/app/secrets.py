from __future__ import annotations

import base64
import hashlib
import logging
from typing import Any

from cryptography.fernet import Fernet, InvalidToken

from .config import get_settings

log = logging.getLogger(__name__)

PREFIX = "enc:v1:"

# Поля runtime-настроек, которые нельзя хранить в базе открытым текстом.
SECRET_FIELDS: frozenset[str] = frozenset(
    {
        "tmdb_api_key",
        "tmdb_access_token",
        "jellyfin_api_key",
        "jellyfin_user_token",
        "prowlarr_api_key",
        "radarr_api_key",
        "sonarr_api_key",
        "jellyseerr_api_key",
        "prowlarr_web_password",
        "radarr_web_password",
        "sonarr_web_password",
        "jellyseerr_web_password",
        "qbittorrent_password",
        "telegram_bot_token",
        "home_assistant_token",
        "web_auth_password",
        "webhook_token",
        "torznab_api_key",
    }
)


def _fernet() -> Fernet | None:
    settings = get_settings()
    raw = (settings.secrets_key or "").strip()
    if not raw:
        token = (settings.setup_token or "").strip()
        if not token:
            return None
        raw = base64.urlsafe_b64encode(hashlib.sha256(token.encode()).digest()).decode()
    try:
        return Fernet(raw.encode() if isinstance(raw, str) else raw)
    except (ValueError, TypeError):
        log.warning("SECRETS_KEY не является ключом Fernet — секреты останутся открытыми")
        return None


def encrypt_secrets(values: dict[str, Any]) -> dict[str, Any]:
    """Шифрует только секретные строки, остальные значения не трогает."""
    fernet = _fernet()
    if fernet is None:
        return values
    result = dict(values)
    for field, value in values.items():
        if (
            field in SECRET_FIELDS
            and isinstance(value, str)
            and value
            and not value.startswith(PREFIX)
        ):
            result[field] = PREFIX + fernet.encrypt(value.encode()).decode()
    return result


def decrypt_secrets(values: dict[str, Any]) -> dict[str, Any]:
    """Расшифровывает секреты; битые значения отбрасываются, не роняя API."""
    result = dict(values)
    for field, value in values.items():
        if field not in SECRET_FIELDS or not isinstance(value, str):
            continue
        if not value.startswith(PREFIX):
            # Старая открытая запись: читаем как есть и зашифруем при следующей
            # записи.
            continue
        fernet = _fernet()
        if fernet is None:
            log.warning("Секрет %s зашифрован, но ключ недоступен", field)
            result.pop(field, None)
            continue
        try:
            result[field] = fernet.decrypt(value[len(PREFIX) :].encode()).decode()
        except InvalidToken:
            log.warning("Секрет %s не расшифровывается — пропускаем", field)
            result.pop(field, None)
    return result
