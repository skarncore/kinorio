"""Постоянный кэш обложек медиатеки.

Обложки, которые видны в медиатеке, храним файлами в /data (том переживает
рестарт) и не участвуем в общем prune кэша картинок: пока тайтл есть в
Jellyfin, его обложка лежит на диске. Когда тайтл из медиатеки пропадает,
файл удаляется при следующей синхронизации.
"""

from __future__ import annotations

import logging
import threading
import time
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import data_root, get_settings
from ..db import SessionLocal
from ..http import get_http
from ..models import Title

log = logging.getLogger(__name__)

COOLDOWN = 10 * 60
PAUSE = 0.2
MAX_BYTES = 2 * 1024 * 1024
SIZE = "w342"

_lock = threading.Lock()
_last_run = 0.0


def root() -> Path:
    return data_root() / "library-artwork"


def path_for(media_type: str, tmdb_id: int) -> Path:
    safe = "tv" if media_type == "tv" else "movie"
    return root() / f"{safe}-{int(tmdb_id)}.jpg"


def exists(media_type: str, tmdb_id: int) -> bool:
    return path_for(media_type, tmdb_id).is_file()


def _save(media_type: str, tmdb_id: int, data: bytes) -> None:
    if not data:
        return
    target = path_for(media_type, tmdb_id)
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_suffix(".part")
    temp.write_bytes(data)
    temp.replace(target)


def _poster_bytes(poster_path: str) -> bytes | None:
    url = f"{get_settings().tmdb_image_base}/{SIZE}{poster_path}"
    try:
        response = get_http().request(
            "images",
            "GET",
            url,
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=10.0,
            max_retries=0,
            max_bytes=MAX_BYTES,
        )
    except Exception:
        log.debug("artwork download failed: %s", url, exc_info=True)
        return None
    return response.content


def sync(db: Session, library: dict[int, dict[str, Any]], *, pause: float = PAUSE) -> int:
    """Догрузить недостающие обложки и удалить лишние."""
    wanted: set[tuple[str, int]] = set()
    saved = 0
    for tmdb_id, info in library.items():
        media_type = "tv" if info.get("type") == "Series" else "movie"
        key = (media_type, int(tmdb_id))
        wanted.add(key)
        if exists(*key):
            continue
        title = db.scalar(
            select(Title).where(
                Title.tmdb_id == int(tmdb_id), Title.media_type == media_type
            )
        )
        poster_path = title.poster_path if title is not None else None
        if not poster_path:
            try:
                from .library import sync_title
                from .tmdb import tmdb

                movie = tmdb().details(int(tmdb_id), media_type=media_type)
                title = sync_title(db, movie)
                db.commit()
                poster_path = title.poster_path
            except Exception:
                log.debug("artwork metadata failed for %s/%s", media_type, tmdb_id)
        if not poster_path:
            continue
        data = _poster_bytes(poster_path)
        if data:
            _save(*key, data)
            saved += 1
            if pause:
                time.sleep(pause)

    removed = 0
    base = root()
    if base.exists():
        for file in base.glob("*.jpg"):
            try:
                media_type, raw_id = file.stem.split("-", 1)
                if (media_type, int(raw_id)) not in wanted:
                    file.unlink(missing_ok=True)
                    removed += 1
            except (ValueError, OSError):
                continue
    if saved or removed:
        log.info("library artwork: +%s, -%s", saved, removed)
    return saved


def ensure_async(library: dict[int, dict[str, Any]]) -> bool:
    """Запустить догрузку в фоне, не чаще раза в COOLDOWN."""
    global _last_run
    if get_settings().is_mock or not library:
        return False
    now = time.monotonic()
    with _lock:
        if now - _last_run < COOLDOWN:
            return False
        _last_run = now

    def run() -> None:
        try:
            with SessionLocal() as db:
                sync(db, library)
        except Exception:
            log.warning("library artwork sync failed", exc_info=True)

    threading.Thread(target=run, name="library-artwork", daemon=True).start()
    return True
