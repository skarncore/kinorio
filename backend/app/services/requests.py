from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..cache import cache, make_key
from ..config import get_settings
from ..http import UpstreamError
from ..models import Event, MediaRequest, PackDownload, Title
from ..quality import meets_quality
from ..schemas import RequestOut, RequestPlan
from ..utils import utcnow
from . import downloads
from .jellyfin import jellyfin, library_item
from .jellyseerr import jellyseerr
from .radarr import radarr
from .sonarr import sonarr
from .tmdb import tmdb

log = logging.getLogger(__name__)


def _invalidate_card(tmdb_id: int, media_type: str) -> None:
    """Состояние заявки изменилось — пересобираем только эту карточку."""
    from . import title_feed

    title_feed.invalidate(tmdb_id, media_type)

OPEN_STATES = ("requested", "searching", "downloading", "upgrading", "available")
ACTIVE_STATES = ("requested", "searching", "downloading", "upgrading")
PROGRESS = {
    "requested": 0.15,
    "searching": 0.35,
    "downloading": 0.6,
    "upgrading": 0.9,
    "available": 1.0,
}


def _target_for(title: Title, requested: str) -> str:
    settings = get_settings()
    if requested != "auto":
        return requested
    if settings.is_mock or (settings.jellyseerr_url and settings.jellyseerr_api_key):
        return "jellyseerr"
    return "radarr" if title.media_type == "movie" else "sonarr"


def _find_open(db: Session, title_id: str) -> MediaRequest | None:
    return db.scalar(
        select(MediaRequest)
        .where(MediaRequest.title_id == title_id, MediaRequest.status.in_(OPEN_STATES))
        .order_by(MediaRequest.created_at.desc())
        .limit(1)
    )


QUALITY_RANK = {"720p": 1, "1080p": 2, "4k": 3}


def _quality_rank(value: str | None) -> int:
    text = str(value or "").lower()
    # в медиатеке качество приходит меткой: «4K HDR», «1080p», «720p»
    if "4k" in text or "2160" in text:
        return 3
    if "1080" in text:
        return 2
    if "720" in text:
        return 1
    return QUALITY_RANK.get(text, 0)


def _library_quality(title: Title) -> str | None:
    """Качество текущего файла в медиатеке (для проверки апгрейда)."""
    try:
        item = library_item(jellyfin().library(), title.tmdb_id, title.media_type) or {}
    except Exception:
        log.warning("jellyfin library lookup failed for %s", title.title, exc_info=True)
        return None
    return str(item.get("quality") or "") or None


def _is_animation(title: Title | None) -> bool:
    """Мультфильм по жанру TMDb (16 — Animation).

    Отдельного жанра «аниме» в TMDb нет: аниме тоже помечено жанром 16.
    Ключевое слово ``anime`` в локальной копии не хранится.
    """
    if title is None:
        return False
    for genre in title.genres_json or []:
        if not isinstance(genre, dict):
            continue
        if int(genre.get("id") or 0) == 16:
            return True
    return False


def _is_anime(title: Title | None) -> bool:
    """Аниме по сохранённому флагу (D-083).

    Флаг ставится при синке тайтла: жанр 16 и (язык `ja` или слово `anime`).
    У старых записей флага нет — тогда аниме не распознаём и ведём как анимацию.
    """
    if title is None:
        return False
    return bool(title.is_anime)


def _radarr_profile(quality: str, title: Title | None = None) -> int:
    """Профиль Radarr: мультфильмы — отдельно, качество важнее типа.

    1080p-мультфильм идёт на профиль мультфильмов, если он настроен.
    4K-мультфильм — на 4K-профиль мультфильмов, иначе на общий 4K:
    запрос 4K не должен молча превращаться в 1080p. Unknown в профилях
    запрещён; handmade проверяет CinePick (D-056).
    """
    settings = get_settings()
    animation = _is_animation(title)
    anime = _is_anime(title)
    if quality == "4k":
        if anime:
            anime_4k = int(settings.radarr_quality_profile_anime_4k_id or 0)
            if anime_4k:
                return anime_4k
        animation_4k = int(settings.radarr_quality_profile_animation_4k_id or 0)
        if animation and animation_4k:
            return animation_4k
        return int(settings.radarr_quality_profile_4k_id)
    if anime:
        anime_1080p = int(settings.radarr_quality_profile_anime_id or 0)
        if anime_1080p:
            return anime_1080p
    animation_1080p = int(settings.radarr_quality_profile_animation_id or 0)
    if animation and animation_1080p:
        return animation_1080p
    return int(settings.radarr_quality_profile_id)


