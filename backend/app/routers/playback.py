from __future__ import annotations

import logging
import re
import uuid
from typing import Any
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse

from ..schemas import PlaybackPlan, PlaybackProgress, PlaybackStop
from ..services.jellyfin import jellyfin, mime_for_container, season_number

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/play", tags=["playback"])

ITEM_ID = re.compile(r"^[0-9a-zA-Z_-]{4,64}$")
PLAY_SESSION_ID = re.compile(r"^[0-9a-f]{32}$")

# заголовки апстрима, которые нужны плееру для Range и прогресса
STREAM_HEADERS = {
    "content-type",
    "content-length",
    "content-range",
    "accept-ranges",
    "etag",
    "last-modified",
    "cache-control",
}

TICKS_PER_MS = 10_000
WATCHED_RATIO = 0.90

HLS_PATH = re.compile(r"^[0-9A-Za-z_./-]+\.(?:m3u8|ts)$")
# Аудиокодеки, которые Android-декодирует сам в PCM. Остальные (AC-3,
# E-AC-3, DTS и т. п.) на боксе без passthrough не звучат: тогда Jellyfin
# транскодирует звук в стерео AAC, а видео отдаёт копией.
PCM_AUDIO_CODECS = {"aac", "mp3", "flac", "opus", "vorbis", "alac", "wmav2"}

# Качество нативного плеера: ключ -> (max_width, max_height, video_bitrate).
# Jellyfin транскодирует видео в H.264 и звук в стерео AAC (HLS/TS), чтобы
# 4K HEVC-файл игрался на слабом интернете и боксах без HEVC/AC-3.
PLAYBACK_QUALITIES = {
    "1080p8": (1920, 1080, 8_000_000),
    "1080p5": (1920, 1080, 5_000_000),
    "720p3": (1280, 720, 3_000_000),
}


def _needs_pcm_transcode(item: dict[str, Any]) -> bool:
    sources = item.get("MediaSources") or []
    if not sources:
        return False
    streams = sources[0].get("MediaStreams") or []
    audio = [s for s in streams if s.get("Type") == "Audio"]
    if not audio:
        return False
    codec = str(audio[0].get("Codec") or "").lower()
    return bool(codec) and codec not in PCM_AUDIO_CODECS


def _hls_master_url(item_id: str, play_session_id: str) -> str:
    params = {
        "MediaSourceId": item_id,
        "VideoCodec": "copy",
        "AudioCodec": "aac",
        "AudioChannels": "2",
        "TranscodingContainer": "ts",
        "TranscodingProtocol": "hls",
        "SegmentContainer": "ts",
        "MinSegments": "1",
        "BreakOnNonKeyFrames": "True",
        "PlaySessionId": play_session_id,
    }
    return f"/api/play/{item_id}/hls/master.m3u8?{urlencode(params)}"


def _hls_quality_url(
    item_id: str,
    play_session_id: str,
    max_width: int,
    max_height: int,
    video_bitrate: int,
) -> str:
    params = {
        "MediaSourceId": item_id,
        "VideoCodec": "h264",
        "AudioCodec": "aac",
        "AudioChannels": "2",
        "TranscodingContainer": "ts",
        "TranscodingProtocol": "hls",
        "SegmentContainer": "ts",
        "MinSegments": "1",
        "BreakOnNonKeyFrames": "True",
        "VideoBitrate": str(video_bitrate),
        "AudioBitrate": "192000",
        "MaxWidth": str(max_width),
        "MaxHeight": str(max_height),
        "PlaySessionId": play_session_id,
    }
    return f"/api/play/{item_id}/hls/master.m3u8?{urlencode(params)}"


def _item_id(value: str) -> str:
    if not ITEM_ID.match(value or ""):
        raise HTTPException(status_code=400, detail="некорректный id элемента")
    return value


