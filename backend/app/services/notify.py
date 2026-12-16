"""Уведомления: запись в приложении + Telegram."""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..cache import cache, make_key
from ..config import get_settings
from ..http import UpstreamError, get_http
from ..models import Notification, User

log = logging.getLogger(__name__)

# Telegram ограничивает подпись под фото 1024 символами.
CAPTION_LIMIT = 1024


def recipients(user_id: str | None = None) -> list[str]:
    """Админские chat id + личный chat id пользователя (если задан)."""
    settings = get_settings()
    admins = [
        item.strip()
        for item in (settings.telegram_chat_ids or "").split(",")
        if item.strip()
    ]
    if not admins and (settings.telegram_chat_id or "").strip():
        admins = [settings.telegram_chat_id.strip()]
    personal = None
    mapping = settings.telegram_user_chats or {}
    if user_id and isinstance(mapping, dict):
        personal = str(mapping.get(user_id) or "").strip() or None
    targets = list(dict.fromkeys(admins + ([personal] if personal else [])))
    return targets


def _poster(tmdb_id: int | None, media_type: str = "movie") -> str | None:
    """Публичный URL постера TMDb для подписи под фото.

    Telegram скачивает картинку сам, поэтому годится только http(s)-ссылка.
    Отсутствие постера — не ошибка: уведомление уйдёт текстом.
    """
    if not tmdb_id:
        return None
    settings = get_settings()
    if settings.is_mock:
        return None
    key = make_key("tmdb", "notify-poster", media_type, int(tmdb_id))

    def load() -> str | None:
        from .tmdb import tmdb

        detail = tmdb().details(int(tmdb_id), media_type)
        path = str((detail or {}).get("poster_path") or "")
        if not path:
            return None
        if path.startswith("http"):
            return path
        # Telegram скачивает фото сам, поэтому нужен публичный адрес CDN,
        # а не наш /api/images — он доступен только внутри домашней сети.
        return f"{settings.tmdb_image_base.rstrip('/')}/w500{path}"

    try:
        value = cache.get_or_load("tmdb", key, 7 * 86400, load)
    except Exception:
        log.warning("poster lookup failed for %s", tmdb_id, exc_info=True)
        return None
    if isinstance(value, str) and value.startswith("http"):
        return value
    return None


def test_poster() -> str | None:
    """Обложка для проверочного сообщения: первый постер из трендов TMDb."""
    try:
        from .tmdb import tmdb

        client = tmdb()
        items = client.trending(limit=5, media_type="movie")
    except Exception:
        log.warning("test poster lookup failed", exc_info=True)
        return None
    for item in items:
        url = item.get("poster_url") or client.image(item.get("poster_path"), "w500")
        if isinstance(url, str) and url.startswith("http"):
            return url
    return None


def _telegram_call(token: str, method: str, payload: dict[str, Any]) -> bool:
    try:
        response = get_http().request(
            "telegram",
            "POST",
            f"https://api.telegram.org/bot{token}/{method}",
            json=payload,
            timeout=15,
            max_retries=1,
        )
        data = response.json()
    except Exception:
        log.warning("telegram %s failed", method, exc_info=True)
        return False
    if isinstance(data, dict) and data.get("ok"):
        return True
    log.warning("telegram %s rejected: %s", method, (data or {}).get("description"))
    return False


def _telegram_send(
    text: str, chat_ids: list[str] | None = None, photo: str | None = None
) -> bool:
    settings = get_settings()
    token = (settings.telegram_bot_token or "").strip()
    targets = chat_ids if chat_ids is not None else recipients()
    if not settings.telegram_notifications or not token or not targets:
        return False
    sent = False
    for chat_id in targets:
        delivered = False
        if photo:
            delivered = _telegram_call(
                token,
                "sendPhoto",
                {
                    "chat_id": chat_id,
                    "photo": photo,
                    "caption": text[:CAPTION_LIMIT],
                },
            )
        if not delivered:
            delivered = _telegram_call(
                token,
                "sendMessage",
                {
                    "chat_id": chat_id,
                    "text": text,
                    "disable_web_page_preview": True,
                },
            )
        sent = sent or delivered
    return sent


def _episode_key(payload: dict[str, Any]) -> tuple[int, int, tuple[int, ...]] | None:
    """Ключ «сериал + сезон + серии» для защиты от повторных уведомлений."""
    if str(payload.get("media_type") or "") != "tv":
        return None
    try:
        tmdb_id = int(payload.get("tmdb_id") or 0)
    except (TypeError, ValueError):
        return None
    if not tmdb_id:
        return None
    episodes = tuple(
        sorted(int(number) for number in (payload.get("episodes") or []) if number)
    )
    if not episodes:
        # без номеров серий нельзя отличить новый импорт от повтора
        return None
    return tmdb_id, int(payload.get("season") or 0), episodes


def _already_sent(
    db: Session, user_id: str, kind: str, payload: dict[str, Any]
) -> bool:
    """Такое же уведомление о серии уже было — не дублируем.

    Маркер прочитанной истории Sonarr живёт в кэше и может потеряться
    (сброс namespace, очистка, гонка двух процессов). Тогда старые импорты
    уходили в Telegram повторно; здесь проверяем саму историю уведомлений.
    """
    if kind != "download_done":
        return False
    key = _episode_key(payload)
    if key is None:
        return False
    rows = db.scalars(
        select(Notification)
        .where(Notification.type == kind, Notification.user_id == user_id)
        .order_by(Notification.id.desc())
        .limit(200)
    ).all()
    for row in rows:
        data = row.payload_json or {}
        if _episode_key(data) == key:
            return True
    return False


def send(
    db: Session,
    *,
    user_id: str,
    kind: str,
    text: str,
    payload: dict[str, Any] | None = None,
    telegram: bool = True,
) -> None:
    """Сохранить уведомление в приложении и (опционально) отправить в Telegram."""
    if payload and _already_sent(db, user_id, kind, payload):
        log.debug("notification skipped as duplicate: %s", kind)
        return
    if db.get(User, user_id) is None:
        # воркер и тесты могут стартовать без пользователя
        db.add(User(id=user_id, name="CinePick"))
        db.flush()
    data = dict(payload or {})
    media_type = str(data.get("media_type") or "movie")
    poster = data.get("poster") or _poster(data.get("tmdb_id"), media_type)
    if poster:
        data["poster"] = poster
    db.add(
        Notification(
            user_id=user_id,
            type=kind,
            payload_json={"text": text, **data},
        )
    )
    db.commit()
    if telegram:
        _telegram_send(text, recipients(user_id), photo=poster)


def telegram_updates_chat_id() -> str | None:
    """Первый chat_id из getUpdates — чтобы не искать его вручную."""
    settings = get_settings()
    token = (settings.telegram_bot_token or "").strip()
    if not token:
        return None
    try:
        data = get_http().get_json(
            "telegram",
            f"https://api.telegram.org/bot{token}/getUpdates",
            params={"limit": 20},
            timeout=10,
        )
    except UpstreamError:
        return None
    for update in (data or {}).get("result") or []:
        message = update.get("message") or update.get("edited_message") or {}
        chat = message.get("chat") or {}
        if chat.get("id") is not None:
            return str(chat["id"])
    return None
