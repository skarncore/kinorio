"""Импорт завершённых загрузок Sonarr, которые он не берёт сам.

Сезонный пак, привязанный к сериалу по ID из истории захвата, Sonarr
автоматически не импортирует: «release was matched to series by ID».
Файлы при этом уже скачаны — отдаём их в ManualImport с явными seriesId и
episodeIds, как это делается для паков.
"""

from __future__ import annotations

import logging
from typing import Any

from ..cache import cache, make_key
from .sonarr import sonarr

log = logging.getLogger(__name__)

# Пока Sonarr копирует/перемещает файлы, повторно команду не отправляем.
RETRY_AFTER = 30 * 60
BLOCKED_STATES = ("importblocked", "importfailed")


def _files(client: Any, record: dict[str, Any]) -> list[dict[str, Any]]:
    folder = str(record.get("outputPath") or "").strip()
    series_id = int(record.get("seriesId") or 0)
    download_id = str(record.get("downloadId") or "")
    if not folder or not series_id:
        return []
    try:
        candidates = client.manual_import_candidates(folder, series_id)
    except Exception:
        log.warning("sonarr manualimport candidates failed for %s", folder, exc_info=True)
        return []
    files: list[dict[str, Any]] = []
    for item in candidates:
        episodes = [
            int(episode.get("id"))
            for episode in item.get("episodes") or []
            if episode.get("id")
        ]
        if not episodes:
            continue
        files.append(
            {
                "path": item.get("path"),
                "seriesId": int((item.get("series") or {}).get("id") or series_id),
                "episodeIds": episodes,
                "quality": item.get("quality"),
                "languages": item.get("languages") or [],
                "releaseGroup": str(item.get("releaseGroup") or ""),
                "downloadId": download_id,
                "indexerFlags": 0,
            }
        )
    return files


def import_blocked(*, arr: Any | None = None) -> int:
    """Отдать Sonarr файлы, которые он не смог импортировать. Число команд."""
    client = arr or sonarr()
    if not client.enabled:
        return 0
    try:
        queue = client.queue()
    except Exception:
        log.warning("sonarr queue failed", exc_info=True)
        return 0

    imported = 0
    for record in queue:
        if str(record.get("status") or "").lower() != "completed":
            continue
        state = str(record.get("trackedDownloadState") or "").lower()
        if state not in BLOCKED_STATES:
            continue
        key = str(record.get("downloadId") or record.get("outputPath") or "")
        if not key:
            continue
        marker = make_key("sonarr-import", key)
        if cache.contains(marker):
            continue
        files = _files(client, record)
        if not files:
            continue
        try:
            client.manual_import(files)
        except Exception:
            log.warning(
                "sonarr manual import failed for %s", record.get("title"), exc_info=True
            )
            continue
        cache.set("sonarr-import", marker, 1, RETRY_AFTER)
        imported += 1
        log.info(
            "sonarr import queued: %s → %s file(s)",
            record.get("title"),
            len(files),
        )
    return imported
