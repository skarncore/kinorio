"""Версия CinePick Server/Web.

SemVer: MAJOR.MINOR.PATCH. Источники по приоритету:

1. ``CINEPICK_VERSION`` — для контейнеров без файла VERSION;
2. ``/app/VERSION`` — bind-mount или копия в образе;
3. ``VERSION`` в корне репозитория — локальная разработка.

Android TV версионируется отдельно в ``android/cinepick-tv/version``.
"""

from __future__ import annotations

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
VERSION_FILE = PROJECT_ROOT / "VERSION"
CONTAINER_VERSION_FILE = Path("/app/VERSION")


def _read(path: Path) -> str | None:
    try:
        value = path.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return value or None


def read_version(path: Path | None = None) -> str:
    if path is not None:
        return _read(path) or "0.0.0"
    env = os.environ.get("CINEPICK_VERSION", "").strip()
    if env:
        return env
    for candidate in (CONTAINER_VERSION_FILE, VERSION_FILE):
        value = _read(candidate)
        if value:
            return value
    return "0.0.0"


__version__ = read_version()
