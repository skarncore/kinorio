"""Ночной поиск апгрейдов: фильмы `upgrading` и сериалы ниже запрошенного.

Файл по заявке уже есть, но ниже запрошенного: 4K-заявка с 1080p получает
`upgrading`. Авто-поиск такие заявки не трогает (он ищет `requested` и
`searching`), а Radarr/Sonarr сами апгрейды не ищут — только RSS по свежим
постам. Поэтому 4K, выложенный до импорта 1080p, не подхватывался никогда,
а сериал, добавленный через «Слежу» с 720p-файлами, не догонялся до 1080p.

Раз в сутки ночью проходим по апгрейд-целям: не больше MAX_PER_PASS
фильмов и MAX_SERIES_PER_PASS сериалов, пауза 12–15 с между поисками
(поиск идёт в индексаторы), кеш на сутки на тайтл. Фильмы берём только с
релизами, принятыми профилем с русской озвучкой: менять язык ради 4K — не
задача апгрейда.
"""

from __future__ import annotations

import logging
import random
import time
from datetime import date
from typing import Any

from sqlalchemy import select

from ..cache import cache, make_key
from ..config import get_settings
from ..db import session_scope
from ..models import MediaRequest, SeriesFollow, Title
from ..quality import meets_quality
from . import auto_search
from .auto_search import quality_min_resolution
from .jellyfin import jellyfin, library_item
from .radarr import radarr
from .sonarr import sonarr

log = logging.getLogger(__name__)

# Больше 20 фильмов за проход — это уже не ночная проверка, а обход
# индексаторов: по AGENTS такие проходы идут с паузой и по расписанию.
MAX_PER_PASS = 20
# Сериалов за проход меньше: у каждого поиска серий больше, чем у фильма.
MAX_SERIES_PER_PASS = 10
PAUSE_SECONDS = (12.0, 15.0)
# Не чаще раза в сутки на тайтл, даже если проход запустился дважды.
CACHE_TTL = 24 * 3600
# `_search` вернул это — значит поиск в индексаторах действительно был.
SEARCHED = "поиск"


def _offset(count: int, limit: int, day: date) -> int:
    """С какого тайтла начинать проход.

    Заявок больше лимита — идём по кругу, иначе первые MAX_PER_PASS
    фильмов искались бы каждый день, а хвост списка — никогда.
    """
    if count <= limit:
        return 0
    return (day.toordinal() * limit) % count


def _targets() -> list[dict[str, Any]]:
    """Открытые заявки с файлом ниже запрошенного, старые — первыми."""
    with session_scope() as db:
        rows = db.execute(
            select(MediaRequest, Title)
            .join(Title, Title.id == MediaRequest.title_id)
            .where(
                MediaRequest.target == "radarr",
                MediaRequest.status == "upgrading",
            )
            .order_by(MediaRequest.created_at.asc(), MediaRequest.id.asc())
        ).all()
    return [
        {
            "tmdb_id": int(title.tmdb_id),
            "label": title.title,
            "quality": request.quality or "1080p",
            "require_russian": str(title.original_language or "").lower() != "ru",
        }
        for request, title in rows
    ]


def _series_targets() -> list[dict[str, Any]]:
    """Сериалы с файлами ниже запрошенного качества.

    Учитываем и «Слежу», и заявки на сериал: качество не зависит от того,
    следит ли пользователь за новыми сериями.
    """
    with session_scope() as db:
        follows = db.scalars(
            select(SeriesFollow)
            .where(SeriesFollow.sonarr_id.isnot(None))
            .order_by(SeriesFollow.created_at.asc())
        ).all()
        pending = db.execute(
            select(MediaRequest, Title)
            .join(Title, Title.id == MediaRequest.title_id)
            .where(
                MediaRequest.target == "sonarr",
                MediaRequest.status == "upgrading",
            )
            .order_by(MediaRequest.created_at.asc())
        ).all()
        if not follows and not pending:
            return []
        try:
            library = jellyfin().library()
        except Exception:
            log.warning("upgrade search: медиатека Jellyfin недоступна", exc_info=True)
            return []

        targets: dict[int, dict[str, Any]] = {}

        def add(
            sonarr_id: int, tmdb_id: int, title: str, quality: str | None
        ) -> None:
            if not sonarr_id or sonarr_id in targets:
                return
            info = library_item(library, int(tmdb_id), "tv") or {}
            actual = str(info.get("quality") or "")
            if not actual or meets_quality(quality, actual):
                return
            targets[sonarr_id] = {
                "tmdb_id": int(tmdb_id),
                "sonarr_id": int(sonarr_id),
                "label": title,
                "quality": quality or "1080p",
                "library_quality": actual,
            }

        for row in follows:
            add(int(row.sonarr_id or 0), row.tmdb_id, row.title, row.quality)
        for request, title in pending:
            try:
                series_id = int(str(request.external_id or ""))
            except (TypeError, ValueError):
                continue
            add(series_id, title.tmdb_id, title.title, request.quality)
        return list(targets.values())


