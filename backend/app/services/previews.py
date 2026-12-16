"""Очередь превью-клипов и отдача готовых файлов (D-108).

Планировщик (обычный worker) ночью обходит медиатеку Jellyfin, получает
через API пути файлов и метаданные (главы/MediaSegments) и кладёт задания в
`title_previews`. Отдельный preview-контейнер с ffmpeg читает медиатеку как
`/media:ro`, нарезает клип и пишет его в общий `/data/previews`.

API/web доступа к медиатеке не имеют: они читают только готовые клипы из
`/data/previews` и отдают их по `preview_url`. Наружу медиа не отдаёт сам
preview-процесс.
"""

from __future__ import annotations

import hashlib
import json
import logging
from pathlib import Path
from typing import Any
from urllib.parse import quote

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import data_root, get_settings
from ..models import TitlePreview
from ..utils import utcnow

log = logging.getLogger(__name__)

READY_STATUS = "ready"


def previews_dir() -> Path:
    settings = get_settings()
    if settings.preview_dir:
        return Path(settings.preview_dir)
    return data_root() / "previews"


def clip_file_name(media_type: str, tmdb_id: int) -> str:
    return f"{media_type}-{int(tmdb_id)}.mp4"


def parse_path_map(raw: str | None = None) -> list[tuple[str, str]]:
    """Пары «путь Jellyfin : путь в контейнере» из `preview_path_map`."""
    text = get_settings().preview_path_map if raw is None else raw
    pairs: list[tuple[str, str]] = []
    for part in (text or "").split(","):
        part = part.strip()
        if not part or ":" not in part:
            continue
        source, _, target = part.partition(":")
        source = source.strip().rstrip("/")
        target = target.strip().rstrip("/")
        if source and target:
            pairs.append((source, target))
    return pairs


def map_jellyfin_path(
    path: str, raw_map: str | None = None, local_root: str = ""
) -> str:
    """Перевести путь Jellyfin в путь внутри preview-контейнера.

    Если путь не совпал ни с одним префиксом, возвращается как есть (и ещё
    проверяется, лежит ли он под local_root).
    """
    if not path:
        return path
    for source, target in parse_path_map(raw_map):
        if path == source:
            return target or "/"
        prefix = source + "/"
        if path.startswith(prefix):
            suffix = path[len(prefix):]
            return f"{target}/{suffix}" if target else f"/{suffix}"
    return path


def local_media_path(jellyfin_path: str) -> str:
    """Путь внутри preview-контейнера с проверкой, что он под /media.

    Манифест приходит из Jellyfin; даже доверенному источнику не даём
    читать файлы вне смонтированной медиатеки (например, /app или /data).
    """
    mapped = map_jellyfin_path(jellyfin_path)
    if not mapped or not mapped.startswith("/"):
        raise ValueError("недопустимый путь исходника")
    resolved = Path(mapped).resolve()
    roots = [target for _, target in parse_path_map()] or ["/media"]
    for root in roots:
        root_path = Path(root).resolve()
        if resolved == root_path or resolved.is_relative_to(root_path):
            return str(resolved)
    raise ValueError("путь исходника вне медиатеки")


def preview_url(media_type: str, tmdb_id: int) -> str:
    return f"/api/previews/{quote(str(media_type))}/{int(tmdb_id)}"


def ready_url(db: Session, tmdb_id: int, media_type: str) -> str | None:
    """URL готового клипа; None, если превью выключены или клипа ещё нет."""
    if not get_settings().preview_enabled:
        return None
    row = db.scalar(
        select(TitlePreview).where(
            TitlePreview.tmdb_id == int(tmdb_id),
            TitlePreview.media_type == media_type,
            TitlePreview.status == READY_STATUS,
        )
    )
    if row is None or not row.file_name:
        return None
    target = previews_dir() / row.file_name
    try:
        if not target.is_file() or target.stat().st_size <= 0:
            return None
    except OSError:
        return None
    return preview_url(media_type, tmdb_id)