def _sonarr_profile(quality: str, title: Title | None = None) -> int:
    settings = get_settings()
    anime = _is_anime(title)
    if quality == "4k":
        if anime:
            anime_4k = int(settings.sonarr_quality_profile_anime_4k_id or 0)
            if anime_4k:
                return anime_4k
        return int(settings.sonarr_quality_profile_4k_id)
    if quality == "720p":
        return int(
            getattr(settings, "sonarr_quality_profile_720p_id", 0)
            or settings.sonarr_quality_profile_id
        )
    if anime:
        anime_1080p = int(settings.sonarr_quality_profile_anime_id or 0)
        if anime_1080p:
            return anime_1080p
    return int(settings.sonarr_quality_profile_id)



def _attach_radarr(title: Title, profile_id: int) -> tuple[str, bool] | None:
    """Фильм уже в Radarr: сменить профиль (если нужно) и запустить поиск."""
    client = radarr()
    info = client.movie_info(title.tmdb_id)
    if not info or not info.get("id"):
        return None
    movie_id = int(info["id"])
    if int(info.get("qualityProfileId") or 0) != int(profile_id):
        client.update_movie(movie_id, quality_profile_id=int(profile_id))
    client.search_movie(movie_id)
    cache.invalidate_service("radarr")
    return str(movie_id), True


def _attach_sonarr(tvdb_id: int | None, profile_id: int) -> tuple[str, bool] | None:
    """Сериал уже в Sonarr: сменить профиль (если нужно) и запустить поиск."""
    if not tvdb_id:
        return None
    client = sonarr()
    found = client.find_by_tvdb(int(tvdb_id))
    if not found or not found.get("id"):
        return None
    series_id = int(found["id"])
    if int(found.get("qualityProfileId") or 0) != int(profile_id):
        found["qualityProfileId"] = int(profile_id)
        client.update_series(found)
    client.search_series(series_id)
    cache.invalidate_service("sonarr")
    return str(series_id), True


def _recoverable(exc: UpstreamError) -> bool:
    """Повтор POST мог выполниться на стороне сервиса — сверяемся с ним."""
    status = exc.status
    return status is None or status in (400, 429) or status >= 500


def _upgrade_existing(
    db: Session, request: MediaRequest, title: Title, quality: str
) -> None:
    """Поднять качество открытой заявки.

    Radarr/Sonarr: меняем профиль и запускаем поиск. Через Jellyseerr
    управлять качеством нельзя (сервис не подключён), поэтому там только
    фиксируем запрошенное качество, не трогая статус заявки.
    """
    settings = get_settings()
    target = request.target
    searched = False
    try:
        if not settings.is_mock and target == "radarr":
            client = radarr()
            info = client.movie_info(title.tmdb_id)
            movie_id = int(info["id"]) if info and info.get("id") else None
            if movie_id is None:
                try:
                    movie_id = int(str(request.external_id or ""))
                except (TypeError, ValueError):
                    movie_id = None
            if movie_id is None:
                raise UpstreamError("radarr", "фильм не найден в Radarr")
            client.update_movie(movie_id, quality_profile_id=_radarr_profile(quality, title))
            client.search_movie(movie_id)
            request.external_id = str(movie_id)
            cache.invalidate_service("radarr")
            searched = True
        elif not settings.is_mock and target == "sonarr":
            try:
                series_id = int(str(request.external_id or ""))
            except (TypeError, ValueError):
                series_id = 0
            if not series_id:
                raise UpstreamError("sonarr", "сериал не найден в Sonarr")
            client = sonarr()
            detail = client.series_detail(series_id)
            if detail:
                detail["qualityProfileId"] = _sonarr_profile(quality, title)
                client.update_series(detail)
            client.search_series(series_id)
            cache.invalidate_service("sonarr")
            searched = True
    except UpstreamError:
        raise
    except Exception as exc:
        raise UpstreamError(target, str(exc)) from exc

    request.quality = quality
    if searched:
        request.status = "searching"
    db.add(
        Event(
            request_id=request.id,
            status=request.status,
            payload_json={"upgrade": True, "quality": quality},
        )
    )
    db.commit()
    db.refresh(request)
    _invalidate_card(title.tmdb_id, title.media_type)
    if searched:
        try:
            from .auto_search import mark_search

            mark_search(request.id)
        except Exception:
            log.warning("failed to mark request search", exc_info=True)


