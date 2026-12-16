"""Фоновые задачи сериалов: автоснятие мониторинга и новые сезоны."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from sqlalchemy import select

from ..cache import cache, make_key
from ..config import get_settings
from ..db import session_scope
from ..http import UpstreamError
from ..models import MediaRequest, SeriesFollow, Title
from . import notify
from .sonarr import sonarr
from .tmdb import tmdb

log = logging.getLogger(__name__)


def auto_unmonitor() -> int:
    """Снять мониторинг полностью скачанных завершённых сезонов.

    Иначе после удаления файлов Sonarr сочтёт их пропавшими и скачает
    заново. Сезон, который ещё выходит, не трогаем.
    """
    settings = get_settings()
    if settings.is_mock:
        return 0
    now = datetime.now(timezone.utc).isoformat()
    changed = 0
    with session_scope() as db:
        rows = db.scalars(
            select(SeriesFollow).where(SeriesFollow.sonarr_id.isnot(None))
        ).all()
        client = sonarr()
        for row in rows:
            if not row.sonarr_id:
                continue
            try:
                detail = client.series_detail(int(row.sonarr_id))
                episodes = client.episodes(int(row.sonarr_id))
            except UpstreamError:
                continue
            if not isinstance(detail, dict):
                continue
            by_season: dict[int, list[dict]] = {}
            for episode in episodes:
                number = int(episode.get("seasonNumber") or 0)
                by_season.setdefault(number, []).append(episode)
            dirty = False
            for season in detail.get("seasons") or []:
                number = int(season.get("seasonNumber") or 0)
                if number <= 0 or not season.get("monitored"):
                    continue
                items = by_season.get(number) or []
                if not items or not all(item.get("hasFile") for item in items):
                    continue
                last = max(str(item.get("airDateUtc") or "") for item in items)
                if not last or last > now:
                    continue
                season["monitored"] = False
                dirty = True
            if dirty:
                try:
                    client.update_series(detail)
                    changed += 1
                except UpstreamError:
                    log.warning("auto-unmonitor failed for %s", row.tmdb_id)
    return changed


def episode_label(pairs: list[tuple[int, int]]) -> str:
    """«S02E03» для одной серии, «сезон 2, серии 3–8» для пака."""
    pairs = sorted({(int(season), int(number)) for season, number in pairs})
    if not pairs:
        return ""
    if len(pairs) == 1:
        season, number = pairs[0]
        return f"S{season:02d}E{number:02d}"
    seasons = {season for season, _ in pairs}
    if len(seasons) == 1:
        season = seasons.pop()
        numbers = [number for _, number in pairs]
        if numbers == list(range(numbers[0], numbers[0] + len(numbers))):
            return f"сезон {season}, серии {numbers[0]}–{numbers[-1]}"
        return f"сезон {season}, серии {', '.join(str(n) for n in numbers)}"
    return f"сезоны {min(seasons)}–{max(seasons)}"


def files_label(count: int) -> str:
    mod10 = count % 10
    mod100 = count % 100
    if mod10 == 1 and mod100 != 11:
        return f"{count} файл"
    if 2 <= mod10 <= 4 and not 12 <= mod100 <= 14:
        return f"{count} файла"
    return f"{count} файлов"


def import_files_line(events: list[dict[str, Any]]) -> str | None:
    """Вторая строка уведомления: имя файла или папка пака с числом файлов."""
    paths = [
        str((event.get("data") or {}).get("droppedPath") or "").replace("\\", "/")
        for event in events
    ]
    paths = [path for path in paths if path]
    if not paths:
        return None
    if len(paths) == 1:
        return paths[0].rsplit("/", 1)[-1]
    folders = {path.rsplit("/", 1)[0] for path in paths if "/" in path}
    if len(folders) == 1:
        folder = next(iter(folders)).rsplit("/", 1)[-1]
        return f"{folder} · {files_label(len(paths))}"
    return files_label(len(paths))


# Паки импортируются сериями подряд; недельные серии приходят с разрывом в дни
IMPORT_MERGE_WINDOW = timedelta(minutes=30)


def group_imports(
    events: list[dict[str, Any]],
    *,
    season_of: Callable[[dict[str, Any]], int] | None = None,
    window: timedelta = IMPORT_MERGE_WINDOW,
) -> list[list[dict[str, Any]]]:
    """Импортированные серии по одному паку: один пак — одно уведомление.

    Сезон-пак Sonarr присылает отдельной записью на каждую серию, поэтому
    без группировки получается уведомление на каждую серию.

    Сначала группируем по `downloadId`. У импорта вручную или сканированием
    папки поле пустое: тогда серии одного сезона, пришедшие подряд (разрыв
    не больше `window`), считаем одним паком. Серии, вышедшие в разные дни,
    так не склеиваются — по подписке уведомление придёт на каждую.
    """
    by_download: dict[str, list[dict[str, Any]]] = {}
    batches: list[dict[str, Any]] = []
    for event in events:
        if str(event.get("eventType") or "") != "downloadFolderImported":
            continue
        download = str(event.get("downloadId") or "")
        if download:
            by_download.setdefault(download, []).append(event)
            continue
        season = int(season_of(event)) if season_of else 0
        date = _event_date(event)
        if not season or date is None:
            batches.append({"season": 0, "date": date, "events": [event]})
            continue
        for batch in batches:
            if batch["season"] != season or batch["date"] is None:
                continue
            if abs((date - batch["date"]).total_seconds()) <= window.total_seconds():
                batch["events"].append(event)
                batch["date"] = max(date, batch["date"])
                break
        else:
            batches.append({"season": season, "date": date, "events": [event]})
    return list(by_download.values()) + [batch["events"] for batch in batches]


def _event_date(event: dict[str, Any]) -> datetime | None:
    raw = str(event.get("date") or "")
    if not raw:
        return None
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
    return parsed


def _event_pair(
    client: Any, event: dict[str, Any], memo: dict[int, tuple[int, int]]
) -> tuple[int, int]:
    """Сезон и серия события истории Sonarr.

    Sonarr v3 в истории отдаёт только `episodeId`: объекта `episode` там нет,
    поэтому номер дочитываем из `/api/v3/episode/{id}` и кэшируем на прогон.
    """
    episode = event.get("episode") or {}
    season = int(episode.get("seasonNumber") or 0)
    number = int(episode.get("episodeNumber") or 0)
    if season or number:
        return season, number
    episode_id = int(event.get("episodeId") or 0)
    if not episode_id:
        return 0, 0
    if episode_id not in memo:
        info = client.episode(episode_id) or {}
        memo[episode_id] = (
            int(info.get("seasonNumber") or 0),
            int(info.get("episodeNumber") or 0),
        )
    return memo[episode_id]


def _series_targets(db: Any, default_user_id: str) -> list[dict[str, Any]]:
    """Сериалы для уведомлений: подписки + заявки на сериал.

    Заявка не создаёт подписку, но пользователь всё равно ждёт «добавлено
    в медиатеку» — поэтому заявки тоже участвуют.
    """
    follows = db.scalars(
        select(SeriesFollow).where(
            SeriesFollow.follow.is_(True), SeriesFollow.sonarr_id.isnot(None)
        )
    ).all()
    targets: list[dict[str, Any]] = [
        {
            "user_id": row.user_id,
            "tmdb_id": row.tmdb_id,
            "sonarr_id": int(row.sonarr_id),
            "title": row.title,
            "since": None,
        }
        for row in follows
    ]
    seen = {target["sonarr_id"] for target in targets}
    rows = db.execute(
        select(MediaRequest, Title)
        .join(Title, Title.id == MediaRequest.title_id)
        .where(
            MediaRequest.target == "sonarr",
            MediaRequest.status.in_(("requested", "searching", "downloading", "available")),
        )
        .order_by(MediaRequest.created_at.desc())
    ).all()
    for request, title in rows:
        try:
            series_id = int(str(request.external_id or ""))
        except (TypeError, ValueError):
            continue
        if series_id in seen:
            continue
        seen.add(series_id)
        targets.append(
            {
                "user_id": default_user_id,
                "tmdb_id": title.tmdb_id,
                "sonarr_id": series_id,
                "title": title.title,
                "since": request.created_at,
            }
        )
    return targets


def notify_new_episodes() -> int:
    """Уведомления по истории Sonarr: одна запись «добавлено» на пак или серию."""
    settings = get_settings()
    if settings.is_mock:
        return 0
    client = sonarr()
    sent = 0
    with session_scope() as db:
        for target in _series_targets(
            db, getattr(settings, "default_user_id", "")
        ):
            try:
                history = client.history(int(target["sonarr_id"]))
            except UpstreamError:
                continue
            # отдельный namespace: cache.invalidate_service("sonarr")
            # вызывается при любом действии с заявками/паками и стирал маркер,
            # после чего старые импорты уходили в уведомления повторно.
            key = make_key("sonarr-seen", "history", int(target["sonarr_id"]))
            cached = cache.get(key)
            newest = int(cached) if isinstance(cached, int) else None
            if newest is None:
                since = target.get("since")
                if since is None:
                    # подписка: первый запуск только запоминает хвост
                    newest = max(
                        (int(event.get("id") or 0) for event in history), default=0
                    )
                    cache.set("sonarr-seen", key, newest, 30 * 86400)
                    continue
                # заявка: старое до её создания не шлём, но импорт после —
                # да, иначе первое уведомление теряется
                newest = max(
                    (
                        int(event.get("id") or 0)
                        for event in history
                        if (date := _event_date(event)) is not None and date <= since
                    ),
                    default=0,
                )

            fresh = [event for event in history if int(event.get("id") or 0) > newest]
            memo: dict[int, tuple[int, int]] = {}
            for group in group_imports(
                fresh,
                season_of=lambda event: _event_pair(client, event, memo)[0],
            ):
                pairs = []
                for event in group:
                    season, number = _event_pair(client, event, memo)
                    if season or number:
                        pairs.append((season, number))
                label = episode_label(pairs)
                text = f"✅ Добавлено в медиатеку: {target['title']}"
                if label:
                    text += f" — {label}"
                files_line = import_files_line(group)
                if files_line:
                    text += f"\n{files_line}"
                season = pairs[0][0] if pairs else None
                notify.send(
                    db,
                    user_id=target["user_id"],
                    kind="download_done",
                    text=text,
                    payload={
                        "tmdb_id": target["tmdb_id"],
                        "media_type": "tv",
                        "season": season,
                        "episodes": [number for _, number in sorted(set(pairs))],
                    },
                )
                sent += 1

            newest = max(
                [newest] + [int(event.get("id") or 0) for event in fresh],
                default=newest,
            )
            cache.set("sonarr-seen", key, newest, 30 * 86400)
    return sent


MISSING_SEARCH_TTL = 12 * 3600


def search_missing() -> int:
    """Догоняющий поиск: наблюдаемые серии без файлов и без загрузки.

    Нужен, когда стартовый поиск при добавлении сериала не сработал или
    релиз вышел позже: RSS видит только свежие раздачи и такие серии не
    находит. Повторяем не чаще раза в 12 часов на сериал.
    """
    settings = get_settings()
    if settings.is_mock:
        return 0
    client = sonarr()
    try:
        queue = client.queue()
    except UpstreamError:
        queue = []
    busy = {
        int(item.get("seriesId") or 0)
        for item in queue
        if int(item.get("seriesId") or 0) > 0
    }
    found = 0
    with session_scope() as db:
        rows = db.scalars(
            select(SeriesFollow).where(
                SeriesFollow.follow.is_(True), SeriesFollow.sonarr_id.isnot(None)
            )
        ).all()
        for row in rows:
            series_id = int(row.sonarr_id or 0)
            if not series_id or series_id in busy:
                continue
            key = make_key("sonarr", "missing-search", str(series_id))
            if cache.contains(key):
                continue
            try:
                episodes = client.episodes(series_id)
            except UpstreamError:
                continue
            missing = [
                item
                for item in episodes
                if item.get("monitored") and not item.get("hasFile")
            ]
            if not missing:
                continue
            try:
                client.command(
                    {"name": "MissingEpisodeSearch", "seriesId": series_id}
                )
            except UpstreamError:
                continue
            cache.set("sonarr", key, True, MISSING_SEARCH_TTL)
            log.info(
                "missing search: series=%s, серий без файла %s",
                series_id,
                len(missing),
            )
            found += 1
    return found


def check_new_seasons() -> int:
    """Проверить TMDb на новые сезоны и включить их в Sonarr."""
    settings = get_settings()
    if settings.is_mock:
        return 0
    client = sonarr()
    found = 0
    with session_scope() as db:
        rows = db.scalars(
            select(SeriesFollow).where(
                SeriesFollow.follow.is_(True), SeriesFollow.sonarr_id.isnot(None)
            )
        ).all()
        for row in rows:
            try:
                info = tmdb().details(int(row.tmdb_id), media_type="tv")
            except UpstreamError:
                continue
            numbers = {
                int(item.get("number") or 0)
                for item in info.get("seasons_info") or []
            }
            numbers = {number for number in numbers if number > 0}
            known = {int(item.get("season") or 0) for item in row.seasons_json or []}
            new = sorted(numbers - known)
            if not new:
                continue

            try:
                client.command(
                    {"name": "RefreshSeries", "seriesId": int(row.sonarr_id)}
                )
                detail = client.series_detail(int(row.sonarr_id)) or {}
            except UpstreamError:
                continue

            existing = {
                int(season.get("seasonNumber") or 0)
                for season in detail.get("seasons") or []
            }
            added = [number for number in new if number in existing]
            if added:
                for season in detail.get("seasons") or []:
                    if int(season.get("seasonNumber") or 0) in added:
                        season["monitored"] = True
                try:
                    client.update_series(detail)
                except UpstreamError:
                    pass
                for number in added:
                    try:
                        client.search_season(int(row.sonarr_id), number)
                        try:
                            from .auto_search import mark_title_search

                            mark_title_search("tv", int(row.tmdb_id))
                        except Exception:
                            log.warning("failed to mark season search", exc_info=True)
                    except UpstreamError:
                        pass
                row.seasons_json = list(row.seasons_json or []) + [
                    {"season": number, "state": "selected"} for number in added
                ]

            latest = max(new)
            if latest > int(row.last_seen_season or 0):
                row.last_seen_season = latest
                notify.send(
                    db,
                    user_id=row.user_id,
                    kind="series_season",
                    text=(
                        f"🆕 Новый сезон: {row.title} — сезон {latest} "
                        "добавлен в Sonarr."
                    ),
                    payload={
                        "tmdb_id": row.tmdb_id,
                        "media_type": "tv",
                        "season": latest,
                    },
                )
            found += 1
            db.commit()
    return found