def source_key(manifest: dict[str, Any]) -> str:
    """Стабильный хэш манифеста: изменились файлы/метаданные — пересобрать."""
    payload = json.dumps(manifest, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _build_manifest(media_type: str, info: dict[str, Any]) -> dict[str, Any] | None:
    from .jellyfin import jellyfin

    item_id = str(info.get("item_id") or "")
    if not item_id:
        return None
    client = jellyfin()
    if media_type == "tv":
        sources = client.preview_series_sources(item_id, limit=3)
    else:
        source = client.preview_movie_source(item_id)
        sources = [source] if source else []
    if not sources:
        return None
    return {
        "tmdb_id": int(info.get("tmdb_id") or 0),
        "media_type": media_type,
        "title": info.get("title") or info.get("name"),
        "sources": sources,
    }


def _remove_row_file(row: TitlePreview) -> None:
    if not row.file_name:
        return
    target = previews_dir() / row.file_name
    try:
        if target.is_file():
            target.unlink()
    except OSError:
        log.warning("preview: не удалось удалить файл %s", target, exc_info=True)


def plan_library(db: Session, limit: int | None = None) -> dict[str, int]:
    """Сверить медиатеку Jellyfin с очередью превью.

    Возвращает счётчики: added / updated / unchanged / removed. Уже готовые
    клипы с тем же манифестом не трогаем; изменился исходник — снова pending.
    """
    from .jellyfin import jellyfin

    try:
        snapshot = jellyfin().library()
    except Exception:
        log.warning("preview plan: jellyfin library failed", exc_info=True)
        return {"added": 0, "updated": 0, "unchanged": 0, "removed": 0}

    existing = {
        (row.tmdb_id, row.media_type): row
        for row in db.scalars(select(TitlePreview)).all()
    }
    seen: set[tuple[int, str]] = set()
    stats = {"added": 0, "updated": 0, "unchanged": 0, "removed": 0}
    now = utcnow()

    items = list(snapshot.items())
    if limit is not None:
        items = items[: max(0, int(limit))]
    for tmdb_id, info in items:
        media_type = "tv" if str(info.get("type")) == "Series" else "movie"
        key = (int(tmdb_id), media_type)
        manifest = _build_manifest(media_type, info)
        if manifest is None:
            continue
        seen.add(key)
        digest = source_key(manifest)
        row = existing.get(key)
        if row is None:
            row = TitlePreview(
                tmdb_id=key[0],
                media_type=media_type,
                status="pending",
                source_key=digest,
                manifest_json=manifest,
            )
            db.add(row)
            existing[key] = row
            stats["added"] += 1
            continue
        changed = row.source_key != digest or row.manifest_json != manifest
        # ночной проход даёт упавшим заданиям новый шанс (например, файл
        # ещё копировался при первой попытке)
        stale_failure = row.status == "failed"
        if changed:
            row.source_key = digest
            row.manifest_json = manifest
            row.status = "pending"
            row.attempts = 0
            row.error = None
            row.fingerprint = None
            row.updated_at = now
            stats["updated"] += 1
        elif stale_failure:
            row.status = "pending"
            row.attempts = 0
            row.error = None
            row.updated_at = now
            stats["updated"] += 1
        elif row.status == "evicted":
            # вытесненный по лимиту клип сам не возвращаем: иначе ночная
            # сборка будет бесконечно гонять его туда-обратно
            stats["unchanged"] += 1
        else:
            stats["unchanged"] += 1

    # тайтлы, пропавшие из медиатеки: удаляем клип и строку
    if limit is None:
        for key, row in list(existing.items()):
            if key in seen:
                continue
            _remove_row_file(row)
            db.delete(row)
            stats["removed"] += 1

    db.commit()
    log.info(
        "preview plan: +%s ~%s =%s -%s",
        stats["added"],
        stats["updated"],
        stats["unchanged"],
        stats["removed"],
    )
    return stats


def clear_all(db: Session) -> dict[str, int]:
    """Удалить все файлы превью и записи очереди (кнопка «Удалить все превью»)."""
    directory = previews_dir()
    removed_files = 0
    if directory.is_dir():
        for path in directory.iterdir():
            try:
                if not path.is_file():
                    continue
                path.unlink()
                removed_files += 1
            except OSError:
                log.warning("preview: не удалось удалить файл %s", path, exc_info=True)
    rows = db.scalars(select(TitlePreview)).all()
    for row in rows:
        db.delete(row)
    db.commit()
    if removed_files or rows:
        log.info(
            "preview clear: removed %s files, %s rows", removed_files, len(rows)
        )
    return {"files": removed_files, "rows": len(rows)}


def cleanup_orphans(db: Session) -> int:
    """Удалить файлы в previews, на которые не ссылается ни одна строка."""
    directory = previews_dir()
    if not directory.is_dir():
        return 0
    referenced = {
        row.file_name
        for row in db.scalars(
            select(TitlePreview).where(TitlePreview.file_name.is_not(None))
        ).all()
        if row.file_name
    }
    removed = 0
    for path in directory.iterdir():
        if not path.is_file():
            continue
        # временные файлы незавершённых нарезок тоже убираем
        if path.name in referenced:
            continue
        try:
            path.unlink()
            removed += 1
        except OSError:
            pass
    return removed
