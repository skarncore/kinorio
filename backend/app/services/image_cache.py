"""Файловый кэш картинок: байты на диске, ограничение по размеру (LRU).

Раньше постеры лежали base64 в `api_cache`: +33% к размеру и декодирование
на каждый запрос. Здесь — обычные файлы рядом с базой, без зависимостей.

Файлы лежат в одной папке (тысячи штук), поэтому поиск идёт по известным
расширениям, а не `glob()` по всему каталогу: на NAS с HDD обход каталога на
каждый постер занимал десятки миллисекунд и держал GIL. Чистка по лимиту
запускается в фоне и только когда суммарный размер действительно выше лимита.
"""

from __future__ import annotations

import hashlib
import logging
import os
import threading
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
_EXT_TYPE = {
    "jpg": "image/jpeg",
    "png": "image/png",
    "webp": "image/webp",
    "gif": "image/gif",
    "svg": "image/svg+xml",
    "avif": "image/avif",
    "bin": "application/octet-stream",
}
_EXTENSIONS = ("jpg", "png", "webp", "gif", "svg", "avif", "bin")
_puts_since_prune = 0

_state_lock = threading.Lock()
_total_bytes: int | None = None
_prune_running = False


def _root() -> Path:
    # рядом с SQLite-файлом, а с Postgres — общий DATA_DIR (том /data),
    # иначе постеры уходили бы в /tmp контейнера и терялись при рестарте
    return data_root() / "images"


def _digest(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def _path(key: str, content_type: str | None = None) -> Path:
    ext = _TYPE_EXT.get((content_type or "").split(";")[0].strip().lower(), "bin")
    return _root() / f"{_digest(key)}.{ext}"


def _clean_type(content_type: str) -> str:
    value = (content_type or "").split(";")[0].strip().lower()
    return value if value in _TYPE_EXT else "application/octet-stream"


def etag(key: str) -> str:
    return f'"{_digest(key)[:32]}"'


def _candidates(key: str) -> list[tuple[Path, str]]:
    root = _root()
    digest = _digest(key)
    return [
        (root / f"{digest}.{ext}", _EXT_TYPE.get(ext, "application/octet-stream"))
        for ext in _EXTENSIONS
    ]


def load(key: str) -> tuple[bytes, str] | None:
    for candidate, content_type in _candidates(key):
        try:
            if not candidate.is_file():
                continue
            data = candidate.read_bytes()
        except OSError:
            continue
        return data, content_type
    return None


def store(key: str, data: bytes, content_type: str) -> None:
    global _puts_since_prune, _total_bytes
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
    with _state_lock:
        if _total_bytes is not None:
            _total_bytes += len(data)
        _puts_since_prune += 1
        check = _puts_since_prune >= PRUNE_EVERY
        if check:
            _puts_since_prune = 0
    if check:
        _maybe_prune_async()


def _maybe_prune_async() -> None:
    """Запустить чистку в фоне, если размер мог превысить лимит.

    Пока размер неизвестен (первый запуск процесса), один раз сканируем
    каталог в фоне; потом оценка обновляется на каждой записи, поэтому
    обычные записи не трогают диск чтением всего каталога.
    """
    global _prune_running
    with _state_lock:
        if _prune_running:
            return
        if _total_bytes is not None and _total_bytes <= MAX_BYTES:
            return
        _prune_running = True

    def run() -> None:
        global _prune_running
        try:
            prune()
        except Exception:  # pragma: no cover - кэш не важнее ответа
            log.exception("image cache prune failed")
        finally:
            with _state_lock:
                _prune_running = False

    threading.Thread(target=run, name="image-prune", daemon=True).start()


def is_fresh(key: str, max_age: float) -> bool:
    for candidate, _content_type in _candidates(key):
        try:
            if not candidate.is_file():
                continue
            return time.time() - candidate.stat().st_mtime <= max_age
        except OSError:
            continue
    return False


def prune() -> int:
    """Удаляет самые старые файлы, пока размер не станет PRUNE_TO от лимита."""
    global _total_bytes
    root = _root()
    if not root.exists():
        with _state_lock:
            _total_bytes = 0
        return 0
    files: list[tuple[float, int, Path]] = []
    total = 0
    try:
        with os.scandir(root) as entries:
            for entry in entries:
                if not entry.is_file() or entry.name.endswith(".tmp"):
                    continue
                try:
                    stat = entry.stat()
                except OSError:
                    continue
                files.append((stat.st_mtime, stat.st_size, Path(entry.path)))
                total += stat.st_size
    except OSError:
        with _state_lock:
            _total_bytes = None
        return 0
    if total <= MAX_BYTES:
        with _state_lock:
            _total_bytes = total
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
    with _state_lock:
        _total_bytes = total
    if removed:
        log.info("image cache pruned: %s files, %.0f MB left", removed, total / 1e6)
    return removed