def create(
    db: Session,
    *,
    title_id: str,
    session_id: str | None = None,
    target: str = "auto",
    quality: str = "1080p",
    upgrade: bool = False,
) -> MediaRequest:
    title = db.get(Title, title_id)
    if title is None:
        raise ValueError("title not found")

    existing = _find_open(db, title_id)
    if existing is not None:
        if upgrade and _quality_rank(quality) > _quality_rank(existing.quality):
            _upgrade_existing(db, existing, title, quality)
        elif upgrade and existing.status == "available":
            # Заявка закрыта как available, но в медиатеке качество ниже
            # запрошенного (720p при заявке 1080p): пользователь нажал
            # «Запросить лучшее», и это должно запускать поиск, а не молча
            # возвращать старую заявку.
            if _quality_rank(quality) > _quality_rank(_library_quality(title)):
                _upgrade_existing(db, existing, title, quality)
        return existing

    resolved = (
        ("radarr" if title.media_type == "movie" else "sonarr")
        if upgrade
        else _target_for(title, target)
    )
    settings = get_settings()

    def unavailable(service: str) -> UpstreamError:
        return UpstreamError(
            service, f"{service} не настроен — заполните .env", status=503
        )

    # Подготовка (валидация и сетевые id) — до резервирования строки.
    client = None
    profile_id: int | None = None
    tvdb_id: int | None = None
    if resolved == "jellyseerr":
        client = jellyseerr()
        if not settings.is_mock and not client.enabled:
            raise unavailable("jellyseerr")
    elif resolved == "radarr":
        client = radarr()
        if not settings.is_mock and not client.enabled:
            raise unavailable("radarr")
        profile_id = _radarr_profile(quality, title)
    elif resolved == "sonarr":
        client = sonarr()
        if not settings.is_mock and not client.enabled:
            raise unavailable("sonarr")
        if not settings.is_mock:
            external = tmdb().external_ids(title.tmdb_id, "tv")
            tvdb_id = external.get("tvdb_id")
            if not tvdb_id:
                raise UpstreamError(
                    "sonarr",
                    "TMDb не вернул TVDB ID — сериал нельзя добавить в Sonarr",
                    status=422,
                )
        profile_id = _sonarr_profile(quality, title)
    else:
        raise ValueError(f"unsupported target '{resolved}'")

    # Резервируем заявку до внешнего вызова: при гонке двух POST один
    # получит IntegrityError по частичному уникальному индексу и вернёт
    # уже созданную заявку, не делая второй вызов в Radarr/Sonarr.
    request = MediaRequest(
        session_id=session_id,
        title_id=title_id,
        target=resolved,
        quality=quality,
        status="requested",
    )
    db.add(request)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = _find_open(db, title_id)
        if existing is not None:
            return existing
        raise
    db.refresh(request)

    def recover() -> tuple[str, bool] | None:
        """Сверка с сервисом после потерянного ответа на POST."""
        try:
            if resolved == "radarr":
                return _attach_radarr(title, int(profile_id or 0))
            if resolved == "sonarr":
                return _attach_sonarr(tvdb_id, int(profile_id or 0))
        except Exception:
            return None
        return None

    upgraded = False
    try:
        if resolved == "jellyseerr":
            response = client.create_request(title.media_type, title.tmdb_id)
            external_id = str(response.get("id") or f"jellyseerr-{title.tmdb_id}")
        elif resolved == "radarr":
            attached = _attach_radarr(title, int(profile_id or 0))
            if attached is not None:
                # фильм уже в Radarr: меняем профиль и запускаем поиск
                external_id, upgraded = attached
            else:
                response = client.add_movie(
                    {
                        "tmdb_id": title.tmdb_id,
                        "title": title.title,
                        "year": title.year,
                    },
                    quality_profile_id=profile_id,
                )
                external_id = str(response.get("id") or f"radarr-{title.tmdb_id}")
        else:
            attached = _attach_sonarr(tvdb_id, int(profile_id or 0))
            if attached is not None:
                external_id, upgraded = attached
            else:
                response = client.add_series(
                    {
                        "tmdb_id": title.tmdb_id,
                        "tvdb_id": tvdb_id,
                        "title": title.title,
                        "year": title.year,
                    },
                    quality_profile_id=profile_id,
                )
                external_id = str(response.get("id") or f"sonarr-{title.tmdb_id}")
    except UpstreamError as exc:
        # POST мог выполниться, а ответ потеряться: сверяемся с сервисом,
        # прежде чем показывать ошибку и снимать резерв.
        recovered = recover() if _recoverable(exc) else None
        if recovered is None:
            # резерв не должен залипнуть, если внешний сервис не принял запрос
            db.delete(request)
            db.commit()
            raise
        external_id, upgraded = recovered
    except Exception as exc:
        recovered = recover()
        if recovered is None:
            db.delete(request)
            db.commit()
            raise UpstreamError(resolved, str(exc)) from exc
        external_id, upgraded = recovered

    request.external_id = external_id
    if upgraded:
        request.status = "searching"
    db.add(
        Event(
            request_id=request.id,
            status=request.status,
            payload_json={"target": resolved, "quality": quality},
        )
    )
    db.commit()
    db.refresh(request)
    _invalidate_card(title.tmdb_id, title.media_type)
    try:
        from .auto_search import mark_search

        mark_search(request.id)
    except Exception:
        log.warning("failed to mark request search", exc_info=True)
    return request


