"""Preview-процесс (D-108): нарезает клипы из очереди `title_previews`.

Это отдельный контейнер/образ с ffmpeg. Он единственный видит медиатеку
(`/media:ro`) и общий том `/data`; API/web медиа недоступны. Процесс только
нарезает/конвертирует и пишет файлы в `/data/previews` — наружу он ничего не
отдаёт.

Очередь наполняет ночной планировщик обычного worker (`previews.plan_library`).
Preview-процесс опрашивает `pending`, проверяет отпечаток исходников (если
файл подменили — пересоберёт), чистит осиротевшие клипы и соблюдает лимит
хранения.
"""

from __future__ import annotations

import hashlib
import logging
import os
import shutil
import subprocess
import time
from datetime import datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import get_settings
from .db import SessionLocal, init_db
from .models import TitlePreview
from .services import previews
from .services.preview_render import render_preview
from .services.preview_select import (
    analyze_zone,
    probe_media,
    select_segments,
)
from .utils import utcnow

log = logging.getLogger(__name__)

_FFMPEG = "ffmpeg"
_FFPROBE = "ffprobe"


def parse_cpu_affinity(value: str | None) -> set[int]:
    """Разобрать список ядер CPU: "6,7" или "6-7"."""
    cpus: set[int] = set()
    for part in (value or "").split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            start_text, _, end_text = part.partition("-")
            try:
                start, end = int(start_text), int(end_text)
            except ValueError as exc:
                raise ValueError(f"некорректный диапазон ядер: {part}") from exc
            if start < 0 or end < start:
                raise ValueError(f"некорректный диапазон ядер: {part}")
            cpus.update(range(start, end + 1))
        else:
            try:
                cpu = int(part)
            except ValueError as exc:
                raise ValueError(f"некорректный номер ядра: {part}") from exc
            if cpu < 0:
                raise ValueError(f"некорректный номер ядра: {part}")
            cpus.add(cpu)
    return cpus


def apply_process_limits(settings=None) -> dict[str, object]:
    """Понизить приоритет preview-воркера, чтобы Jellyfin получал ресурсы первым.

    nice и класс I/O наследуются дочерними ffmpeg; affinity ограничивает
    набор ядер, если задан PREVIEW_CPU_AFFINITY. Ошибки не роняют воркер.
    """
    settings = settings or get_settings()
    applied: dict[str, object] = {}
    target_nice = max(
        -20, min(19, int(getattr(settings, "preview_nice", 19) or 0))
    )
    try:
        current = os.nice(0)
        if target_nice > current:
            os.nice(target_nice - current)
        applied["nice"] = os.nice(0)
    except OSError:
        log.warning("preview: не удалось выставить nice=%s", target_nice, exc_info=True)
    if getattr(settings, "preview_io_idle", True):
        ionice = shutil.which("ionice")
        if ionice:
            try:
                subprocess.run(
                    [ionice, "-c", "3", "-p", str(os.getpid())],
                    check=False,
                    capture_output=True,
                    timeout=5,
                )
                applied["ionice"] = "idle"
            except (OSError, subprocess.TimeoutExpired):
                log.warning("preview: не удалось выставить ionice idle", exc_info=True)
        else:
            log.warning("preview: ionice не найден, приоритет I/O не изменён")
    raw_affinity = str(getattr(settings, "preview_cpu_affinity", "") or "").strip()
    if raw_affinity:
        try:
            cpus = parse_cpu_affinity(raw_affinity)
            if cpus:
                if hasattr(os, "sched_setaffinity"):
                    os.sched_setaffinity(0, cpus)
                    actual = (
                        sorted(os.sched_getaffinity(0))
                        if hasattr(os, "sched_getaffinity")
                        else sorted(cpus)
                    )
                    applied["cpu_affinity"] = actual
                else:
                    log.warning("preview: sched_setaffinity недоступен")
        except (OSError, ValueError):
            log.warning(
                "preview: не удалось применить PREVIEW_CPU_AFFINITY=%s",
                raw_affinity,
                exc_info=True,
            )
    log.info(
        "preview worker limits: %s",
        list(applied.items()) if applied else "unchanged",
    )
    return applied


