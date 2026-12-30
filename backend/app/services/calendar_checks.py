from __future__ import annotations

import fcntl
import logging
import random
import threading
import time
from pathlib import Path
from datetime import date, timedelta, timezone
from datetime import datetime

from ..cache import cache, make_key
from ..config import get_settings, data_root
from . import library
from .jellyfin import library_item
from .release_checks import DEFAULT_PROFILE, cached_check, check_title

log = logging.getLogger(__name__)

# Пауза между запросами к индексаторам: календарь обходим медленно,
# чтобы не злить трекеры и не получать бан.
MIN_DELAY_SECONDS = 30.0
MAX_DELAY_SECONDS = 45.0

# Проверяем то, что уже должно было выйти, и премьеры ближайшего месяца.
CHECK_HORIZON_DAYS = 30

STATE_KEY = make_key("prowlarr", "release-check-state")
STATE_TTL = 30 * 86400

_state_lock = threading.Lock()
_running = False
# проход может запускать и api, и воркер: флаг в памяти их не различает,
# поэтому дополнительно держим файловую блокировку рядом с базой
PASS_TIMEOUT = timedelta(hours=3)


def _lock_path() -> Path:
    # файловая блокировка должна быть общей для api и worker: рядом с
    # SQLite-файлом или в общем DATA_DIR, но не в /tmp контейнера
    return data_root() / "release-check.lock"


class _PassLock:
    """Неблокирующая блокировка на файле: второй проход сразу выходит."""

    def __init__(self) -> None:
        self._handle = None

    def __enter__(self) -> bool:
        path = _lock_path()
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            self._handle = open(path, "w")
            fcntl.flock(self._handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            self._close()
            return False

    def __exit__(self, *exc_info) -> None:
        if self._handle is not None:
            try:
                fcntl.flock(self._handle, fcntl.LOCK_UN)
            except OSError:
                pass
        self._close()

    def _close(self) -> None:
        if self._handle is not None:
            try:
                self._handle.close()
            except OSError:
                pass
            self._handle = None


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _raw_state() -> dict[str, object]:
    cached = cache.get(STATE_KEY)
    return dict(cached) if isinstance(cached, dict) else {}


def _is_fresh_run(data: dict) -> bool:
    """Флаг running без свежего started_at — след упавшего процесса."""
    if not data.get("running"):
        return False
    started = str(data.get("started_at") or "")
    try:
        started_at = datetime.fromisoformat(started)
    except ValueError:
        return False
    if started_at.tzinfo is None:
        started_at = started_at.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc) - started_at < PASS_TIMEOUT


def state() -> dict:
    """Публичное состояние переиндексации для настроек."""
    data = _raw_state()
    return {
        "running": _is_fresh_run(data),
        "started_at": data.get("started_at"),
        "finished_at": data.get("finished_at"),
        "total": int(data.get("total") or 0),
        "done": int(data.get("done") or 0),
        "checked": int(data.get("checked") or 0),
        "current": data.get("current"),
    }


def _save_state(**values: object) -> None:
    current = _raw_state()
    current.update(values)
    if "running" in values:
        current["running"] = bool(values["running"])
    cache.set("prowlarr", STATE_KEY, current, STATE_TTL)


def run_pass(**kwargs: object) -> int:
    """Проход с защитой от параллельного запуска (воркер и кнопка)."""
    global _running
    with _PassLock() as acquired:
        if not acquired:
            log.info("release check already running in another process")
            return 0
        with _state_lock:
            if _running:
                return 0
            _running = True
        try:
            return refresh(**kwargs)
        finally:
            _running = False


def start_manual() -> bool:
    """Запускает принудительную переиндексацию в фоне."""
    global _running
    with _state_lock:
        if _running or _is_fresh_run(_raw_state()):
            return False
        _running = True
    threading.Thread(target=_run_pass, name="release-check-manual", daemon=True).start()
    return True


def _run_pass() -> None:
    global _running
    try:
        refresh()
    except Exception:
        log.exception("manual release check crashed")
    finally:
        _running = False


