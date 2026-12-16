"""Файловый кэш картинок: байты на диске, ограничение по размеру (LRU).

Раньше постеры лежали base64 в `api_cache`: +33% к размеру и декодирование
на каждый запрос. Здесь — обычные файлы рядом с базой, без зависимостей.
"""

from __future__ import annotations

import hashlib
import logging
import os
import time
from pathlib import Path

from ..config import data_root

log = logging.getLogger(__name__)

MAX_BYTES = 512 * 1024 * 1024
PRUNE_TO = 0.8
PRUNE_EVERY = 25

_TYPE_EXT = {
    "image/jpeg": "jpg",
    "image/jpg": "jpg",
    "image/png": "png",
    "image/webp": "webp",
    "image/gif": "gif",
    "image/svg+xml": "svg",
    "image/avif": "avif",
}
_EXT_TYPE = {value: key for key, value in _TYPE_EXT.items()}
_puts_since_prune = 0


def _root() -> Path:
    # рядом с SQLite-файлом, а с Postgres — общий DATA_DIR (том /data),
    # иначе постеры уходили бы в /tmp контейнера и терялись при рестарте
    return data_root() / "images"


def _path(key: str, content_type: str | None = None) -> Path:
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
    ext = _TYPE_EXT.get((content_type or "").split(";")[0].strip().lower(), "bin")
    return _root() / f"{digest}.{ext}"


def _clean_type(content_type: str) -> str:
    value = (content_type or "").split(";")[0].strip().lower()
    return value if value in _TYPE_EXT else "application/octet-stream"


def etag(key: str) -> str:
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:32]
    return f'"{digest}"'


def load(key: str) -> tuple[bytes, str] | None:
    root = _root()
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
    for candidate in root.glob(f"{digest}.*"):
        try:
            data = candidate.read_bytes()
        except OSError:
            continue
        ext = candidate.suffix.lstrip(".")
        return data, _EXT_TYPE.get(ext, "application/octet-stream")
    return None


def store(key: str, data: bytes, content_type: str) -> None:
    global _puts_since_prune
    if not data:
        return
    content_type = _clean_type(content_type)
    path = _path(key, content_type)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_bytes(data)
        os.replace(tmp, path)
    except OSError as exc:  # кэш не важнее ответа
        log.warning("image cache write failed: %s", exc)
        return
    _puts_since_prune += 1
    if _puts_since_prune >= PRUNE_EVERY:
        _puts_since_prune = 0
        prune()


def is_fresh(key: str, max_age: float) -> bool:
    root = _root()
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
    for candidate in root.glob(f"{digest}.*"):
        try:
            return time.time() - candidate.stat().st_mtime <= max_age
        except OSError:
            continue
    return False


def prune() -> int:
    """Удаляет самые старые файлы, пока размер не станет PRUNE_TO от лимита."""
    root = _root()
    if not root.exists():
        return 0
    files: list[tuple[float, int, Path]] = []
    total = 0
    try:
        for entry in root.iterdir():
            if not entry.is_file() or entry.suffix == ".tmp":
                continue
            try:
                stat = entry.stat()
            except OSError:
                continue
            files.append((stat.st_mtime, stat.st_size, entry))
            total += stat.st_size
    except OSError:
        return 0
    if total <= MAX_BYTES:
        return 0
    limit = int(MAX_BYTES * PRUNE_TO)
    removed = 0
    for _, size, path in sorted(files):
        if total <= limit:
            break
        try:
            path.unlink()
            total -= size
            removed += 1
        except OSError:
            continue
    if removed:
        log.info("image cache pruned: %s files, %.0f MB left", removed, total / 1e6)
    return removed
