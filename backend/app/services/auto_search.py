"""Авто-поиск релиза для висящих заявок по результату preflight.

Preflight CinePick проверяет индексаторы только для интерфейса и ничего не
передаёт в Radarr/Sonarr. Здесь мы используем уже готовый результат: если
релиз найден, а заявка всё ещё ждёт — запускаем штатный поиск arr.
Паки фильмов уходят в packs.py, чтобы не дублировать две дороги.
"""

from __future__ import annotations

import logging
import random
import re
import threading
import time
from datetime import timedelta
from typing import Any

from sqlalchemy import select

from ..cache import cache, make_key
from ..config import get_settings
from ..db import session_scope
from ..models import Event, MediaRequest, Title
from ..quality import parse_release_title, release_year_mismatch
from ..utils import utcnow
from . import packs
from .radarr import radarr
from .sonarr import sonarr

log = logging.getLogger(__name__)

OPEN_STATES = ("requested", "searching")
# Любой поиск по заявке блокирует авто-поиск на 15 минут, чтобы не дублировать
# поиск, который только что ушёл при добавлении/апгрейде/новом сезоне.
SEARCH_GUARD = 15 * 60

_SLOT_LOCK = threading.Lock()
_LAST_SLOT_KEY = make_key("auto-search", "slot")

_SEASON = re.compile(r"(?:^|[.\s_\[-])S(\d{1,2})(?=[.\s_\]E-]|$)", re.IGNORECASE)
RU_SCORE = 100
# Минимальный правдоподобный размер релиза, ГиБ. Трекеры врут в названии:
# «BDRip 2160p» на 1.5 ГБ — это 480p, и Radarr, поверив названию, качает его.
MIN_SIZE_GIB = {2160: 4.0, 1080: 0.8, 720: 0.4}


def _resolution_of(release: dict[str, Any]) -> int:
    quality = (release.get("quality") or {}).get("quality") or {}
    try:
        return int(quality.get("resolution") or 0)
    except (TypeError, ValueError):
        return 0


def _plausible(release: dict[str, Any], min_resolution: int) -> bool:
    """Не верить названию: проверяем заявленное качество и размер."""
    resolution = _resolution_of(release)
    if resolution and resolution < min_resolution:
        return False
    floor = MIN_SIZE_GIB.get(resolution)
    size = int(release.get("size") or 0)
    if floor and size and size < floor * 2**30:
        return False
    return True


def quality_min_resolution(quality: str | None) -> int:
    text = (quality or "").lower()
    return 2160 if ("4k" in text or "2160" in text) else 1080
# тесты гоняют выбор релиза синхронно; в бою он уходит в отдельный поток
INLINE_GRAB = False


def _release_rank(release: dict[str, Any]) -> tuple[int, int, int]:
    return (
        int(release.get("customFormatScore") or 0),
        int(release.get("qualityWeight") or 0),
        int(release.get("seeders") or 0),
    )


def _score_rejection_only(release: dict[str, Any]) -> bool:
    """Отклонён только из-за недобора баллов озвучки, а не качества/размера.

    Ручной схват обходит все проверки профиля, поэтому качество, размер,
    неизвестный фильм и сиды фильтруем сами — иначе Radarr примет Remux,
    который профиль запрещает.
    """
    rejections = [str(item) for item in (release.get("rejections") or [])]
    if not rejections:
        return True
    return all(
        "custom formats" in item.lower() and "profile minimum" in item.lower()
        for item in rejections
    )


