"""Отдача готовых превью-клипов (D-108).

API не имеет доступа к медиатеке: здесь читается только файл из
`/data/previews`, запись о котором готова. Поддержан Range, иначе браузер
не сможет перематывать/докачивать MP4.
"""

from __future__ import annotations

import re
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Path as PathParam, Request
from fastapi.responses import Response, StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import TitlePreview
from ..config import get_settings
from ..services import previews

router = APIRouter(prefix="/api/previews", tags=["previews"])

CHUNK_SIZE = 256 * 1024
_RANGE = re.compile(r"^bytes=(\d*)-(\d*)$")


def _parse_range(header: str, size: int) -> tuple[int, int] | None:
    """Разобрать один Range; None — заголовок не применим, 416 — ошибка."""
    match = _RANGE.match(header.strip())
    if not match:
        return None
    start_raw, end_raw = match.groups()
    if not start_raw and not end_raw:
        raise ValueError("empty range")
    if not start_raw:
        suffix = int(end_raw)
        if suffix <= 0:
            raise ValueError("bad suffix")
        start = max(0, size - suffix)
        end = size - 1
    else:
        start = int(start_raw)
        end = int(end_raw) if end_raw else size - 1
    if start >= size or end < start:
        raise ValueError("unsatisfiable")
    return start, min(end, size - 1)


@router.get("/{media_type}/{tmdb_id}")
def preview_file(
    request: Request,
    media_type: str = PathParam(pattern="^(movie|tv)$"),
    tmdb_id: int = PathParam(ge=1),
    db: Session = Depends(get_db),
) -> Response:
    if not get_settings().preview_enabled:
        raise HTTPException(status_code=404, detail="preview not found")
    row = db.scalar(
        select(TitlePreview).where(
            TitlePreview.tmdb_id == int(tmdb_id),
            TitlePreview.media_type == media_type,
            TitlePreview.status == previews.READY_STATUS,
        )
    )
    if row is None or not row.file_name:
        raise HTTPException(status_code=404, detail="preview not found")
    root = previews.previews_dir().resolve()
    target: Path = (root / row.file_name).resolve()
    if not target.is_relative_to(root) or not target.is_file():
        raise HTTPException(status_code=404, detail="preview not found")
    size = target.stat().st_size
    if size <= 0:
        raise HTTPException(status_code=404, detail="preview not found")

    etag = f'"{row.fingerprint or f"{size}-{int(target.stat().st_mtime)}"}"'
    headers = {
        "Accept-Ranges": "bytes",
        "ETag": etag,
        "Cache-Control": "private, max-age=3600",
    }
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)

    range_header = request.headers.get("range")
    start = 0
    end = size - 1
    status = 200
    if range_header:
        try:
            parsed = _parse_range(range_header, size)
        except ValueError:
            return Response(
                status_code=416,
                headers={**headers, "Content-Range": f"bytes */{size}"},
            )
        if parsed is not None:
            start, end = parsed
            status = 206
            headers["Content-Range"] = f"bytes {start}-{end}/{size}"
    length = end - start + 1
    headers["Content-Length"] = str(length)

    def stream():
        with target.open("rb") as handle:
            handle.seek(start)
            remaining = length
            while remaining > 0:
                chunk = handle.read(min(CHUNK_SIZE, remaining))
                if not chunk:
                    break
                remaining -= len(chunk)
                yield chunk

    return StreamingResponse(
        stream(), status_code=status, media_type="video/mp4", headers=headers
    )
