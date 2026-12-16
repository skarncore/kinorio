from __future__ import annotations

import base64
import re
from urllib.parse import quote, urljoin, urlparse

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from ..cache import cache, make_key
from ..config import get_settings as app_settings
from ..db import get_db
from ..http import UpstreamError, get_http
from ..runtime_settings import save_setting
from ..schemas import IptvChannel, IptvGuide, IptvSettings, IptvSettingsIn
from ..services import iptv, iptv_checks, net_guard

router = APIRouter(prefix="/api/iptv", tags=["iptv"])

CHROME_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)
PROXY_HEADERS = {
    "Access-Control-Allow-Origin": "*",
    "Cache-Control": "no-cache",
}


def _assert_public(url: str) -> None:
    try:
        net_guard.assert_allowed_url(url)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _check_setting_url(url: str) -> None:
    """Проверка URL в настройках: без DNS, чтобы не блокировать недоступный хост."""
    try:
        net_guard.assert_allowed_url(url, resolve=False)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _proxy_url(url: str) -> str:
    return f"/api/iptv/hls?url={quote(url, safe='')}"


@router.get("/logo")
def logo(url: str) -> Response:
    """Прокси логотипов: imgur и CDN часто не отдают картинки напрямую."""
    _assert_public(url)
    result = iptv.fetch_logo(url)
    if result is None:
        raise HTTPException(status_code=404, detail="Логотип недоступен")
    data, content_type = result
    return Response(
        data,
        media_type=content_type,
        headers={
            "Access-Control-Allow-Origin": "*",
            "Cache-Control": "public, max-age=604800",
        },
    )



STREAM_HEADERS = {
    "content-type",
    "content-range",
    "accept-ranges",
    "etag",
    "last-modified",
}


def _open_stream(url: str, *, headers: dict[str, str], timeout: float = 20.0):
    """GET потоком с проверкой каждого редиректа через net_guard."""
    current = url
    for _ in range(net_guard.MAX_REDIRECTS + 1):
        net_guard.assert_allowed_url(current)
        response = get_http().stream(
            "iptv", "GET", current, headers=headers, timeout=timeout
        )
        if response.status_code in net_guard.REDIRECT_STATUSES:
            location = response.headers.get("location")
            response.close()
            if not location:
                raise HTTPException(status_code=502, detail="Пустой редирект")
            current = urljoin(current, location)
            continue
        return response, current
    raise HTTPException(status_code=502, detail="Слишком много перенаправлений")


def _read_manifest(response, limit: int) -> str:
    """Манифест маленький: читаем целиком, но с ограничением размера."""
    data = bytearray()
    try:
        for chunk in response.iter_bytes(64 * 1024):
            data.extend(chunk)
            if len(data) > limit:
                raise HTTPException(
                    status_code=502, detail="Манифест потока слишком большой"
                )
    finally:
        response.close()
    return data.decode("utf-8", "replace")


def _stream_segment(response, media_type: str) -> StreamingResponse:
    """Отдаём сегмент кусками: память не зависит от размера файла."""
    limit = max(1, int(app_settings().iptv_max_segment_bytes))

    def body():
        sent = 0
        try:
            for chunk in response.iter_bytes(64 * 1024):
                remaining = limit - sent
                if remaining <= 0:
                    break
                if len(chunk) > remaining:
                    yield chunk[:remaining]
                    break
                sent += len(chunk)
                yield chunk
        finally:
            response.close()

    headers = {
        key: value
        for key, value in response.headers.items()
        if key.lower() in STREAM_HEADERS
    }
    headers.update(PROXY_HEADERS)
    return StreamingResponse(
        body(),
        status_code=response.status_code,
        media_type=media_type or "application/octet-stream",
        headers=headers,
    )