def _build_targets(limit: int, days: int) -> list[dict]:
    library_map = library.jellyfin().library()
    items: list[dict] = []
    seen: set[tuple[str, int]] = set()

    # Сначала главная (недельные тренды) — их пользователь видит сразу.
    for media_type in ("movie", "tv"):
        try:
            trending = library.trending_titles(media_type, limit=20)
        except Exception:
            continue
        for title in trending:
            key = (title["media_type"], int(title["tmdb_id"]))
            if key in seen:
                continue
            seen.add(key)
            items.append(
                {
                    "tmdb_id": title["tmdb_id"],
                    "media_type": title["media_type"],
                    "title": title["title"],
                    "original_title": title.get("original_title"),
                    "year": title.get("year"),
                    "release_date": title.get("release_date") or "",
                    "in_library": library_item(
                        library_map, int(title["tmdb_id"]), title["media_type"]
                    )
                    is not None,
                }
            )

    # Потом календарь релизов.
    try:
        calendar_items = library.calendar("all", days=days, limit=limit)
    except Exception:
        log.exception("calendar refresh: failed to load calendar")
        calendar_items = []
    for item in calendar_items:
        key = (item["media_type"], int(item["tmdb_id"]))
        if key in seen:
            continue
        seen.add(key)
        items.append(item)
    return items


def refresh(
    *,
    limit: int = 60,
    days: int = CHECK_HORIZON_DAYS,
    delay: tuple[float, float] = (MIN_DELAY_SECONDS, MAX_DELAY_SECONDS),
    quality_profile: str = DEFAULT_PROFILE,
    resume: bool = False,
) -> int:
    """Проход по календарю и главной: одна проверка на тайтл, пауза 30–45 с.

    Прогресс и список сохраняются в кэше: после падения или перезапуска
    незавершённый проход продолжается с того же места.
    """
    settings = get_settings()
    if settings.is_mock or not settings.calendar_check_enabled:
        return 0

    raw = _raw_state()
    if resume:
        items = list(raw.get("items") or [])
        cursor = int(raw.get("cursor") or 0)
        checked = int(raw.get("checked") or 0)
        if not items or cursor >= len(items):
            _save_state(running=False, finished_at=_now(), current=None)
            return 0
        log.info("resuming release check from %s/%s", cursor, len(items))
    else:
        items = _build_targets(limit, days)
        if not items:
            return 0
        cursor = 0
        checked = 0
        _save_state(
            running=True,
            started_at=_now(),
            finished_at=None,
            total=len(items),
            done=0,
            checked=0,
            current=None,
            items=items,
            cursor=0,
        )

    horizon = (date.today() + timedelta(days=CHECK_HORIZON_DAYS)).isoformat()
    total = len(items)
    for index in range(cursor, total):
        item = items[index]
        media_type = item["media_type"]
        tmdb_id = int(item["tmdb_id"])
        # только ближайший месяц и без того, что уже есть в медиатеке
        if item.get("release_date", "") > horizon or item.get("in_library"):
            _save_state(done=index + 1, cursor=index + 1, checked=checked)
            continue
        if cached_check(media_type, tmdb_id):
            _save_state(done=index + 1, cursor=index + 1, checked=checked)
            continue
        # пауза перед каждым следующим запросом, а не после последнего
        if checked and delay[1] > 0:
            time.sleep(random.uniform(*delay))
        _save_state(current=item.get("title"))
        result = check_title(
            media_type=media_type,
            tmdb_id=tmdb_id,
            title=item["title"],
            original_title=item.get("original_title"),
            year=item.get("year"),
            quality_profile=quality_profile,
        )
        if result is not None:
            checked += 1
        _save_state(done=index + 1, cursor=index + 1, checked=checked, current=None)

    _save_state(
        running=False,
        finished_at=_now(),
        done=total,
        cursor=total,
        checked=checked,
        current=None,
    )
    log.info("release check finished: %s/%s checked", checked, total)
    return checked


def resume_if_needed() -> bool:
    """Продолжает незавершённый проход после перезапуска приложения."""
    global _running
    settings = get_settings()
    if settings.is_mock or not settings.calendar_check_enabled:
        return False
    raw = _raw_state()
    if not raw.get("running") or raw.get("finished_at"):
        return False
    items = raw.get("items") or []
    cursor = int(raw.get("cursor") or 0)
    if not items or cursor >= len(items):
        _save_state(running=False, finished_at=_now(), current=None)
        return False
    with _state_lock:
        if _running:
            return False
        _running = True
    log.info("release check resume scheduled from %s/%s", cursor, len(items))
    threading.Thread(target=_run_resume, name="release-check-resume", daemon=True).start()
    return True


def _run_resume() -> None:
    global _running
    try:
        refresh(resume=True)
    except Exception:
        log.exception("resumed release check crashed")
    finally:
        _running = False