def mapped_sources(row: TitlePreview) -> list[dict]:
    """Скопировать источники манифеста, подставив путь в контейнере."""
    manifest = row.manifest_json or {}
    result: list[dict] = []
    for source in manifest.get("sources") or []:
        item = dict(source)
        item["local_path"] = previews.local_media_path(str(source.get("path") or ""))
        result.append(item)
    return result


def sources_fingerprint(sources: list[dict]) -> str:
    """Отпечаток реальных файлов: путь + размер + mtime."""
    parts: list[str] = []
    for source in sources:
        path = Path(str(source.get("local_path") or ""))
        if not path.is_file():
            raise FileNotFoundError(f"исходник не найден: {path}")
        stat = path.stat()
        parts.append(f"{path}:{stat.st_size}:{stat.st_mtime_ns}")
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()


def claim_next(db: Session) -> TitlePreview | None:
    if not getattr(get_settings(), "preview_enabled", True):
        return None
    row = db.scalar(
        select(TitlePreview)
        .where(TitlePreview.status == "pending")
        .order_by(TitlePreview.updated_at.asc(), TitlePreview.created_at.asc())
        .limit(1)
    )
    if row is None:
        return None
    row.status = "processing"
    row.updated_at = utcnow()
    db.commit()
    return row


def process_job(db: Session, row: TitlePreview) -> TitlePreview:
    """Нарезать клип для одного задания. Исключения обрабатывает вызывающий."""
    settings = get_settings()
    manifest = row.manifest_json or {}
    media_type = str(row.media_type or manifest.get("media_type") or "movie")
    sources = mapped_sources(row)
    if not sources:
        raise ValueError("в манифесте нет источников")
    fingerprint = sources_fingerprint(sources)
    output_name = previews.clip_file_name(media_type, row.tmdb_id)
    target = previews.previews_dir() / output_name
    target.parent.mkdir(parents=True, exist_ok=True)

    if (
        row.fingerprint == fingerprint
        and row.file_name == output_name
        and target.is_file()
        and target.stat().st_size > 0
    ):
        row.status = "ready"
        row.attempts = 0
        row.error = None
        row.updated_at = utcnow()
        db.commit()
        return row

    selected = select_segments(
        sources,
        media_type=media_type,
        probe_fn=lambda path: probe_media(path, ffprobe_bin=_FFPROBE),
        analyze_fn=lambda path, start, duration, has_audio: analyze_zone(
            path, start, duration, has_audio, ffmpeg_bin=_FFMPEG
        ),
    )
    if not selected:
        raise ValueError("не нашлось подходящих отрезков")
    duration = render_preview(
        selected,
        sources,
        target,
        crf=settings.preview_crf,
        preset=settings.preview_preset,
        ffmpeg_bin=_FFMPEG,
        threads=getattr(settings, "preview_threads", 2),
    )
    row.status = "ready"
    row.fingerprint = fingerprint
    row.file_name = output_name
    row.duration = duration
    row.segments_count = len(selected)
    row.attempts = 0
    row.error = None
    row.updated_at = utcnow()
    db.commit()
    log.info(
        "preview ready: %s/%s, %s сегм., %.1f c",
        media_type,
        row.tmdb_id,
        len(selected),
        duration,
    )
    return row


def run_once(db: Session) -> bool:
    """Взять одно задание из очереди и выполнить. False — очередь пуста."""
    row = claim_next(db)
    if row is None:
        return False
    row_id = row.id
    try:
        process_job(db, row)
    except Exception as exc:  # noqa: BLE001 — одно задание не должно ронять цикл
        log.warning("preview job %s failed: %s", row_id, exc)
        db.rollback()
        fresh = db.get(TitlePreview, row_id)
        if fresh is not None:
            attempts = int(fresh.attempts or 0) + 1
            fresh.attempts = attempts
            fresh.error = str(exc)[:500]
            limit = max(1, int(get_settings().preview_max_attempts))
            fresh.status = "pending" if attempts < limit else "failed"
            fresh.updated_at = utcnow()
            db.commit()
    return True


def revalidate_ready(db: Session) -> int:
    """Пересобрать готовые клипы, у которых изменился/пропал исходник."""
    changed = 0
    rows = db.scalars(
        select(TitlePreview).where(TitlePreview.status == "ready")
    ).all()
    for row in rows:
        try:
            fingerprint = sources_fingerprint(mapped_sources(row))
        except FileNotFoundError:
            fingerprint = None
        if fingerprint is not None and fingerprint == row.fingerprint:
            continue
        row.status = "pending"
        row.attempts = 0
        row.fingerprint = None
        row.error = None
        row.updated_at = utcnow()
        changed += 1
    if changed:
        db.commit()
        log.info("preview revalidate: %s clips queued again", changed)
    return changed


