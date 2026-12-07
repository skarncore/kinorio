from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.orm import Session

from ..db import get_db
from ..http import UpstreamError
from ..schemas import DownloadItem, PendingDownload
from ..services import downloads, packs, requests as requests_service
from ..services.qbittorrent import qbittorrent

router = APIRouter(prefix="/api/downloads", tags=["downloads"])


@router.get("/pending", response_model=list[PendingDownload])
def pending_downloads(db: Session = Depends(get_db)) -> list[PendingDownload]:
    """Заявки без загрузки: Radarr/Sonarr ещё ищут релиз."""
    return [PendingDownload(**item) for item in requests_service.pending(db)]


@router.get("", response_model=list[DownloadItem])
def list_downloads(
    response: Response, db: Session = Depends(get_db)
) -> list[DownloadItem]:
    """Active downloads plus items finished in the last week."""
    response.headers["Cache-Control"] = "private, max-age=5"
    active = downloads.active()
    downloads.sync_history(db, active)
    downloads.backfill(db)
    items = active + packs.active_items(db) + downloads.completed(db, skip=active)
    return [DownloadItem(**item) for item in items]


def _client():
    client = qbittorrent()
    if not client.enabled:
        raise HTTPException(
            status_code=503,
            detail="qBittorrent не настроен — заполните QBITTORRENT_* в настройках",
        )
    return client


@router.post("/{download_id}/stop")
def stop_download(download_id: str) -> dict:
    try:
        _client().stop(download_id.lower())
    except UpstreamError as exc:
        raise HTTPException(status_code=502, detail=f"qBittorrent: {exc.message}") from exc
    return {"ok": True, "paused": True}


@router.post("/{download_id}/start")
def start_download(download_id: str) -> dict:
    try:
        _client().start(download_id.lower())
    except UpstreamError as exc:
        raise HTTPException(status_code=502, detail=f"qBittorrent: {exc.message}") from exc
    return {"ok": True, "paused": False}