def _mock_status(request: MediaRequest) -> str:
    settings = get_settings()
    elapsed = (utcnow() - request.created_at).total_seconds()
    window = max(5, settings.mock_request_progress_seconds)
    ratio = elapsed / window
    if ratio >= 1:
        return "available"
    if ratio >= 0.6:
        return "downloading"
    if ratio >= 0.3:
        return "searching"
    return "requested"


def _remote_status(request: MediaRequest, title: Title) -> str:
    if request.target == "jellyseerr" and request.external_id:
        return jellyseerr().status(request.external_id)
    if request.target == "radarr":
        return radarr().status(title.tmdb_id, quality=request.quality)
    if request.target == "sonarr":
        try:
            series_id = int(str(request.external_id))
        except (TypeError, ValueError):
            return "requested"
        status = sonarr().status(series_id)
        if status == "available" and not meets_quality(
            request.quality, _library_quality(title)
        ):
            # Сериал скачан целиком, но файлы ниже запрошенного качества:
            # как и у фильмов, это ещё не выполненная заявка.
            return "upgrading"
        return status
    return "requested"


def refresh(db: Session, request: MediaRequest) -> MediaRequest:
    settings = get_settings()
    title = db.get(Title, request.title_id)
    if title is None:
        return request

    if settings.is_mock:
        new_status = _mock_status(request)
    else:
        key = make_key("status", "request", request.id)
        ttl = max(5, min(settings.status_poll_interval, 60))
        try:
            new_status = cache.get_or_load(
                "status", key, ttl, lambda: _remote_status(request, title)
            )
        except Exception:
            return request

    return apply_status(db, request, new_status)