def _search(client: Any, target: dict[str, Any]) -> str:
    info = client.movie_info(target["tmdb_id"])
    if not info:
        return "нет фильма в Radarr"
    movie_id = int(info.get("id") or 0)
    if not movie_id or not info.get("hasFile"):
        return "нет файла"
    if info.get("monitored") is False:
        # Снятый с мониторинга фильм Radarr не ищет: заявка висела бы вечно.
        try:
            client.set_monitored([movie_id], True)
            log.info("upgrade search → включил мониторинг: %s", target["label"])
        except Exception:
            log.warning(
                "upgrade search: мониторинг не включился (%s)",
                target["label"],
                exc_info=True,
            )
    if auto_search._radarr_in_queue(client, movie_id):
        return "уже в очереди"
    # fallback выключен: 1080p с русской озвучкой не меняем на 4K без неё.
    auto_search._grab_best(
        client,
        movie_id,
        False,
        target["label"],
        require_russian=target["require_russian"],
        min_resolution=quality_min_resolution(target["quality"]),
        broad_fallback=False,
    )
    return SEARCHED


def _search_series(client: Any, target: dict[str, Any]) -> str:
    series_id = int(target["sonarr_id"])
    detail = client.series_detail(series_id)
    if not isinstance(detail, dict) or not detail.get("id"):
        return "нет сериала в Sonarr"
    if detail.get("monitored") is False:
        detail["monitored"] = True
        client.update_series(detail)
    if any(int(item.get("seriesId") or 0) == series_id for item in client.queue()):
        return "уже в очереди"
    episodes = client.episodes(series_id)
    files = [
        item
        for item in episodes
        if item.get("id")
        and item.get("hasFile")
        and int(item.get("seasonNumber") or 0) > 0
    ]
    if not files:
        return "нет файлов"
    episode_ids = [int(item["id"]) for item in files]
    unmonitored = [int(item["id"]) for item in files if not item.get("monitored")]
    if unmonitored:
        # Sonarr не ищет серии без мониторинга, а автоснятие мониторинга
        # после скачивания сезона оставляет именно такие файлы.
        client.monitor_episodes(unmonitored, True)
    client.search_episodes(episode_ids)
    return SEARCHED


def _run_movies(*, client: Any | None = None, pause: float | None = None) -> int:
    arr = client or radarr()
    if not arr.enabled:
        return 0
    targets = _targets()
    if not targets:
        return 0
    start = _offset(len(targets), MAX_PER_PASS, date.today())
    rotated = targets[start:] + targets[:start]
    searched = 0
    for target in rotated:
        if searched >= MAX_PER_PASS:
            break
        key = make_key("upgrade-search", "movie", target["tmdb_id"])
        if cache.contains(key):
            continue
        reason = _search(arr, target)
        log.info("upgrade search: %s — %s", target["label"], reason)
        if reason != SEARCHED:
            continue
        cache.set("upgrade-search", key, 1, CACHE_TTL)
        searched += 1
        if searched < MAX_PER_PASS:
            time.sleep(pause if pause is not None else random.uniform(*PAUSE_SECONDS))
    if searched:
        log.info("upgrade search: проверил %s фильмов", searched)
    return searched


def _run_series(*, client: Any | None = None, pause: float | None = None) -> int:
    arr = client or sonarr()
    if not arr.enabled:
        return 0
    targets = _series_targets()
    if not targets:
        return 0
    start = _offset(len(targets), MAX_SERIES_PER_PASS, date.today())
    rotated = targets[start:] + targets[:start]
    searched = 0
    for target in rotated:
        if searched >= MAX_SERIES_PER_PASS:
            break
        key = make_key("upgrade-search", "series", target["sonarr_id"])
        if cache.contains(key):
            continue
        reason = _search_series(arr, target)
        log.info(
            "upgrade search (сериал): %s — %s (%s → %s)",
            target["label"],
            reason,
            target["library_quality"],
            target["quality"],
        )
        if reason != SEARCHED:
            continue
        cache.set("upgrade-search", key, 1, CACHE_TTL)
        searched += 1
        if searched < MAX_SERIES_PER_PASS:
            time.sleep(pause if pause is not None else random.uniform(*PAUSE_SECONDS))
    if searched:
        log.info("upgrade search: проверил %s сериалов", searched)
    return searched


def run(
    *,
    client: Any | None = None,
    series_client: Any | None = None,
    pause: float | None = None,
) -> int:
    """Поискать релизы получше для `upgrading`-фильмов и сериалов."""
    settings = get_settings()
    if settings.is_mock or not getattr(settings, "auto_search_enabled", True):
        return 0
    return _run_movies(client=client, pause=pause) + _run_series(
        client=series_client, pause=pause
    )