def pick_release(
    releases: list[dict[str, Any]],
    *,
    fallback_allowed: bool,
    min_seeders: int = 1,
    require_russian: bool = True,
    min_resolution: int = 1080,
    year: int | None = None,
    names: tuple[str | None, ...] = (),
) -> dict[str, Any] | None:
    """Выбрать конкретный релиз из выдачи Radarr.

    Порядок: принятый профилем с русской озвучкой → (если прошло окно
    fallback) релиз с русской озвучкой, отклонённый только по баллам →
    принятый любой → (fallback) любой, отклонённый только по баллам.
    Качество, размер и неизвестные фильмы не обходим никогда.

    Если известен год фильма, одноимённый релиз другого года отбрасывается:
    «The Fall (2006)» — не «Запределье» 2008 года.
    """
    usable = [
        release
        for release in releases
        if release.get("downloadAllowed")
        and int(release.get("seeders") or 0) >= min_seeders
        and _plausible(release, min_resolution)
        and (not release.get("rejected") or _score_rejection_only(release))
        and not release_year_mismatch(
            str(release.get("title") or ""), *names, year=year
        )
    ]
    accepted = [release for release in usable if not release.get("rejected")]
    if not require_russian:
        # фильм снят на русском: маркера «Дублированный/DVO» в названии нет,
        # но дорожка и так русская — ждать CF-балл озвучки бессмысленно.
        # unusable здесь уже отсеян по качеству/размеру/сидам.
        return max(usable, key=_release_rank) if usable else None
    russian = [release for release in usable if _release_rank(release)[0] >= RU_SCORE]
    pools = [
        [release for release in accepted if _release_rank(release)[0] >= RU_SCORE],
    ]
    if fallback_allowed:
        pools.append(russian)
    pools.append(accepted)
    if fallback_allowed:
        pools.append(usable)
    for pool in pools:
        if pool:
            return max(pool, key=_release_rank)
    return None


def _grab_best(
    client: Any,
    movie_id: int,
    fallback_allowed: bool,
    label: str,
    require_russian: bool = True,
    min_resolution: int = 1080,
    broad_fallback: bool = True,
    year: int | None = None,
    names: tuple[str | None, ...] = (),
) -> None:
    """Взять конкретный релиз, иначе — штатный широкий поиск.

    `broad_fallback=False` — второй поиск в Radarr не запускать: ночной
    проход апгрейдов уже получил выдачу индексаторов, и повторный запрос
    удвоил бы нагрузку.
    """
    try:
        releases = client.search_releases(movie_id)
    except Exception:
        log.warning("radarr release list failed for %s", label, exc_info=True)
        releases = []
    # Захват может упереться в дубликат торрента (qBittorrent отвечает 409,
    # если раздача уже лежит в клиенте): пробуем следующий релиз из выдачи,
    # а не сдаёмся после первого.
    tried: set[str] = set()
    for _attempt in range(3):
        pool = [
            release
            for release in releases
            if str(release.get("guid") or "") not in tried
        ]
        pick = pick_release(
            pool,
            fallback_allowed=fallback_allowed,
            require_russian=require_russian,
            min_resolution=min_resolution,
            year=year,
            names=names,
        )
        if pick is None:
            break
        try:
            client.grab_release(
                str(pick.get("guid") or ""), int(pick.get("indexerId") or 0)
            )
            log.info(
                "auto grab → radarr: %s (%s, score %s)",
                label,
                str(pick.get("title") or "")[:80],
                pick.get("customFormatScore"),
            )
            return
        except Exception:
            tried.add(str(pick.get("guid") or ""))
            log.warning(
                "radarr grab failed for %s (релиз %s, попытка %s)",
                label,
                str(pick.get("title") or "")[:60],
                _attempt + 1,
                exc_info=True,
            )
    if not broad_fallback:
        return
    try:
        client.search_movie(movie_id)
        log.info("auto search → radarr: %s (кандидатов нет, широкий поиск)", label)
    except Exception:
        log.warning("radarr search failed for %s", label, exc_info=True)


_RU_SEASON = re.compile(r"(?:сезон|season)\s*(\d{1,2})", re.IGNORECASE)


def release_season(title: str) -> int | None:
    """Сезон из названия релиза: S02, S02E01-E08, «СЕЗОН 2»."""
    match = _SEASON.search(title or "") or _RU_SEASON.search(title or "")
    return int(match.group(1)) if match else None


def _auto_key(request_id: str) -> str:
    return make_key("auto-search", "auto", request_id)


def _search_key(request_id: str) -> str:
    return make_key("auto-search", "search", request_id)


def mark_search(request_id: str) -> None:
    """Отметить поиск по заявке (защита от дубля авто-поиском)."""
    if request_id:
        cache.set("auto-search", _search_key(request_id), 1, SEARCH_GUARD)


def mark_title_search(media_type: str, tmdb_id: int) -> None:
    """Отметить поиск по всем открытым заявкам тайтла."""
    with session_scope() as db:
        title = db.scalar(
            select(Title).where(Title.tmdb_id == int(tmdb_id), Title.media_type == media_type)
        )
        if title is None:
            return
        rows = db.scalars(
            select(MediaRequest).where(
                MediaRequest.title_id == title.id,
                MediaRequest.status.in_(OPEN_STATES),
            )
        ).all()
    for row in rows:
        mark_search(row.id)


