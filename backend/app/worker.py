from __future__ import annotations

import logging
from datetime import datetime

from .config import get_settings
from .http import UpstreamError

log = logging.getLogger(__name__)

_scheduler = None
_preview_schedule: tuple[int, int] | None = None


def _load_runtime_settings() -> None:
    """Подхватить настройки, сохранённые в интерфейсе (runtime_overrides).

    Они лежат в БД: токен бота, chat id, профили качества, адрес Jellyfin и
    прочее. API делает это при старте (`main.py`), а воркер — отдельный
    процесс, и без явного вызова он работает на значениях из `.env`. Из-за
    этого уведомления молча не уходили в Telegram: `telegram_notifications`
    оставался `False`, а `.env` содержит пустой токен-плейсхолдер.
    """
    from .runtime_settings import load_overrides

    try:
        load_overrides()
    except Exception:
        log.warning("failed to load runtime settings", exc_info=True)



def downloads_sync() -> None:
    """Синхронизировать историю загрузок без открытой страницы «Загрузки».

    Уведомления «добавлено в медиатеку» по фильмам рождаются в
    `downloads.sync_history`, а вызывал её только роутер `/api/downloads`.
    Пока страницу не открыли, сообщение не уходило: у Radarr нет своего
    задания, которое бы это делало.
    """
    from .db import session_scope
    from .services import downloads

    try:
        with session_scope() as db:
            downloads.sync_history(db, downloads.active())
    except Exception:
        log.warning("downloads sync failed", exc_info=True)


def _parse_preview_time(value: str | None) -> tuple[int, int]:
    try:
        hour, minute = (int(part) for part in (value or "").split(":"))
    except (ValueError, AttributeError):
        return 2, 30
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return 2, 30
    return hour, minute


def previews_plan() -> None:
    """Ночная сверка медиатеки и очереди превью-клипов (D-108).

    Сам ffmpeg живёт в отдельном preview-контейнере: здесь только читаем
    Jellyfin API и обновляем задания в `title_previews`.
    """
    # настройку могли переключить в интерфейсе после старта воркера
    _load_runtime_settings()
    if not get_settings().preview_enabled:
        return
    from .db import session_scope
    from .services import previews

    try:
        with session_scope() as db:
            previews.plan_library(db)
    except Exception:
        log.warning("previews plan failed", exc_info=True)


def reschedule_calendar(hour: int, minute: int) -> bool:
    """Перепланировать суточный обход после смены времени в настройках."""
    if _scheduler is None:
        return False
    try:
        _scheduler.reschedule_job(
            "calendar_release_checks",
            trigger="cron",
            hour=hour,
            minute=minute,
            timezone="Europe/Moscow",
        )
        return True
    except Exception:
        log.exception("failed to reschedule calendar check")
        return False


def reschedule_previews(hour: int, minute: int) -> bool:
    """Перепланировать ночную сборку превью после смены времени в настройках."""
    global _preview_schedule
    if _scheduler is None:
        return False
    try:
        _scheduler.reschedule_job(
            "previews_plan",
            trigger="cron",
            hour=hour,
            minute=minute,
            timezone="Europe/Moscow",
        )
        _preview_schedule = (hour, minute)
        return True
    except Exception:
        log.exception("failed to reschedule previews plan")
        return False


def sync_preview_schedule() -> None:
    """Подхватить смену времени сборки превью из настроек без рестарта."""
    global _preview_schedule
    _load_runtime_settings()
    wanted = _parse_preview_time(get_settings().preview_build_time)
    if _preview_schedule == wanted:
        return
    if _scheduler is None:
        _preview_schedule = wanted
        return
    try:
        _scheduler.reschedule_job(
            "previews_plan",
            trigger="cron",
            hour=wanted[0],
            minute=wanted[1],
            timezone="Europe/Moscow",
        )
        _preview_schedule = wanted
    except Exception:
        log.exception("failed to sync previews schedule")


