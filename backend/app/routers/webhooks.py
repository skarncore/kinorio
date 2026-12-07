from __future__ import annotations

import secrets

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Event, MediaRequest, Title
from ..config import get_settings
from ..services.requests import OPEN_STATES

router = APIRouter(prefix="/api/webhooks", tags=["webhooks"])

IMPORT_EVENTS = {"moviefileimported", "episodefileimported"}

EVENT_STATUS = {
    "grabbed": "downloading",
    "download": "downloading",
    # завершение скачивания ещё не значит «файл в медиатеке»
    "downloadcomplete": "downloading",
    "moviefileimported": "available",
    "episodefileimported": "available",
    "downloadfailed": "failed",
    "rename": None,
}


def _check_token(request: Request) -> None:
    """Вебхуки закрыты секретом; loopback оставляем для локальной отладки."""
    token = (get_settings().webhook_token or "").strip()
    client = request.client.host if request.client else ""
    if client in ("127.0.0.1", "::1"):
        return
    if not token:
        raise HTTPException(
            status_code=401,
            detail="Webhook-токен не настроен (WEBHOOK_TOKEN)",
        )
    provided = (
        request.query_params.get("token")
        or request.headers.get("x-cinepick-token")
        or ""
    )
    if not provided or not secrets.compare_digest(provided, token):
        raise HTTPException(status_code=401, detail="Неверный webhook-токен")


@router.post("/jellyfin", dependencies=[Depends(_check_token)])
def jellyfin_webhook(payload: dict | None = None) -> dict:
    from ..cache import cache
    from ..services import title_feed

    cache.invalidate_service("jellyfin")
    # Карточки не сбрасываем целиком: у них свежее окно 2 минуты, а адресный
    # сброс без tmdb_id из вебхука не сделать.
    return {"ok": True, "received": bool(payload)}


@router.post("/arr", dependencies=[Depends(_check_token)])
def arr_webhook(payload: dict, db: Session = Depends(get_db)) -> dict:
    event_type = str(payload.get("eventType") or "").lower().replace(" ", "")
    movie = payload.get("movie") or {}
    series = payload.get("series") or {}
    # сериал и фильм могут иметь одинаковый tmdb_id — различаем по payload
    media_type = "tv" if series.get("tmdbId") else "movie"
    tmdb_raw = movie.get("tmdbId") or series.get("tmdbId")
    if not tmdb_raw:
        return {"ok": True, "ignored": "no tmdbId"}

    title = db.scalar(
        select(Title).where(
            Title.tmdb_id == int(tmdb_raw), Title.media_type == media_type
        )
    )
    if title is None:
        return {"ok": True, "ignored": "title not tracked"}

    request = db.scalar(
        select(MediaRequest)
        .where(MediaRequest.title_id == title.id, MediaRequest.status.in_(OPEN_STATES))
        .order_by(MediaRequest.created_at.desc())
        .limit(1)
    )
    if request is None:
        return {"ok": True, "ignored": "no open request"}

    new_status = EVENT_STATUS.get(event_type)
    if new_status and new_status != request.status:
        from ..services import title_feed

        title_feed.invalidate(title.tmdb_id, title.media_type)
        request.status = new_status
        db.add(
            Event(
                request_id=request.id,
                status=new_status,
                payload_json={"event": event_type, "source": payload.get("instanceName")},
            )
        )
        db.commit()

    if event_type in IMPORT_EVENTS:
        # Radarr/Sonarr импортировали файл — просим Jellyfin пересканировать
        # библиотеку, иначе новый файл появится только через плановый скан.
        from ..cache import cache
        from ..services import title_feed
        from ..services.jellyfin import jellyfin

        jellyfin().refresh_library()
        cache.invalidate_service("jellyfin")
        title_feed.invalidate(title.tmdb_id, title.media_type)

    return {"ok": True, "status": request.status}