def apply_status(
    db: Session,
    request: MediaRequest,
    new_status: str,
    *,
    refresh_library: bool = True,
) -> MediaRequest:
    """Записать статус заявки и событие; «available» — обновить Jellyfin."""
    if new_status == request.status:
        return request
    request.status = new_status
    if new_status == "available":
        if refresh_library:
            try:
                jellyfin().refresh_library()
            except Exception:
                log.warning("jellyfin refresh failed after request available", exc_info=True)
        # Jellyfin после импорта может пересоздать элемент с новым id, а лента
        # и карточки держат старые ссылки — сбрасываем и их
        cache.invalidate_service("jellyfin")
        cache.invalidate_service("home")
        # бейджи «в медиатеке» на страницах персон собираются в карточки
        cache.invalidate_service("person")
    request.updated_at = utcnow()
    db.add(
        Event(
            request_id=request.id,
            status=new_status,
            payload_json={"target": request.target},
        )
    )
    db.commit()
    db.refresh(request)
    if new_status == "available":
        title = db.get(Title, request.title_id)
        if title is not None:
            try:
                from . import diagnostics

                diagnostics.resolve_title(db, title.tmdb_id, title.media_type)
            except Exception:
                log.warning("failed to resolve diagnostics", exc_info=True)
    return request


def cancel(db: Session, request: MediaRequest) -> MediaRequest:
    """Отменяет заявку и снимает фильм/сериал с мониторинга в Radarr/Sonarr."""
    if request.status == "cancelled":
        return request
    try:
        external = int(str(request.external_id or ""))
    except (TypeError, ValueError):
        external = None
    remote_reset = False
    if external is not None:
        try:
            if request.target == "radarr":
                radarr().delete_movie(external)
                remote_reset = True
            elif request.target == "sonarr":
                sonarr().delete_series(external)
                remote_reset = True
        except Exception as exc:
            # заявку отменяем даже если сервис недоступен, иначе кнопка
            # «Отменить» не сработает при лежащем Radarr/Sonarr
            log.warning(
                "cancel request %s: %s: %s", request.id, type(exc).__name__, exc
            )
    request.status = "cancelled"
    request.updated_at = utcnow()
    db.add(
        Event(
            request_id=request.id,
            status="cancelled",
            payload_json={"target": request.target, "remote_reset": remote_reset},
        )
    )
    db.commit()
    db.refresh(request)
    cache.invalidate_service("radarr")
    cache.invalidate_service("sonarr")
    title = db.get(Title, request.title_id)
    if title is not None:
        _invalidate_card(title.tmdb_id, title.media_type)
        try:
            from . import diagnostics

            diagnostics.resolve_title(db, title.tmdb_id, title.media_type)
        except Exception:
            log.warning("failed to resolve diagnostics", exc_info=True)
    return request


def delete_cancelled(db: Session, request: MediaRequest) -> None:
    """Убрать отменённую заявку вместе с историей событий.

    Удаляем только `cancelled`: активную заявку сначала отменяют, чтобы
    Radarr/Sonarr сняли фильм или сериал с мониторинга. `events` ссылаются
    на заявку без каскада, поэтому чистим их вручную.
    """
    if request.status != "cancelled":
        raise ValueError("сначала отмените заявку")
    title = db.get(Title, request.title_id)
    # загрузки из паков живут дольше заявки: отвязываем, но не удаляем
    db.execute(
        update(PackDownload)
        .where(PackDownload.request_id == request.id)
        .values(request_id=None)
    )
    db.execute(delete(Event).where(Event.request_id == request.id))
    db.delete(request)
    db.commit()
    if title is not None:
        _invalidate_card(title.tmdb_id, title.media_type)