def _blocked(request_id: str) -> bool:
    return cache.contains(_search_key(request_id)) or cache.contains(_auto_key(request_id))


def _mark_done(request_id: str, cooldown_hours: int) -> None:
    cache.set("auto-search", _search_key(request_id), 1, SEARCH_GUARD)
    cache.set("auto-search", _auto_key(request_id), 1, max(1, cooldown_hours) * 3600)


def _take_slot(interval: int) -> bool:
    """Общий пейсинг: не чаще одного поиска в interval секунд."""
    with _SLOT_LOCK:
        now = time.time()
        last = cache.get(_LAST_SLOT_KEY)
        if isinstance(last, (int, float)) and now - float(last) < max(0, interval):
            return False
        cache.set("auto-search", _LAST_SLOT_KEY, int(now), 3600)
        return True


def _radarr_in_queue(client: Any, movie_id: int) -> bool:
    try:
        records = client.queue()
    except Exception:
        return False
    for record in records:
        if int(record.get("movieId") or 0) == int(movie_id):
            return True
        if int((record.get("movie") or {}).get("id") or 0) == int(movie_id):
            return True
    return False


def _sonarr_in_queue(client: Any, series_id: int) -> bool:
    try:
        records = client.queue()
    except Exception:
        return False
    return any(int(r.get("seriesId") or 0) == int(series_id) for r in records)


def _pack_only(releases: list[dict[str, Any]], release_title: str) -> bool:
    titles = [
        str(item.get("title") or "") for item in releases if str(item.get("title") or "").strip()
    ]
    if not titles:
        titles = [release_title]
    return bool(titles) and all(packs.is_pack(title) for title in titles)


def _pack_candidate(releases: list[dict[str, Any]], quality: str) -> dict[str, Any] | None:
    for item in releases:
        option = packs.candidate_from_release(item, quality=quality)
        if option is not None:
            return option
    return None


def _event(
    db: Any,
    request: MediaRequest,
    *,
    app: str,
    season: int | None,
    release_title: str,
    pack: bool = False,
    manual: bool = False,
) -> None:
    db.add(
        Event(
            request_id=request.id,
            status=request.status,
            payload_json={
                "auto_search": True,
                "app": app,
                "season": season,
                "pack": pack,
                "manual": manual,
                "release": release_title[:200],
            },
        )
    )
    db.commit()


def _manual_candidates(
    releases: list[dict[str, Any]], quality: str
) -> list[dict[str, Any]]:
    """Одиночные релизы без распознанного качества — проверить файлы вручную.

    Radarr не берёт `Unknown` (профили его не разрешают), а по названию
    аудио-дорожку от handmade-видео не отличить. Поэтому такие релизы
    скачиваются через packs.start: paused → список файлов → видео/не видео.
    Возвращаем все подходящие: если первый окажется аудио, start проверит
    следующий.
    """
    result: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in releases:
        title = str(item.get("title") or "")
        if not title or title in seen or packs.is_pack(title):
            continue
        if item.get("audio_language") != "ru":
            # без русского маркера CinePick не должен качать сам:
            # это может быть DVDRip без озвучки или аудио-дорожка
            continue
        if parse_release_title(title).resolution is not None:
            continue
        candidate = packs.candidate_from_release(item, quality=quality, single=True)
        if candidate is not None:
            seen.add(title)
            result.append(candidate)
    return result


def _radarr_can_handle(releases: list[dict[str, Any]]) -> bool:
    """Есть ли в выдаче preflight релиз, который Radarr возьмёт сам.

    Ручной путь (`packs`) нужен только для релизов без распознанного
    качества — Radarr такие не берёт. Если рядом лежит нормальный 1080p/4K с
    русской озвучкой, ручной путь только мешает: качает торрент, не находит
    файл фильма и оставляет торрент в клиенте, после чего Radarr получает
    «duplicate torrent» (409) и захват считается неудачным.
    """
    for item in releases:
        if item.get("audio_language") != "ru":
            continue
        if int(item.get("seeders") or 0) < 1:
            continue
        if parse_release_title(str(item.get("title") or "")).resolution is None:
            continue
        return True
    return False


