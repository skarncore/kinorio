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

# Radarr/Sonarr присылают `Download`, когда файл импортирован; старые
# названия оставлены для совместимости с ручными тестами.
IMPORT_EVENTS = {"moviefileimported", "episodefileimported", "download"}

EVENT_STATUS = {
    "grabbed": "downloading",
    # onDownload у arr — это уже импорт файла в медиатеку
    "download": "available",
    "downloadcomplete": "downloading",
    "moviefileimported": "available",
    "episodefileimported": "available",
    "downloadfailed": "failed",
    "downloadfailure": "failed",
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


def _download_id(payload: dict) -> str:
    info = payload.get("downloadInfo")
    if isinstance(info, dict):
        value = str(info.get("downloadId") or "").strip()
        if value:
            return value
    return str(payload.get("downloadId") or "").strip()


def _indexer_for(media_type: str, download_id: str) -> str | None:
    """Индексер из истории arr: в вебхуке о сбое его нет."""
    if not download_id:
        return None
    try:
        if media_type == "tv":
            from ..services.sonarr import sonarr

            return sonarr().indexer_for_download(download_id)
        from ..services.radarr import radarr

        return radarr().indexer_for_download(download_id)
    except Exception:
        return None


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

    try:
        from ..services import diagnostics

        failure = event_type == "downloadfailed" or "failed" in event_type or (
            "manualinteraction" in event_type
        )
        indexer = (
            _indexer_for(media_type, _download_id(payload)) if failure else None
        )
        diagnostics.record_webhook_failure(
            db,
            tmdb_id=title.tmdb_id,
            media_type=title.media_type,
            title_name=title.title,
            event_type=event_type,
            payload=payload,
            indexer=indexer,
        )
        if event_type in IMPORT_EVENTS:
            # Файл импортирован — старые ошибки поиска и импорта больше не
            # актуальны, иначе на странице тайтла висит «Почему не скачалось?».
            diagnostics.resolve_title(db, title.tmdb_id, title.media_type)
    except Exception:
        pass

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