def _ms(ticks) -> int:
    try:
        return max(0, int(ticks or 0) // TICKS_PER_MS)
    except (TypeError, ValueError):
        return 0


def _episode_title(series_title: str, episode: dict) -> str:
    season = episode.get("ParentIndexNumber")
    number = episode.get("IndexNumber")
    if season is None or number is None:
        return str(episode.get("Name") or series_title)
    try:
        label = f"{series_title} · S{int(season):02d}E{int(number):02d}"
    except (TypeError, ValueError):
        return str(episode.get("Name") or series_title)
    name = str(episode.get("Name") or "")
    if name and name != series_title:
        label = f"{label} {name}"
    return label


@router.post("/progress")
def progress(payload: PlaybackProgress) -> dict[str, bool]:
    """Позиция и «просмотрено» в Jellyfin — через UserData, не через Sessions.

    Проверено на Jellyfin 12.4: POST /Users/{id}/Items/{id}/UserData пишет
    PlaybackPositionTicks и обновляет «Продолжить просмотр». Сессии по
    API-ключу привязываются к нулевому пользователю и нам не подходят.
    """
    _item_id(payload.item_id)
    ticks = max(0, payload.position_ms) * TICKS_PER_MS
    client = jellyfin()
    try:
        if payload.played:
            client.mark_played(payload.item_id)
        else:
            client.update_user_data(payload.item_id, position_ticks=ticks)
    except Exception as exc:  # noqa: BLE001 — прогресс не должен ломать плеер
        log.warning("jellyfin progress failed: %s", exc)
        return {"ok": False}
    try:
        from ..services import watch

        watch.record_progress(payload.item_id)
    except Exception as exc:  # noqa: BLE001 — история не должна ломать плеер
        log.warning("watch progress failed: %s", exc)
    return {"ok": True}


@router.post("/stop")
def stop(payload: PlaybackStop) -> dict[str, bool]:
    """Остановить HLS-транскод Jellyfin (смена качества/серии, выход из плеера)."""
    _item_id(payload.item_id)
    if not PLAY_SESSION_ID.match(payload.play_session_id or ""):
        raise HTTPException(status_code=400, detail="некорректный play_session_id")
    try:
        ok = jellyfin().stop_encoding(payload.play_session_id)
    except Exception as exc:  # noqa: BLE001 — остановка не должна ломать плеер
        log.warning("jellyfin stop encoding failed: %s", exc)
        return {"ok": False}
    return {"ok": ok}


@router.get("/{item_id}", response_model=PlaybackPlan)
def plan(item_id: str, pcm: int = 0, quality: str = "") -> PlaybackPlan:
    """План воспроизведения: прямой поток, позиция и запасная ссылка.

    `pcm=1` — просьба устройства отдать звук в PCM-совместимом виде:
    если дорожка не декодируется боксом (AC-3/E-AC-3/DTS), вместо
    прямого потока возвращается HLS-транскод Jellyfin со стерео AAC.
    `quality` — ключ из PLAYBACK_QUALITIES: серверный HLS-транскод видео
    в H.264 и звука в стерео AAC под выбранные разрешение и битрейт.
    """
    _item_id(item_id)
    quality_spec = None
    if quality:
        quality_spec = PLAYBACK_QUALITIES.get(quality)
        if quality_spec is None:
            raise HTTPException(status_code=400, detail="некорректное качество")
    client = jellyfin()
    item = client.item(item_id)
    if item is None:
        raise HTTPException(status_code=404, detail="элемент не найден в Jellyfin")
    title = str(item.get("Name") or "")
    playable_id = item_id
    if str(item.get("Type") or "") == "Series":
        episode = client.series_episode(item_id)
        if episode is None:
            raise HTTPException(
                status_code=404, detail="в сериале нет доступных серий"
            )
        item = episode
        playable_id = str(item.get("Id") or "")
        title = _episode_title(title, item)
    sources = item.get("MediaSources") or []
    container = sources[0].get("Container") if sources else None
    user_data = item.get("UserData") or {}
    season = item.get("ParentIndexNumber")
    number = item.get("IndexNumber")
    play_session_id = None
    if quality_spec is not None:
        play_session_id = uuid.uuid4().hex
        url = _hls_quality_url(playable_id, play_session_id, *quality_spec)
        mime = "application/x-mpegURL"
    elif pcm and _needs_pcm_transcode(item):
        play_session_id = uuid.uuid4().hex
        url = _hls_master_url(playable_id, play_session_id)
        mime = "application/x-mpegURL"
    else:
        url = f"/api/play/{playable_id}/stream"
        mime = mime_for_container(container)
    return PlaybackPlan(
        item_id=playable_id,
        title=title,
        url=url,
        mime=mime,
        position_ms=_ms(user_data.get("PlaybackPositionTicks")),
        duration_ms=_ms(item.get("RunTimeTicks")),
        played=bool(user_data.get("Played")),
        fallback_url=client.deep_link(item_id),
        season=int(season) if isinstance(season, int) else None,
        episode=int(number) if isinstance(number, int) else None,
        play_session_id=play_session_id,
    )


def _watched_progress(row: dict[str, Any]) -> float:
    """Прогресс серии по строке Jellyfin: RunTimeTicks лежит на элементе."""
    user_data = row.get("UserData") or {}
    if user_data.get("Played"):
        return 1.0
    try:
        position = float(user_data.get("PlaybackPositionTicks") or 0)
        total = float(
            row.get("RunTimeTicks") or user_data.get("RunTimeTicks") or 0
        )
    except (TypeError, ValueError):
        return 0.0
    if total <= 0 or position <= 0:
        return 0.0
    ratio = position / total
    if ratio >= WATCHED_RATIO:
        return 1.0
    return round(min(1.0, ratio), 3)


@router.get("/{item_id}/seasons")
def seasons(item_id: str) -> dict[str, Any]:
    """Сезоны и серии для выбора в нативном плеере.

    Принимает и сериал, и эпизод: у эпизода берём SeriesId. Отдаём только
    серии с файлом — остальные нажать нельзя.
    """
    _item_id(item_id)
    client = jellyfin()
    item = client.item(item_id)
    if item is None:
        raise HTTPException(status_code=404, detail="элемент не найден в Jellyfin")
    if str(item.get("Type") or "") == "Series":
        series_id = item_id
    else:
        series_id = str(item.get("SeriesId") or "")
    if not series_id:
        return {"series_id": None, "seasons": []}
    grouped: dict[int, list[dict[str, Any]]] = {}
    for row in client.series_episodes_sorted(series_id):
        if not row.get("MediaSources"):
            continue
        season = season_number(row.get("ParentIndexNumber"))
        number = row.get("IndexNumber")
        if not isinstance(number, int):
            continue
        user_data = row.get("UserData") or {}
        progress = _watched_progress(row)
        grouped.setdefault(season, []).append(
            {
                "item_id": str(row.get("Id") or ""),
                "number": number,
                "name": str(row.get("Name") or ""),
                "watched": bool(user_data.get("Played")) or progress >= 1.0,
                "progress": progress,
            }
        )
    return {
        "series_id": series_id,
        "seasons": [
            {"season": season, "episodes": sorted(rows, key=lambda row: row["number"])}
            for season, rows in sorted(grouped.items())
        ],
    }


@router.get("/{item_id}/adjacent")
def adjacent(item_id: str) -> dict[str, Any]:
    """Соседние серии для кнопок «предыдущая/следующая» в нативном плеере.

    Отдаём только id и подписи: план следующей серии плеер запросит сам
    через `/api/play/{id}`, там же позиция и mime.
    """
    _item_id(item_id)
    pair = jellyfin().episode_neighbors(item_id)
    if pair is None:
        return {"prev": None, "next": None}

    def brief(row: dict[str, Any] | None) -> dict[str, Any] | None:
        if not row:
            return None
        user_data = row.get("UserData") or {}
        return {
            "item_id": str(row.get("Id") or ""),
            "title": _episode_title(str(row.get("SeriesName") or ""), row),
            "position_ms": _ms(user_data.get("PlaybackPositionTicks")),
            "duration_ms": _ms(row.get("RunTimeTicks")),
        }

    return {"prev": brief(pair[0]), "next": brief(pair[1])}


@router.get("/{item_id}/stream")
async def stream(item_id: str, request: Request) -> StreamingResponse:
    """Прокси прямого потока Jellyfin с пробросом Range.

    Ключ Jellyfin остаётся на сервере: клиент ходит к нам, мы — в Jellyfin.
    """
    _item_id(item_id)
    client = jellyfin()
    if client.mock:
        raise HTTPException(status_code=503, detail="в mock-режиме поток недоступен")
    url, headers = client.stream_target(item_id)
    range_header = request.headers.get("range")
    if range_header:
        headers["Range"] = range_header

    client = httpx.AsyncClient(
        timeout=httpx.Timeout(30.0, read=120.0), follow_redirects=True
    )
    try:
        upstream = await client.send(
            client.build_request("GET", url, headers=headers), stream=True
        )
    except Exception as exc:  # noqa: BLE001
        await client.aclose()
        raise HTTPException(status_code=502, detail=f"Jellyfin недоступен: {exc}") from exc

    if upstream.status_code >= 400:
        await upstream.aclose()
        await client.aclose()
        raise HTTPException(
            status_code=upstream.status_code, detail="Jellyfin не отдал поток"
        )

    out_headers = {
        key: value
        for key, value in upstream.headers.items()
        if key.lower() in STREAM_HEADERS
    }

    async def body():
        try:
            async for chunk in upstream.aiter_bytes(64 * 1024):
                yield chunk
        finally:
            await upstream.aclose()
            await client.aclose()

    return StreamingResponse(body(), status_code=upstream.status_code, headers=out_headers)


@router.get("/{item_id}/hls/{rest:path}")
async def hls(item_id: str, rest: str, request: Request) -> StreamingResponse:
    """Прокси HLS-транскода Jellyfin (плейлисты и сегменты).

    Плейлисты Jellyfin содержат относительные ссылки (`main.m3u8`,
    `hls1/main/0.ts?...`), поэтому они естественно резолвятся через этот
    же маршрут. Ключ Jellyfin остаётся на сервере.
    """
    _item_id(item_id)
    if ".." in rest or not HLS_PATH.match(rest):
        raise HTTPException(status_code=400, detail="некорректный путь HLS")
    client = jellyfin()
    if client.mock:
        raise HTTPException(status_code=503, detail="в mock-режиме поток недоступен")
    url, headers = client.hls_target(item_id, rest)
    params = [
        (key, value)
        for key, value in request.query_params.multi_items()
        if key.lower() not in ("api_key", "token")
    ]
    range_header = request.headers.get("range")
    if range_header:
        headers["Range"] = range_header

    http_client = httpx.AsyncClient(
        timeout=httpx.Timeout(30.0, read=120.0), follow_redirects=True
    )
    try:
        upstream = await http_client.send(
            http_client.build_request(
                "GET", url, headers=headers, params=params
            ),
            stream=True,
        )
    except Exception as exc:  # noqa: BLE001
        await http_client.aclose()
        raise HTTPException(status_code=502, detail=f"Jellyfin недоступен: {exc}") from exc

    if upstream.status_code >= 400:
        await upstream.aclose()
        await http_client.aclose()
        raise HTTPException(
            status_code=upstream.status_code, detail="Jellyfin не отдал HLS"
        )

    out_headers = {
        key: value
        for key, value in upstream.headers.items()
        if key.lower() in STREAM_HEADERS
    }

    async def body():
        try:
            async for chunk in upstream.aiter_bytes(64 * 1024):
                yield chunk
        finally:
            await upstream.aclose()
            await http_client.aclose()

    return StreamingResponse(
        body(), status_code=upstream.status_code, headers=out_headers
    )