def plan(media_type: str = "movie") -> RequestPlan:
    settings = get_settings()
    target = (
        "jellyseerr"
        if (settings.jellyseerr_url and settings.jellyseerr_api_key)
        else ("radarr" if media_type == "movie" else "sonarr")
    )
    client = radarr() if media_type == "movie" else sonarr()
    try:
        indexers = client.indexer_names()
    except Exception:
        indexers = []
    qualities = []
    if media_type != "movie":
        qualities.append(
            {
                "id": "720p",
                "label": "720p",
                "profile": client.quality_profile_name(
                    int(
                        getattr(settings, "sonarr_quality_profile_720p_id", 0)
                        or settings.sonarr_quality_profile_id
                    )
                ),
            }
        )
    qualities += [
        {
            "id": "1080p",
            "label": "1080p",
            "profile": client.quality_profile_name(
                settings.radarr_quality_profile_id
                if media_type == "movie"
                else settings.sonarr_quality_profile_id
            ),
        },
        {
            "id": "4k",
            "label": "4K",
            "profile": client.quality_profile_name(
                settings.radarr_quality_profile_4k_id
                if media_type == "movie"
                else settings.sonarr_quality_profile_4k_id
            ),
        },
    ]
    return RequestPlan(
        target=target,
        quality=qualities[0]["profile"],
        indexers=indexers,
        audio="русская озвучка — приоритет при выборе релиза",
        qualities=qualities,
    )


_UNSET = object()


def _pending_movie_infos(
    entries: list[tuple[MediaRequest, Title]],
) -> dict[int, dict[str, Any] | None]:
    """Статус и даты релиза Radarr для заявок, которые ждут релиза.

    Страница «Загрузки» опрашивает `/api/downloads/pending` каждые 10 с, а
    холодный кэш `movie_info` — это отдельный HTTP-запрос к Radarr на каждый
    фильм. Последовательный обход 15 заявок занимал секунды, поэтому тянем
    их параллельно одним пулом.
    """
    ids = {
        int(title.tmdb_id)
        for row, title in entries
        if title.tmdb_id
        and row.target == "radarr"
        and row.status in ("requested", "searching")
        and title.media_type == "movie"
    }
    if not ids:
        return {}
    client = radarr()
    if not client.enabled:
        return {}
    infos: dict[int, dict[str, Any] | None] = {}
    with ThreadPoolExecutor(max_workers=min(6, len(ids))) as pool:
        futures = {
            pool.submit(client.movie_info, tmdb_id): tmdb_id for tmdb_id in ids
        }
        for future in as_completed(futures):
            tmdb_id = futures[future]
            try:
                infos[tmdb_id] = future.result()
            except Exception:
                infos[tmdb_id] = None
    return infos


def pending(db: Session, limit: int = 20) -> list[dict[str, Any]]:
    """Заявки, которые ждут релиза: их ещё нет в очереди Radarr/Sonarr."""
    rows = db.scalars(
        select(MediaRequest)
        .where(MediaRequest.status.in_(("requested", "searching")))
        .order_by(MediaRequest.created_at.desc())
        .limit(limit)
    ).all()
    entries: list[tuple[MediaRequest, Title]] = []
    for row in rows:
        title = db.get(Title, row.title_id)
        if title is not None:
            entries.append((row, title))
    infos = _pending_movie_infos(entries)
    items: list[dict[str, Any]] = []
    for row, title in entries:
        tmdb_id = int(title.tmdb_id or 0)
        prefetched = tmdb_id in infos
        waiting, digital, in_cinemas = (
            _waiting_release(title, row, movie_info=infos[tmdb_id])
            if prefetched
            else _waiting_release(title, row)
        )
        items.append(
            {
                "id": row.id,
                "title": title.title,
                "media_type": title.media_type,
                "tmdb_id": title.tmdb_id,
                "target": row.target,
                "since": row.created_at,
                "waiting_release": waiting,
                "digital_release": digital,
                "in_cinemas": in_cinemas,
            }
        )
    items.extend(_pending_series(db, items, limit))
    items.sort(key=lambda item: item["since"], reverse=True)
    return items