def backfill_anime(limit: int = 100) -> None:
    """Досчитать язык оригинала и признак аниме у старых тайтлов (D-083).

    Флаг ставится при синке карточки; записи, созданные до миграции, добираем
    небольшими порциями — 84 тайтла не должны превращаться в залп по TMDb.
    """
    import time

    from sqlalchemy import select

    from .db import SessionLocal
    from .models import Title
    from .services.library import sync_title
    from .services.tmdb import tmdb

    with SessionLocal() as db:
        rows = db.scalars(
            select(Title).where(Title.original_language.is_(None)).limit(limit)
        ).all()
        if not rows:
            return
        updated = 0
        for title in rows:
            try:
                movie = tmdb().details(int(title.tmdb_id), title.media_type)
                # force: свежие на вид записи без флага иначе пропускаются
                sync_title(db, movie, force=True)
                db.commit()
                updated += 1
            except UpstreamError as exc:
                if getattr(exc, "status", None) == 404:
                    # TMDb не знает этот id (удалён или его никогда не было):
                    # помечаем запись, иначе она возвращается в выборку каждый
                    # запуск и засоряет лог трейсбеками
                    title.original_language = "und"
                    db.commit()
                    log.info(
                        "anime backfill: tmdb %s отсутствует, запись помечена",
                        title.tmdb_id,
                    )
                else:
                    log.warning("anime backfill failed for %s: %s", title.tmdb_id, exc)
                    db.rollback()
            except Exception:
                log.warning("anime backfill failed for %s", title.tmdb_id, exc_info=True)
                db.rollback()
            time.sleep(0.2)
        log.info("anime backfill: %s of %s titles", updated, len(rows))