@router.get("/hls")
def hls(url: str, request: Request) -> Response:
    """Прокси HLS: снимает CORS и mixed-content у чужих CDN."""
    _assert_public(url)
    parsed = urlparse(url)
    headers = {
        "User-Agent": CHROME_UA,
        "Referer": f"{parsed.scheme}://{parsed.netloc}/",
    }
    range_header = request.headers.get("range")
    if range_header:
        headers["Range"] = range_header

    try:
        response, final_url = _open_stream(url, headers=headers)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=502, detail=f"Поток недоступен: {type(exc).__name__}: {exc}"
        ) from exc

    content_type = response.headers.get("content-type", "")
    is_playlist = "mpegurl" in content_type or urlparse(final_url).path.lower().endswith(
        (".m3u8", ".m3u")
    )
    if not is_playlist:
        return _stream_segment(response, content_type)

    text = _read_manifest(response, app_settings().iptv_max_manifest_bytes)
    lines: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            lines.append("")
            continue
        if stripped.startswith("#"):
            lines.append(
                re.sub(
                    r'URI="([^"]+)"',
                    lambda match: f'URI="{_proxy_url(urljoin(final_url, match.group(1)))}"',
                    stripped,
                )
            )
        else:
            lines.append(_proxy_url(urljoin(final_url, stripped)))
    return Response(
        "\n".join(lines),
        media_type="application/vnd.apple.mpegurl",
        headers=PROXY_HEADERS,
    )


@router.get("/dash")
def dash(url: str, request: Request) -> Response:
    """Прокси DASH: MPD переписывается, сегменты идут через сервер.

    `url=1tv://live` — Первый канал: адрес берётся из официального API
    вещателя при каждом запросе (подпись живёт недолго).
    """
    if url == iptv.ONE_TV_STREAM:
        target = iptv.resolve_one_tv()
        if not target:
            raise HTTPException(
                status_code=502, detail="Первый канал: не удалось получить поток"
            )
    else:
        _assert_public(url)
        target = url

    parsed = urlparse(target)
    headers = {
        "User-Agent": CHROME_UA,
        "Referer": f"{parsed.scheme}://{parsed.netloc}/",
    }
    range_header = request.headers.get("range")
    if range_header:
        headers["Range"] = range_header

    try:
        response, final_url = _open_stream(target, headers=headers, timeout=15)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=502, detail=f"Поток недоступен: {type(exc).__name__}: {exc}"
        ) from exc

    content_type = response.headers.get("content-type", "")
    is_manifest = "dash+xml" in content_type or urlparse(final_url).path.lower().endswith(
        ".mpd"
    )
    if is_manifest:
        text = _read_manifest(response, app_settings().iptv_max_manifest_bytes)
        return Response(
            iptv.rewrite_mpd(text, final_url),
            media_type="application/dash+xml",
            headers=PROXY_HEADERS,
        )
    return _stream_segment(response, content_type)


@router.get("/channels", response_model=list[IptvChannel])
def list_channels(response: Response) -> list[IptvChannel]:
    response.headers["Cache-Control"] = "private, max-age=60"
    try:
        return [IptvChannel(**item) for item in iptv.channels()]
    except UpstreamError as exc:
        raise HTTPException(status_code=502, detail=f"IPTV: {exc.message}") from exc


@router.get("/guide", response_model=IptvGuide)
def guide(date: str | None = Query(default=None)) -> IptvGuide:
    try:
        return IptvGuide(**iptv.guide(date))
    except UpstreamError as exc:
        raise HTTPException(status_code=502, detail=f"IPTV: {exc.message}") from exc


@router.get("/probe")
def probe(url: str, force: bool = False) -> dict:
    """Реальное качество потока по манифесту (без догадок по названию).

    `force=true` — перепроверить сейчас, не доверяя кэшу.
    """
    if url != iptv.ONE_TV_STREAM:
        _assert_public(url)
    return iptv.probe_stream(url, force=force)


@router.get("/check")
def check_state() -> dict:
    return iptv_checks.state()


@router.post("/check", status_code=202)
def check_start() -> dict:
    if not iptv_checks.start_manual():
        raise HTTPException(status_code=409, detail="Проверка уже идёт")
    return iptv_checks.state()


@router.get("/settings", response_model=IptvSettings)
def get_settings() -> IptvSettings:
    return IptvSettings(**iptv.settings_view())


@router.patch("/settings", response_model=IptvSettings)
def update_settings(
    payload: IptvSettingsIn, db: Session = Depends(get_db)
) -> IptvSettings:
    if payload.playlist_url is not None:
        value = payload.playlist_url.strip()
        if value:
            _check_setting_url(value)
        save_setting(db, "iptv_playlist_url", value)
    if payload.epg_url is not None:
        value = payload.epg_url.strip()
        if value:
            _check_setting_url(value)
        save_setting(db, "iptv_epg_url", value)
    if payload.catalog_enabled is not None:
        save_setting(db, "iptv_catalog_enabled", bool(payload.catalog_enabled))
    return IptvSettings(**iptv.settings_view())