def enforce_storage_limit(db: Session) -> int:
    """Удалить самые старые готовые клипы, если превышен лимит хранения."""
    limit_mb = int(get_settings().preview_max_total_mb or 0)
    if limit_mb <= 0:
        return 0
    limit_bytes = limit_mb * 1024 * 1024
    rows = db.scalars(
        select(TitlePreview)
        .where(TitlePreview.status == "ready", TitlePreview.file_name.is_not(None))
        .order_by(TitlePreview.updated_at.asc())
    ).all()
    sizes: list[tuple[TitlePreview, Path, int]] = []
    total = 0
    for row in rows:
        path = previews.previews_dir() / str(row.file_name)
        try:
            size = path.stat().st_size if path.is_file() else 0
        except OSError:
            size = 0
        sizes.append((row, path, size))
        total += size
    removed = 0
    for row, path, size in sizes:
        if total <= limit_bytes:
            break
        try:
            if path.is_file():
                path.unlink()
        except OSError:
            continue
        total -= size
        row.status = "evicted"
        row.file_name = None
        row.error = "удалён по лимиту хранения превью"
        row.updated_at = utcnow()
        removed += 1
    if removed:
        db.commit()
        log.info("preview cleanup: evicted %s clips", removed)
    return removed


def reset_stale_processing(db: Session) -> int:
    """Вернуть в очередь задания, зависшие в processing после рестарта.

    Контейнер могли пересоздать/убить посреди кодирования — без этого
    строка навсегда оставалась в processing и клип не пересобирался.
    """
    rows = db.scalars(
        select(TitlePreview).where(TitlePreview.status == "processing")
    ).all()
    for row in rows:
        row.status = "pending"
        row.updated_at = utcnow()
    if rows:
        db.commit()
        log.info("preview worker: reset %s stale processing jobs", len(rows))
    return len(rows)


def maintenance(db: Session) -> None:
    """Проверить исходники, лимит хранения и осиротевшие файлы."""
    try:
        revalidate_ready(db)
    except Exception:
        log.warning("preview revalidate failed", exc_info=True)
        db.rollback()
    try:
        enforce_storage_limit(db)
    except Exception:
        log.warning("preview storage limit failed", exc_info=True)
        db.rollback()
    try:
        removed = previews.cleanup_orphans(db)
        if removed:
            log.info("preview cleanup: removed %s orphan files", removed)
    except Exception:
        log.warning("preview orphan cleanup failed", exc_info=True)


def run_worker_forever() -> None:  # pragma: no cover - цикл контейнера
    settings = get_settings()
    apply_process_limits(settings)
    init_db()
    try:
        from .runtime_settings import load_overrides

        load_overrides()
    except Exception:
        log.warning("failed to load runtime settings", exc_info=True)
    log.info("preview worker started at %s", datetime.utcnow().isoformat())
    with SessionLocal() as db:
        reset_stale_processing(db)
        maintenance(db)
    rescan_seconds = max(60, int(settings.preview_rescan_minutes) * 60)
    last_scan = time.monotonic()
    last_reload = time.monotonic()
    poll = max(1, int(settings.preview_poll_seconds))
    while True:
        if time.monotonic() - last_reload >= 30:
            try:
                from .runtime_settings import load_overrides

                load_overrides()
            except Exception:
                log.warning("failed to reload runtime settings", exc_info=True)
            last_reload = time.monotonic()
        worked = False
        try:
            with SessionLocal() as db:
                worked = run_once(db)
                if worked:
                    enforce_storage_limit(db)
        except Exception:
            log.warning("preview loop failed", exc_info=True)
        if time.monotonic() - last_scan >= rescan_seconds and not worked:
            with SessionLocal() as db:
                maintenance(db)
            last_scan = time.monotonic()
        if not worked:
            time.sleep(poll)


if __name__ == "__main__":  # pragma: no cover - entrypoint контейнера
    from .logging_utils import install_file_logging, install_log_redaction

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    install_log_redaction()
    install_file_logging("preview")
    run_worker_forever()
