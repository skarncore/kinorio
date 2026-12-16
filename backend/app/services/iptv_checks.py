from __future__ import annotations

import logging
import random
import threading
import time
from datetime import datetime, timezone

from ..cache import cache, make_key
from ..config import get_settings
from . import iptv

log = logging.getLogger(__name__)

STATE_KEY = make_key("iptv", "check-state")
STATE_TTL = 30 * 86400
# пауза между запросами внутри одного прохода: 523 потока не должны
# выглядеть для чужих CDN как шквал запросов
MIN_DELAY = 3.0
MAX_DELAY = 6.0

_lock = threading.Lock()
_running = False


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def state() -> dict:
    cached = cache.get(STATE_KEY)
    data = cached if isinstance(cached, dict) else {}
    return {
        "running": bool(data.get("running")) and _running,
        "started_at": data.get("started_at"),
        "finished_at": data.get("finished_at"),
        "total": int(data.get("total") or 0),
        "done": int(data.get("done") or 0),
        "ok": int(data.get("ok") or 0),
        "failed": int(data.get("failed") or 0),
        "current": data.get("current"),
    }


def _save_state(**values: object) -> None:
    cached = cache.get(STATE_KEY)
    current = dict(cached) if isinstance(cached, dict) else {}
    current.update(values)
    if "running" in values:
        current["running"] = bool(values["running"])
    cache.set("iptv", STATE_KEY, current, STATE_TTL)


def run_pass(
    delay: tuple[float, float] = (MIN_DELAY, MAX_DELAY), *, claimed: bool = False
) -> int:
    """Проверка всех потоков: доступность + реальное качество."""
    global _running
    settings = get_settings()
    if settings.is_mock:
        return 0
    if not claimed:
        with _lock:
            if _running:
                return 0
            _running = True
    try:
        targets: list[tuple[str, str]] = []
        seen: set[str] = set()
        for channel, _source in iptv._all_channels(apply_checks=False):
            for stream in channel.streams or []:
                if stream.url in seen:
                    continue
                seen.add(stream.url)
                targets.append((channel.name, stream.url))
        _save_state(
            running=True,
            started_at=_now(),
            finished_at=None,
            total=len(targets),
            done=0,
            ok=0,
            failed=0,
            current=None,
        )
        ok = 0
        failed = 0
        for index, (name, url) in enumerate(targets):
            _save_state(current=name)
            probe = iptv.probe_stream(url, force=True)
            if probe.get("ok") is False:
                failed += 1
            else:
                ok += 1
            _save_state(done=index + 1, ok=ok, failed=failed)
            if index + 1 < len(targets):
                time.sleep(random.uniform(*delay))
        _save_state(
            running=False,
            finished_at=_now(),
            ok=ok,
            failed=failed,
            current=None,
        )
        log.info("iptv check finished: %s ok, %s failed of %s", ok, failed, len(targets))
        return ok
    finally:
        _running = False


def start_manual() -> bool:
    global _running
    with _lock:
        if _running:
            return False
        _running = True
    threading.Thread(target=_thread_run, name="iptv-check", daemon=True).start()
    return True


def _thread_run() -> None:
    global _running
    try:
        run_pass(claimed=True)
    except Exception:
        log.exception("iptv check crashed")
    finally:
        _running = False