def consider(
    *,
    media_type: str,
    tmdb_id: int,
    release_title: str,
    releases: list[dict[str, Any]],
    force: bool = False,
) -> bool:
    """Запустить поиск в arr, если по тайтлу висит заявка.

    `force` — ручная проверка или backfill: кулдаун авто-поиска обходится,
    иначе кнопка «Проверить» молчит до шести часов.
    """
    settings = get_settings()
    if settings.is_mock or not settings.auto_search_enabled:
        return False
    if not release_title.strip():
        return False

    with session_scope() as db:
        title = db.scalar(
            select(Title).where(Title.tmdb_id == int(tmdb_id), Title.media_type == media_type)
        )
        if title is None:
            return False
        request = db.scalar(
            select(MediaRequest)
            .where(
                MediaRequest.title_id == title.id,
                MediaRequest.status.in_(OPEN_STATES),
            )
            .order_by(MediaRequest.created_at.desc())
            .limit(1)
        )
        if request is None or request.target not in ("radarr", "sonarr"):
            return False
        if not force and _blocked(request.id):
            return False
        if request.target == "radarr":
            return _consider_movie(
                db, request, title, release_title, releases, settings, force
            )
        return _consider_series(
            db, request, title, release_title, settings, force
        )


def _consider_movie(
    db: Any,
    request: MediaRequest,
    title: Title,
    release_title: str,
    releases: list[dict[str, Any]],
    settings: Any,
    force: bool = False,
) -> bool:
    client = radarr()
    if not client.enabled:
        return False
    info = client.movie_info(title.tmdb_id)
    if not info or info.get("hasFile"):
        return False
    movie_id = int(info.get("id") or 0)
    if not movie_id:
        return False
    # заявка могла появиться у снятого с мониторинга фильма: Radarr его
    # никогда не ищет, и заявка висит вечно
    if info.get("monitored") is False:
        try:
            client.set_monitored([movie_id], True)
            log.info("auto search → включил мониторинг: %s", title.title)
        except Exception:
            log.warning("radarr monitor failed for %s", title.title, exc_info=True)
    if _radarr_in_queue(client, movie_id):
        return False

    manual = _manual_candidates(releases, request.quality or "1080p")
    if manual and _radarr_can_handle(releases):
        log.info("manual check пропущен, у Radarr есть релизы: %s", title.title)
        manual = []
    if manual:
        started = packs.consider_request(
            request.id, preferred=manual, force=True, single=True
        )
        if started:
            _mark_done(request.id, settings.auto_search_cooldown_hours)
            _event(
                db,
                request,
                app="radarr",
                season=None,
                release_title=release_title,
                manual=True,
            )
            log.info("auto search → manual check: %s (%s)", title.title, release_title[:80])
            return True
        # в торренте не нашёлся файл фильма: раньше заявка получала кулдаун и
        # штатный поиск Radarr не запускался вовсе, хотя релизы там были
        log.info("manual check пустой → Radarr: %s", title.title)

    if _pack_only(releases, release_title):
        candidate = _pack_candidate(releases, request.quality or "1080p")
        if candidate is None:
            return False
        if not packs.consider_request(request.id, preferred=candidate, force=True):
            return False
        _mark_done(request.id, settings.auto_search_cooldown_hours)
        _event(
            db,
            request,
            app="radarr",
            season=None,
            release_title=release_title,
            pack=True,
        )
        log.info("auto search → pack: %s (%s)", title.title, release_title[:80])
        return True

    # ручная проверка/backfill уже пейсится вызывающим кодом: слот 60 с
    # иначе съедал почти все тайтлы при прогоне с паузой 12 с
    if not force and not _take_slot(settings.auto_search_min_interval_seconds):
        return False
    fallback_hours = int(getattr(settings, "auto_search_fallback_hours", 6) or 0)
    # 0 — fallback выключен: качаем только релизы с русской озвучкой
    fallback_allowed = fallback_hours > 0 and (
        utcnow() - request.created_at >= timedelta(hours=fallback_hours)
    )
    # «Мира», «Лёд», «Движение вверх»: оригинал русский, маркера озвучки
    # в названии нет — требовать его значит не скачать фильм никогда
    require_russian = str(title.original_language or "").lower() != "ru"
    min_resolution = quality_min_resolution(request.quality)
    if INLINE_GRAB:
        _grab_best(
            client,
            movie_id,
            fallback_allowed,
            title.title,
            require_russian,
            min_resolution,
            year=title.year,
            names=(title.title, title.original_title),
        )
    else:
        threading.Thread(
            target=_grab_best,
            args=(
                client,
                movie_id,
                fallback_allowed,
                title.title,
                require_russian,
                min_resolution,
            ),
            kwargs={
                "year": title.year,
                "names": (title.title, title.original_title),
            },
            name="auto-grab",
            daemon=True,
        ).start()
    _mark_done(request.id, settings.auto_search_cooldown_hours)
    _event(db, request, app="radarr", season=None, release_title=release_title)
    log.info("auto search → radarr: %s (%s)", title.title, release_title[:80])
    return True


