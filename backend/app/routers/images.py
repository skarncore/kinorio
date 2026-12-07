"""Прокси картинок TMDb.

`image.tmdb.org` в домашних сетях и на NAS часто недоступен (DNS-заглушка
или блокировка CDN), хотя `api.tmdb.org` работает. Тогда метаданные
загружаются, а постеры — нет. Здесь картинку забирает сервер и отдаёт
со своего адреса; браузеру достаточно доступа к CinePick.

Байты кэшируются файлами с ограничением по размеру, ответы отдаются с
ETag: повторная загрузка страницы получает 304 без чтения тела.
"""

from __future__ import annotations

import re
from urllib.parse import urlparse

from fastapi import APIRouter, HTTPException, Query, Request, Response

from ..http import get_http
from ..services import image_cache

router = APIRouter(prefix="/api/images", tags=["images"])

ALLOWED_HOSTS = {"image.tmdb.org"}
MAX_BYTES = 1024 * 1024
CACHE_CONTROL = "public, max-age=604800, immutable"

# TMDb отдаёт только эти размеры; всё остальное — ошибка клиента
SIZES = ("w92", "w154", "w185", "w342", "w500", "w780", "original")
_SIZE_SEGMENT = re.compile(r"/(w\d+|original)(?=/|$)")


def _with_size(url: str, size: str | None) -> str:
    if not size:
        return url
    if size not in SIZES:
        raise HTTPException(status_code=400, detail="недопустимый размер картинки")
    # путь вида /t/p/w500/abc.jpg: меняем только сегмент размера
    return _SIZE_SEGMENT.sub(f"/{size}", url, count=1)


def _allowed(url: str) -> None:
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.hostname not in ALLOWED_HOSTS:
        raise HTTPException(status_code=400, detail="Недопустимый источник картинки")


@router.get("")
def image(
    request: Request,
    url: str = Query(min_length=1),
    size: str | None = Query(default=None),
) -> Response:
    _allowed(url)
    source = _with_size(url, size)
    key = f"tmdb:{source}"
    tag = image_cache.etag(key)

    if request.headers.get("if-none-match") == tag:
        return Response(status_code=304, headers={"ETag": tag})

    cached = image_cache.load(key)
    if cached is not None:
        data, content_type = cached
        return Response(
            content=data,
            media_type=content_type,
            headers={"ETag": tag, "Cache-Control": CACHE_CONTROL},
        )

    try:
        response = get_http().request(
            "images",
            "GET",
            source,
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=8.0,
            max_retries=0,
            max_bytes=MAX_BYTES,
        )
    except Exception as exc:
        raise HTTPException(
            status_code=502, detail=f"Картинка недоступна: {type(exc).__name__}"
        ) from exc

    content_type = response.headers.get("content-type", "")
    if not content_type.startswith("image/") or not response.content:
        raise HTTPException(status_code=404, detail="Не изображение")

    image_cache.store(key, response.content, content_type)
    return Response(
        content=response.content,
        media_type=content_type,
        headers={"ETag": tag, "Cache-Control": CACHE_CONTROL},
    )
