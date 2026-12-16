"""Сторож файлов Radarr: убирает подделки, которые прошли по названию.

Трекеры врут в названии: «BDRip 1080p» на 2,3 ГБ оказывается XviD 720×304.
Сторож очереди такую раздачу пропускает — Radarr объявил её 1080p, а профиль
4K разрешает 1080p запасным качеством. Настоящее качество видно только после
импорта: если оно ниже минимального качества профиля (например 480p при
профиле от 1080p), файл точно не тот.

Тогда снимаем релиз в блоклист, удаляем файл, оставляя фильм в Radarr, и
подбираем другой релиз тем же отбором, что авто-поиск (с проверкой размера
и разрешения).
"""

from __future__ import annotations

import logging
import threading
from typing import Any

from sqlalchemy import select

from ..cache import cache, make_key
from ..config import get_settings
from ..db import session_scope
from ..models import MediaRequest, Title
from ..quality import quality_resolution
from . import notify
from .queue_guard import _min_resolution, _ru_original
from .queue_import import _allowed_qualities
from .radarr import radarr

log = logging.getLogger(__name__)

# Об одном и том же фильме напоминаем и действуем не чаще раза в 6 часов:
# после удаления Radarr мог снова взять ту же раздачу, второй раз не воюем.
GUARD_TTL = 6 * 3600
# За проход удаляем не больше трёх: поиск релиза по каждому фильму идёт в
# индексаторы, а десяток параллельных поисков — лишняя нагрузка и риск
# блокировки (AGENTS: пакетные обходы индексаторов не приветствуются).
MAX_PER_PASS = 3


def _open_requests() -> dict[int, MediaRequest]:
    """tmdb_id → последняя открытая заявка в Radarr."""
    with session_scope() as db:
        rows = db.execute(
            select(MediaRequest, Title)
            .join(Title, Title.id == MediaRequest.title_id)
            .where(
                MediaRequest.target == "radarr",
                MediaRequest.status.in_(
                    ("requested", "searching", "downloading", "upgrading", "available")
                ),
            )
            .order_by(MediaRequest.created_at.desc())
        ).all()
    result: dict[int, MediaRequest] = {}
    for request, title in rows:
        result.setdefault(int(title.tmdb_id), request)
    return result


def _recover(client: Any, movie_id: int, label: str, allowed: set[str], tmdb_id: int) -> None:
    from . import auto_search

    try:
        auto_search._grab_best(
            client,
            movie_id,
            False,
            label,
            require_russian=not _ru_original(tmdb_id),
            min_resolution=_min_resolution(allowed),
        )
    except Exception:
        log.warning("file guard: подбор релиза не удался для %s", label, exc_info=True)


def run(*, arr: Any | None = None) -> int:
    """Удалить файлы ниже профиля у открытых заявок. Возвращает число."""
    client = arr or radarr()
    if not client.enabled:
        return 0
    try:
        movies = client.movies()
    except Exception:
        log.warning("file guard: список фильмов Radarr недоступен", exc_info=True)
        return 0
    requests = _open_requests()
    if not requests:
        return 0

    removed = 0
    for movie in movies:
        if removed >= MAX_PER_PASS:
            break
        tmdb_id = int(movie.get("tmdbId") or 0)
        request = requests.get(tmdb_id)
        if request is None or not movie.get("hasFile"):
            continue
        # Трогаем только заявки, у которых файл уже признан ниже запрошенного:
        # «available» может быть старой записью, которую ещё не пересчитали.
        if request.status != "upgrading":
            continue
        movie_file = movie.get("movieFile") or {}
        quality = ((movie_file.get("quality") or {}).get("quality") or {}).get("name")
        resolution = quality_resolution(quality)
        profile_id = int(movie.get("qualityProfileId") or 0)
        if not resolution or not profile_id:
            continue
        try:
            allowed = _allowed_qualities(client, profile_id)
        except Exception:
            log.warning("file guard: профиль %s недоступен", profile_id, exc_info=True)
            continue
        min_resolution = _min_resolution(allowed)
        if resolution >= min_resolution:
            continue

        movie_id = int(movie.get("id") or 0)
        key = make_key("file-guard", "movie", movie_id, quality)
        if cache.contains(key):
            continue
        label = str(movie.get("title") or movie_id)
        try:
            event = client.grabbed_history(movie_id)
            if event and event.get("id"):
                client.mark_history_failed(int(event["id"]))
        except Exception:
            log.warning(
                "file guard: не удалось отправить в блоклист %s", label, exc_info=True
            )
        file_id = int(movie_file.get("id") or 0)
        if not file_id:
            continue
        try:
            client.delete_movie_file(file_id)
        except Exception:
            log.warning("file guard: не удалось удалить файл %s", label, exc_info=True)
            continue
        cache.set("file-guard", key, 1, GUARD_TTL)
        removed += 1
        log.warning(
            "file guard: удалил %s — файл %s ниже профиля (профиль от %sp)",
            label,
            quality,
            min_resolution,
        )
        try:
            with session_scope() as db:
                notify.send(
                    db,
                    user_id=get_settings().default_user_id,
                    kind="download_error",
                    text=(
                        f"⚠️ Файл ниже профиля: {quality} — убрал подделку "
                        "и ищу другой релиз"
                    ),
                    payload={"movie_id": movie_id},
                )
        except Exception:
            log.warning("file guard: уведомление не отправлено", exc_info=True)
        threading.Thread(
            target=_recover,
            args=(client, movie_id, label, allowed, tmdb_id),
            name="file-guard-recover",
            daemon=True,
        ).start()
    return removed