def _pending_series(
    db: Session, known: list[dict[str, Any]], limit: int
) -> list[dict[str, Any]]:
    """Сериалы, запрошенные напрямую в Sonarr (без строки MediaRequest)."""
    from ..models import SeriesFollow
    from . import downloads
    from .sonarr import sonarr

    rows = db.scalars(
        select(SeriesFollow)
        .where(SeriesFollow.sonarr_id.isnot(None))
        .order_by(SeriesFollow.created_at.desc())
        .limit(limit)
    ).all()
    if not rows:
        return []
    try:
        info = {
            int(item["id"]): item
            for item in sonarr().all_series()
            if item.get("id")
        }
    except Exception:
        return []
    if not info:
        return []
    active = downloads.active_series_ids()
    seen = {(item["tmdb_id"], item["media_type"]) for item in known}
    result: list[dict[str, Any]] = []
    for row in rows:
        key = (row.tmdb_id, "tv")
        if key in seen:
            continue
        series = info.get(int(row.sonarr_id or 0))
        if not series or int(row.sonarr_id or 0) in active:
            continue
        total = files = 0
        for season in series.get("seasons") or []:
            if not season.get("monitored"):
                continue
            stats = season.get("statistics") or {}
            total += int(stats.get("episodeCount") or 0)
            files += int(stats.get("episodeFileCount") or 0)
        if not total or files >= total:
            continue
        result.append(
            {
                "id": f"series-{row.sonarr_id}",
                "title": series.get("title") or row.title,
                "media_type": "tv",
                "tmdb_id": row.tmdb_id,
                "target": "sonarr",
                "since": row.created_at,
                "waiting_release": False,
                "digital_release": None,
                "in_cinemas": None,
            }
        )
    return result


def download_for(request: MediaRequest, title: Title | None) -> dict[str, Any] | None:
    if title is None or request.status != "downloading":
        return None
    key = make_key("status", "download", request.id)
    ttl = max(5, min(get_settings().status_poll_interval, 60))

    def load() -> dict[str, Any] | None:
        if request.target == "radarr":
            return downloads.for_movie(title.tmdb_id)
        if request.target == "sonarr":
            try:
                series_id = int(str(request.external_id))
            except (TypeError, ValueError):
                return None
            return downloads.for_series(series_id)
        return None

    try:
        return cache.get_or_load("status", key, ttl, load)
    except Exception:
        return None


def _waiting_release(
    title: Title | None,
    request: MediaRequest,
    movie_info: dict[str, Any] | None | object = _UNSET,
) -> tuple[bool, str | None, str | None]:
    """Radarr не начнёт поиск, пока у фильма нет цифрового релиза."""
    if title is None or request.target != "radarr":
        return False, None, None
    if request.status not in ("requested", "searching"):
        return False, None, None
    if title.media_type != "movie":
        return False, None, None
    try:
        info = (
            radarr().movie_info(title.tmdb_id)
            if movie_info is _UNSET
            else movie_info
        )
    except Exception:
        return False, None, None
    if not info or info.get("hasFile"):
        return False, None, None
    status = str(info.get("status") or "").lower()
    digital = info.get("digitalRelease") or info.get("physicalRelease")
    waiting = status in ("incinemas", "announced", "tba") and not digital
    return waiting, digital, info.get("inCinemas")


def to_out(db: Session, request: MediaRequest) -> RequestOut:
    title = db.get(Title, request.title_id)
    waiting, digital, in_cinemas = _waiting_release(title, request)
    return RequestOut(
        id=request.id,
        title_id=request.title_id,
        title=title.title if title else None,
        target=request.target,
        external_id=request.external_id,
        status=request.status,
        quality=request.quality,
        progress=PROGRESS.get(request.status, 0.0),
        download=download_for(request, title),
        waiting_release=waiting,
        digital_release=digital,
        in_cinemas=in_cinemas,
        created_at=request.created_at,
        updated_at=request.updated_at,
    )


def events_for(db: Session, request_id: str) -> list[dict[str, Any]]:
    rows = db.scalars(
        select(Event).where(Event.request_id == request_id).order_by(Event.created_at)
    ).all()
    return [
        {"status": row.status, "created_at": row.created_at, "payload": row.payload_json}
        for row in rows
    ]