def start_worker():
    """Optional APScheduler worker: refresh request statuses and purge cache."""
    global _scheduler
    _load_runtime_settings()
    from apscheduler.schedulers.background import BackgroundScheduler
    from sqlalchemy import select

    from .cache import cache
    from .db import session_scope
    from .models import MediaRequest
    from .services.requests import OPEN_STATES, refresh

    settings = get_settings()
    scheduler = BackgroundScheduler(timezone="UTC")

    def refresh_requests() -> None:
        """Статусы заявок: один снимок Radarr/Sonarr на весь проход.

        Раньше на каждую заявку было два HTTP-запроса, проход не влезал в
        минуту, планировщик пропускал запуски и статусы «залипали».
        """
        from .models import Title
        from .quality import meets_quality
        from .services.radarr import radarr
        from .services.requests import apply_status, refresh
        from .services.sonarr import sonarr

        with session_scope() as db:
            rows = db.scalars(
                select(MediaRequest).where(MediaRequest.status.in_(OPEN_STATES))
            ).all()
            if not rows:
                return
            radarr_snapshot: dict = {}
            sonarr_map: dict[int, str] = {}
            try:
                radarr_snapshot = radarr().snapshot()
            except Exception:
                log.warning("radarr statuses failed", exc_info=True)
            try:
                sonarr_map = sonarr().statuses()
            except Exception:
                log.warning("sonarr statuses failed", exc_info=True)
            became_available = False
            for row in rows:
                title = db.get(Title, row.title_id)
                if title is None:
                    continue
                new_status: str | None = None
                if row.target == "radarr":
                    info = radarr_snapshot.get(int(title.tmdb_id))
                    if info:
                        new_status = str(info.get("status") or "")
                        if new_status == "available" and not meets_quality(
                            row.quality, info.get("quality")
                        ):
                            new_status = "upgrading"
                elif row.target == "sonarr":
                    try:
                        series_id = int(str(row.external_id))
                    except (TypeError, ValueError):
                        series_id = 0
                    new_status = sonarr_map.get(series_id)
                if new_status is None:
                    # снимок не дал ответа — обычный путь по одной заявке
                    try:
                        refresh(db, row)
                    except Exception:
                        log.exception("request refresh failed for %s", row.id)
                    continue
                previous = row.status
                try:
                    apply_status(db, row, new_status, refresh_library=False)
                except Exception:
                    log.exception("request refresh failed for %s", row.id)
                    continue
                if previous != "available" and new_status == "available":
                    became_available = True
            if became_available:
                try:
                    from .services.jellyfin import jellyfin

                    jellyfin().refresh_library()
                except Exception:
                    log.warning("jellyfin refresh failed after statuses", exc_info=True)

    def check_calendar() -> None:
        from .services.calendar_checks import run_pass

        run_pass()

    def check_iptv() -> None:
        from .services.iptv_checks import run_pass

        run_pass()

    def refresh_iptv_guide() -> None:
        from .services import iptv

        try:
            iptv.guide()
        except Exception:
            log.warning("iptv guide refresh failed", exc_info=True)

    def series_auto_unmonitor() -> None:
        from .services.series_checks import auto_unmonitor

        auto_unmonitor()

    def series_new_episodes() -> None:
        from .services.series_checks import notify_new_episodes

        notify_new_episodes()

    def series_new_seasons() -> None:
        from .services.series_checks import check_new_seasons, search_missing

        check_new_seasons()
        search_missing()

    def check_indexer() -> None:
        from .services.indexer_watch import check_now

        check_now()

    def apply_indexer_schedule() -> None:
        from .services.indexer_watch import apply_schedule

        apply_schedule()

    def sync_watch_progress() -> None:
        from .services.watch import sync

        sync()

    def packs_consider() -> None:
        from .services.packs import consider_due

        consider_due()

    def packs_poll() -> None:
        from .services.packs import poll

        poll()

    def import_unparsed() -> None:
        from .services.queue_import import import_unparsed as run

        run()

    def sonarr_import() -> None:
        from .services.sonarr_import import import_blocked

        import_blocked()

    def pending_recheck() -> None:
        from .services.auto_search import recheck_pending

        recheck_pending()

    def queue_guard() -> None:
        from .services.queue_guard import run

        run()

    def file_guard() -> None:
        from .services.file_guard import run

        run()

    def auto_search_apply() -> None:
        from .services.auto_search import apply_cached

        apply_cached()

    def upgrade_search() -> None:
        from .services.upgrade_search import run

        run()

    def service_checks() -> None:
        from .services.service_checks import run

        run()

    def public_ip_monitor() -> None:
        from .services.public_ip import run

        run()

    def purge_cache() -> None:
        removed = cache.purge_expired()
        if removed:
            log.info("purged %s expired cache rows", removed)

    def refresh_home_feed() -> None:
        from .services import calendar_feed, title_feed
        from .services.home_feed import warm

        warm()
        # карточки первых тайтлов собираем заранее, чтобы открытие было быстрым
        title_feed.warm_trending()
        calendar_feed.warm()

    def warm_library_cards() -> None:
        from .services import title_feed

        # вся медиатека: карточки из медиатеки открываются мгновенно,
        # фоном и с паузой — TMDb идёт через прокси
        title_feed.warm_library()

    scheduler.add_job(
        refresh_requests,
        "interval",
        seconds=settings.status_poll_interval,
        id="refresh_requests",
        max_instances=1,
    )
    scheduler.add_job(purge_cache, "interval", minutes=30, id="purge_cache", max_instances=1)
    try:
        hour, minute = (int(part) for part in settings.release_check_time.split(":"))
    except (ValueError, AttributeError):
        hour, minute = 3, 30
    scheduler.add_job(
        check_iptv,
        "interval",
        minutes=settings.iptv_check_interval_minutes,
        id="iptv_stream_checks",
        max_instances=1,
    )
    scheduler.add_job(
        series_auto_unmonitor,
        "interval",
        minutes=30,
        id="series_auto_unmonitor",
        max_instances=1,
    )
    scheduler.add_job(
        check_indexer,
        "interval",
        minutes=30,
        id="indexer_availability",
        max_instances=1,
    )
    scheduler.add_job(
        apply_indexer_schedule,
        "interval",
        minutes=5,
        id="indexer_schedule",
        max_instances=1,
    )
    scheduler.add_job(
        sync_watch_progress,
        "interval",
        minutes=15,
        id="watch_progress_sync",
        max_instances=1,
    )
    scheduler.add_job(
        series_new_episodes,
        "interval",
        minutes=15,
        id="series_new_episodes",
        max_instances=1,
    )
    scheduler.add_job(
        series_new_seasons,
        "interval",
        hours=6,
        id="series_new_seasons",
        max_instances=1,
    )
    scheduler.add_job(
        refresh_iptv_guide,
        "interval",
        hours=12,
        id="iptv_epg_refresh",
        max_instances=1,
    )
    scheduler.add_job(
        refresh_home_feed,
        "interval",
        minutes=max(5, settings.home_feed_refresh_minutes),
        id="home_feed_refresh",
        max_instances=1,
    )
    scheduler.add_job(
        packs_consider,
        "interval",
        seconds=60,
        id="packs_consider",
        max_instances=1,
    )
    scheduler.add_job(
        packs_poll,
        "interval",
        seconds=60,
        id="packs_poll",
        max_instances=1,
    )
    scheduler.add_job(
        import_unparsed,
        "interval",
        minutes=10,
        id="import_unparsed",
        max_instances=1,
    )
    scheduler.add_job(
        queue_guard,
        "interval",
        minutes=2,
        id="queue_guard",
        max_instances=1,
    )
    scheduler.add_job(
        file_guard,
        "interval",
        minutes=30,
        id="file_guard",
        max_instances=1,
    )
    scheduler.add_job(
        sonarr_import,
        "interval",
        minutes=10,
        id="sonarr_import",
        max_instances=1,
    )
    scheduler.add_job(
        downloads_sync,
        "interval",
        seconds=max(30, settings.status_poll_interval),
        id="downloads_sync",
        max_instances=1,
    )
    scheduler.add_job(
        check_calendar,
        "cron",
        hour=hour,
        minute=minute,
        timezone="Europe/Moscow",
        id="calendar_release_checks",
        max_instances=1,
    )
    scheduler.add_job(
        auto_search_apply,
        "interval",
        minutes=15,
        id="auto_search_apply",
        max_instances=1,
    )
    # Апгрейды (1080p → 4K у фильмов, 720p → 1080p у сериалов) ищем ночью:
    # проход идёт в индексаторы с паузой, днём это мешало бы обычным поискам
    # и другим проходам.
    scheduler.add_job(
        upgrade_search,
        "cron",
        hour=4,
        minute=10,
        timezone="Europe/Moscow",
        id="upgrade_search",
        max_instances=1,
    )
    # Карточки всей медиатеки собираем раз в сутки: обход TMDb идёт с паузой,
    # чтобы после ночи любая карточка из медиатеки открывалась сразу.
    scheduler.add_job(
        warm_library_cards,
        "cron",
        hour=5,
        minute=30,
        timezone="Europe/Moscow",
        id="library_card_warmup",
        max_instances=1,
    )
    # Очередь превью-клипов: ночью обходим медиатеку Jellyfin и обновляем
    # задания; нарезает их отдельный preview-контейнер с ffmpeg (D-108).
    global _preview_schedule
    preview_hour, preview_minute = _parse_preview_time(settings.preview_build_time)
    _preview_schedule = (preview_hour, preview_minute)
    scheduler.add_job(
        previews_plan,
        "cron",
        hour=preview_hour,
        minute=preview_minute,
        timezone="Europe/Moscow",
        id="previews_plan",
        max_instances=1,
    )
    scheduler.add_job(
        sync_preview_schedule,
        "interval",
        seconds=60,
        id="previews_schedule_sync",
        max_instances=1,
    )
    scheduler.add_job(
        service_checks,
        "interval",
        minutes=30,
        id="service_checks",
        max_instances=1,
    )
    scheduler.add_job(
        public_ip_monitor,
        "interval",
        minutes=max(1, settings.public_ip_check_minutes),
        id="public_ip_monitor",
        max_instances=1,
    )
    try:
        recheck_hour, recheck_minute = (
            int(part) for part in settings.pending_recheck_time.split(":")
        )
    except (ValueError, AttributeError):
        recheck_hour, recheck_minute = 5, 0
    scheduler.add_job(
        pending_recheck,
        "cron",
        hour=recheck_hour,
        minute=recheck_minute,
        timezone="Europe/Moscow",
        id="pending_recheck",
        max_instances=1,
    )
    scheduler.add_job(
        backfill_anime,
        "interval",
        minutes=2,
        id="anime_backfill",
        max_instances=1,
    )
    scheduler.start()
    _scheduler = scheduler
    log.info("worker started at %s", datetime.utcnow().isoformat())
    return scheduler


if __name__ == "__main__":  # pragma: no cover - container entrypoint
    import threading

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    from .logging_utils import install_file_logging, install_log_redaction

    install_log_redaction()
    install_file_logging("worker")
    start_worker()
    threading.Event().wait()
