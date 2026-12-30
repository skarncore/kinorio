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
from ..config import get_settings
from ..db import session_scope
from . import notify
from .sonarr import sonarr

log = logging.getLogger(__name__)

# Пока Sonarr копирует/перемещает файлы, повторно команду не отправляем.
RETRY_AFTER = 30 * 60
BLOCKED_STATES = ("importblocked", "importfailed")


def _quality_name(quality: Any) -> str:
    return str(((quality or {}).get("quality") or {}).get("name") or "")


def _profile_quality(profile: dict[str, Any]) -> tuple[set[str], dict[str, int]]:
    """Разрешённые качества и их порядок в профиле (больше — лучше)."""
    allowed: set[str] = set()
    ranks: dict[str, int] = {}
    for index, item in enumerate(profile.get("items") or []):
        quality = item.get("quality") or {}
        name = str(quality.get("name") or "")
        if name:
            ranks[name] = index
            if item.get("allowed"):
                allowed.add(name)
            continue
        for sub in item.get("items") or []:
            sub_name = str((sub.get("quality") or {}).get("name") or "")
            if not sub_name:
                continue
            ranks[sub_name] = index
            if item.get("allowed") and sub.get("allowed", True):
                allowed.add(sub_name)
    return allowed, ranks


def _quality_guard(
    client: Any,
    record: dict[str, Any],
    files: list[dict[str, Any]],
    *,
    partial: bool = False,
) -> tuple[str | None, list[int]]:
    """Не даём ManualImport заменить хорошие серии релизом ниже профиля.

    Sonarr блокирует импорт, когда файл не проходит как апгрейд, а ручной
    импорт в обход этой проверки заменил бы 1080p на 480p. Возвращаем
    причину пропуска и серии без файлов, для которых стоит искать другой
    релиз.

    `partial=True` — для пака сериала: файлы с уже имеющимися сериями
    лучшего качества выбрасываются из `files`, остальные (новые серии или
    апгрейд) импортируются. Иначе пак S01E01-E03 с хорошими E01-E02 и
    недостающей E03 отклонялся бы целиком.
    """
    series = record.get("series") or {}
    profile_id = int(series.get("qualityProfileId") or 0)
    series_id = int(record.get("seriesId") or series.get("id") or 0)
    if not profile_id or not files:
        return None, []
    try:
        profile = client.quality_profile(profile_id) or {}
    except Exception:
        log.warning("sonarr quality profile %s unavailable", profile_id, exc_info=True)
        return None, []
    allowed, ranks = _profile_quality(profile)
    if not allowed:
        return None, []

    existing: dict[int, tuple[str, int]] = {}
    if series_id:
        try:
            episodes = client.episodes(series_id, include_files=True)
        except Exception:
            log.warning("sonarr episodes for %s failed", series_id, exc_info=True)
            episodes = []
        for episode in episodes:
            episode_id = int(episode.get("id") or 0)
            file = episode.get("episodeFile") or {}
            name = _quality_name(file.get("quality"))
            if episode_id and episode.get("hasFile") and name:
                existing[episode_id] = (name, ranks.get(name, -1))

    missing: list[int] = []
    kept: list[dict[str, Any]] = []
    blocked_reason: str | None = None
    for item in files:
        quality = _quality_name(item.get("quality"))
        episode_ids = [int(ep) for ep in item.get("episodeIds") or [] if ep]
        if quality and quality not in allowed:
            if episode_ids:
                missing.extend(ep for ep in episode_ids if ep not in existing)
            return f"качество {quality} не разрешено профилем", missing
        rank = ranks.get(quality, -1)
        downgrade: str | None = None
        for episode_id in episode_ids:
            if episode_id not in existing:
                continue
            old_name, old_rank = existing[episode_id]
            if rank <= old_rank:
                downgrade = (
                    f"качество {quality} не лучше уже импортированного {old_name}"
                )
                break
        if downgrade is None:
            kept.append(item)
        elif not partial:
            return downgrade, missing
        elif blocked_reason is None:
            blocked_reason = downgrade
    if partial:
        if not kept:
            return blocked_reason or "нет файлов для импорта", missing
        files[:] = kept
    return None, missing


def _skip_notice(record: dict[str, Any], reason: str) -> None:
    title = str(record.get("title") or "").strip()
    text = f"⚠️ Пропущен релиз: {reason}"
    if title:
        text += f"\n{title}"
    try:
        with session_scope() as db:
            notify.send(
                db,
                user_id=get_settings().default_user_id,
                kind="download_error",
                text=text,
                payload={
                    "media_type": "tv",
                    "series_id": int(record.get("seriesId") or 0),
                },
            )
    except Exception:
        log.warning("sonarr import skip notification failed", exc_info=True)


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
        reason, missing = _quality_guard(client, record, files)
        if reason:
            cache.set("sonarr-import", marker, 1, RETRY_AFTER)
            log.warning(
                "sonarr import skipped: %s — %s", record.get("title"), reason
            )
            record_id = int(record.get("id") or 0)
            if record_id:
                try:
                    client.remove_queue(record_id, blocklist=True)
                except Exception:
                    log.warning(
                        "sonarr queue remove failed for %s",
                        record.get("title"),
                        exc_info=True,
                    )
            _skip_notice(record, reason)
            if missing:
                try:
                    client.search_episodes(missing)
                except Exception:
                    log.warning(
                        "sonarr search after skipped import failed",
                        exc_info=True,
                    )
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