def _consider_series(
    db: Any,
    request: MediaRequest,
    title: Title,
    release_title: str,
    settings: Any,
    force: bool = False,
) -> bool:
    client = sonarr()
    if not client.enabled:
        return False
    try:
        series_id = int(str(request.external_id or ""))
    except (TypeError, ValueError):
        return False
    if not series_id:
        return False
    try:
        if client.status(series_id) == "available":
            return False
    except Exception:
        return False
    if _sonarr_in_queue(client, series_id):
        return False
    if not force and not _take_slot(settings.auto_search_min_interval_seconds):
        return False

    season = release_season(release_title)
    if season:
        client.search_season(series_id, season)
    else:
        client.search_series(series_id)
    _mark_done(request.id, settings.auto_search_cooldown_hours)
    _event(
        db,
        request,
        app="sonarr",
        season=season,
        release_title=release_title,
    )
    log.info(
        "auto search → sonarr: %s (season %s, %s)",
        title.title,
        season or "all",
        release_title[:80],
    )
    return True


def apply_cached() -> int:
    """Применить уже готовые результаты preflight к висящим заявкам.

    Нужен для случаев, когда проверка прошла до появления авто-поиска или
    кэш ещё свежий: сеть не трогаем, берём то, что уже лежит в кэше.
    """
    settings = get_settings()
    if settings.is_mock or not settings.auto_search_enabled:
        return 0
    from .release_checks import cached_check

    with session_scope() as db:
        rows = db.scalars(
            select(MediaRequest).where(
                MediaRequest.status.in_(OPEN_STATES),
                MediaRequest.target.in_(("radarr", "sonarr")),
            )
        ).all()
        targets = []
        for row in rows:
            title = db.get(Title, row.title_id)
            if title is not None:
                targets.append((title.media_type, int(title.tmdb_id)))

    started = 0
    seen: set[tuple[str, int]] = set()
    for media_type, tmdb_id in targets:
        if (media_type, tmdb_id) in seen:
            continue
        seen.add((media_type, tmdb_id))
        payload = cached_check(media_type, tmdb_id)
        if not payload or payload.get("state") not in ("ok", "quality_unknown"):
            continue
        release_title = str(payload.get("title") or "")
        if not release_title:
            continue
        if consider(
            media_type=media_type,
            tmdb_id=tmdb_id,
            release_title=release_title,
            releases=payload.get("releases") or [],
        ):
            started += 1
    if started:
        log.info("auto search from cache: %s", started)
    return started


def recheck_pending(delay: tuple[float, float] = (30.0, 45.0)) -> int:
    """Суточная перепроверка висящих заявок: у кого нет свежего кэша."""
    settings = get_settings()
    if settings.is_mock or not settings.auto_search_enabled:
        return 0
    from .release_checks import cached_check, check_title

    apply_cached()
    cutoff = utcnow() - timedelta(hours=1)
    with session_scope() as db:
        rows = db.scalars(
            select(MediaRequest).where(
                MediaRequest.status.in_(OPEN_STATES),
                MediaRequest.target.in_(("radarr", "sonarr")),
                MediaRequest.created_at <= cutoff,
            )
        ).all()
        targets: list[dict[str, Any]] = []
        for row in rows:
            title = db.get(Title, row.title_id)
            if title is None:
                continue
            targets.append(
                {
                    "tmdb_id": int(title.tmdb_id),
                    "media_type": title.media_type,
                    "title": title.title,
                    "original_title": title.original_title,
                    "year": title.year,
                }
            )

    checked = 0
    for target in targets:
        if cached_check(target["media_type"], target["tmdb_id"]):
            continue
        if checked and delay[1] > 0:
            time.sleep(random.uniform(*delay))
        check_title(**target)
        checked += 1
    if checked:
        log.info("pending recheck: %s titles", checked)
    return checked
