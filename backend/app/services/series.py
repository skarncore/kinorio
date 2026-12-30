"""Подписки на сериалы: Sonarr + наша база.

Сезоны скачиваются выборочно, новые серии приходят через `monitor: future`
в Sonarr, а наша таблица хранит состояние сезонов и факт слежения.
"""

from __future__ import annotations

import logging
import time
from difflib import SequenceMatcher
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..cache import cache, make_key
from ..config import get_settings
from ..http import UpstreamError
from ..models import SeriesFollow, Title
from ..quality import meets_quality
from ..utils import utcnow
from .jellyfin import jellyfin, library_item
from .library import sync_title
from .sonarr import sonarr
from .tmdb import tmdb

log = logging.getLogger(__name__)

QUALITIES = ("720p", "1080p", "4k")
QUALITY_RANK = {"720p": 1, "1080p": 2, "4k": 3}


def profile_id(quality: str) -> int:
    settings = get_settings()
    if quality == "720p":
        return int(
            getattr(settings, "sonarr_quality_profile_720p_id", 0)
            or settings.sonarr_quality_profile_id
        )
    if quality == "4k":
        return int(settings.sonarr_quality_profile_4k_id)
    return int(settings.sonarr_quality_profile_id)


def _view(
    row: SeriesFollow,
    *,
    library: dict[Any, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    if library is None:
        actual = library_quality(row.tmdb_id)
    else:
        actual = _quality_from_library(library, row.tmdb_id)
    return {
        "tmdb_id": row.tmdb_id,
        "title": row.title,
        "year": row.year,
        "quality": row.quality,
        "library_quality": actual,
        "upgrade": bool(actual) and not meets_quality(row.quality, actual),
        "follow": row.follow,
        "sonarr_id": row.sonarr_id,
        "seasons": list(row.seasons_json or []),
    }


def _quality_from_library(
    library: dict[Any, dict[str, Any]], tmdb_id: int
) -> str | None:
    item = library_item(library, tmdb_id, "tv") or {}
    return str(item.get("quality") or "") or None


def library_quality(tmdb_id: int) -> str | None:
    """Фактическое качество сериала в медиатеке (Jellyfin, по высоте кадра)."""
    try:
        return _quality_from_library(jellyfin().library(), tmdb_id)
    except Exception:
        log.warning("jellyfin library lookup failed for series %s", tmdb_id, exc_info=True)
        return None


def _row(db: Session, user_id: str, tmdb_id: int) -> SeriesFollow | None:
    return db.scalar(
        select(SeriesFollow).where(
            SeriesFollow.user_id == user_id, SeriesFollow.tmdb_id == int(tmdb_id)
        )
    )


def _episodes_ready(client, sonarr_id: int, attempts: int = 5) -> list[dict[str, Any]]:
    """После добавления сериала Sonarr создаёт серии не мгновенно.

    Без ожидания список пустой, мониторинг серий не включается и поиск
    уходит в пустоту — именно из-за этого «запрошено, но не качается».
    """
    for index in range(attempts):
        episodes = client.episodes(sonarr_id)
        if episodes:
            return episodes
        if index + 1 < attempts:
            time.sleep(1.5)
    return []


TVDB_CONFIRM_MESSAGE = (
    "Не удалось автоматически сопоставить сериал с TVDB. "
    "Выберите подходящий вариант — после подтверждения сериал добавится в Sonarr."
)
TVDB_NO_CANDIDATES_MESSAGE = (
    "В TVDB не нашлось подходящего сериала. Добавить в Sonarr нельзя."
)
# Sonarr lookup по названию возвращает и явно чужие результаты (например,
# Colorful для «Цветняшек»); оставляем только похожие по названию.
TVDB_CANDIDATE_MIN_SIMILARITY = 0.5


class TvdbConfirmationRequired(Exception):
    """TMDb не дал TVDB ID, а Sonarr lookup не дал однозначного совпадения."""

    def __init__(self, candidates: list[dict[str, Any]]):
        self.candidates = candidates
        self.message = TVDB_CONFIRM_MESSAGE if candidates else TVDB_NO_CANDIDATES_MESSAGE
        super().__init__(self.message)


def _candidate_view(item: dict[str, Any]) -> dict[str, Any] | None:
    try:
        tvdb_id = int(item.get("tvdbId") or 0)
    except (TypeError, ValueError):
        tvdb_id = 0
    if tvdb_id <= 0:
        return None
    try:
        year = int(item["year"]) if item.get("year") else None
    except (TypeError, ValueError):
        year = None
    try:
        tmdb_id = int(item["tmdbId"]) if item.get("tmdbId") else None
    except (TypeError, ValueError):
        tmdb_id = None
    return {
        "tvdb_id": tvdb_id,
        "title": str(item.get("title") or ""),
        "year": year,
        "tmdb_id": tmdb_id,
    }


def _title_similarity(left: str, right: str) -> float:
    a = (left or "").strip().lower().replace("ё", "е")
    b = (right or "").strip().lower().replace("ё", "е")
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, a, b).ratio()


def _lookup_tvdb_candidates(
    client, tmdb_id: int, title: Title
) -> list[dict[str, Any]]:
    """Кандидаты из Sonarr lookup по названию (и оригиналу, если пусто).

    Совпадение tmdbId здесь не требуется: TVDB часто хранит другую
    привязку TMDb (например, Sealook 438604 → TMDb 219266), поэтому выбор
    оставляем пользователю.
    """
    terms: list[str] = []
    name = (title.title or "").strip()
    if name:
        terms.append(f"{name} {title.year}".strip() if title.year else name)
    original = (title.original_title or "").strip()
    if original and original.lower() != name.lower():
        terms.append(f"{original} {title.year}".strip() if title.year else original)

    result: list[dict[str, Any]] = []
    seen: set[int] = set()
    for index, term in enumerate(terms):
        items = client.lookup(term) or []
        added = 0
        for item in items:
            view = _candidate_view(item)
            if view is None or view["tvdb_id"] in seen:
                continue
            seen.add(view["tvdb_id"])
            result.append(view)
            added += 1
        # оригинальное название спрашиваем только если основной запрос пуст
        if index == 0 and result:
            break
        if index == 0 and not added and len(terms) == 1:
            break

    target_names = [
        name
        for name in ((title.title or "").strip(), (title.original_title or "").strip())
        if name
    ]
    target_year = title.year

    def similarity(candidate: dict[str, Any]) -> float:
        return max(
            (_title_similarity(name, candidate["title"]) for name in target_names),
            default=0.0,
        )

    relevant = [
        candidate
        for candidate in result
        if similarity(candidate) >= TVDB_CANDIDATE_MIN_SIMILARITY
    ]

    def sort_key(candidate: dict[str, Any]) -> tuple[float, int, str]:
        score = round(similarity(candidate), 3)
        year_diff = (
            abs((candidate["year"] or 0) - target_year)
            if target_year and candidate.get("year")
            else 9999
        )
        return (-score, year_diff, candidate["title"].lower())

    relevant.sort(key=sort_key)
    return relevant[:10]


def _resolve_tvdb_id(
    client,
    tmdb_id: int,
    title: Title,
    confirmed_tvdb_id: int | None,
) -> int:
    if confirmed_tvdb_id is not None:
        if confirmed_tvdb_id <= 0:
            raise UpstreamError(
                "sonarr", "некорректный TVDB ID", status=422
            )
        candidates = _lookup_tvdb_candidates(client, tmdb_id, title)
        if not any(
            candidate["tvdb_id"] == int(confirmed_tvdb_id) for candidate in candidates
        ):
            raise UpstreamError(
                "sonarr",
                "Выбранный TVDB ID не найден среди кандидатов Sonarr",
                status=422,
            )
        return int(confirmed_tvdb_id)

    exact = client.lookup(f"tmdb:{int(tmdb_id)}") or []
    for item in exact:
        try:
            item_tmdb = int(item.get("tmdbId") or 0)
            item_tvdb = int(item.get("tvdbId") or 0)
        except (TypeError, ValueError):
            continue
        if item_tmdb == int(tmdb_id) and item_tvdb > 0:
            return item_tvdb

    raise TvdbConfirmationRequired(_lookup_tvdb_candidates(client, tmdb_id, title))


def request_series(
    db: Session,
    *,
    user_id: str,
    tmdb_id: int,
    quality: str = "1080p",
    seasons: list[int] | None = None,
    episodes: list[dict[str, int]] | None = None,
    follow: bool = True,
    new_only: bool = False,
    confirmed_tvdb_id: int | None = None,
) -> dict[str, Any]:
    """Добавить сериал в Sonarr и запомнить подписку."""
    settings = get_settings()
    if quality not in QUALITIES:
        raise ValueError(f"unknown quality '{quality}'")
    selected = sorted({int(number) for number in (seasons or []) if int(number) > 0})
    pairs = sorted(
        {
            (int(item.get("season") or 0), int(item.get("episode") or 0))
            for item in (episodes or [])
            if int(item.get("season") or 0) > 0 and int(item.get("episode") or 0) > 0
        }
    )
    if pairs:
        selected = sorted({season for season, _episode in pairs})

    title = db.scalar(
        select(Title).where(
            Title.tmdb_id == int(tmdb_id), Title.media_type == "tv"
        )
    )
    if title is None:
        bundle = tmdb().title_bundle(int(tmdb_id), media_type="tv")
        title = sync_title(db, bundle["movie"])
        db.commit()

    if new_only:
        selected = []
        pairs = []
    elif not selected:
        try:
            info = tmdb().details(int(tmdb_id), media_type="tv")
            numbers = [
                int(item.get("number") or 0)
                for item in info.get("seasons_info") or []
            ]
        except UpstreamError:
            numbers = []
        numbers = sorted(number for number in numbers if number > 0)
        selected = [numbers[-1]] if numbers else [1]

    tvdb_id: int | None = None
    sonarr_id: int | None = None
    available_seasons: list[int] | None = None
    if not settings.is_mock:
        client = sonarr()
        tvdb_id = title.tvdb_id
        if tvdb_id is None:
            external = tmdb().external_ids(int(tmdb_id), "tv")
            tvdb_id = int(external.get("tvdb_id") or 0) or None
        if tvdb_id is None:
            tvdb_id = _resolve_tvdb_id(client, int(tmdb_id), title, confirmed_tvdb_id)
        title.tvdb_id = int(tvdb_id)
        existing = client.find_by_tvdb(tvdb_id)
        # При выборе сезонов Sonarr добавляем с monitor=all: иначе уже
        # вышедшие серии остаются без мониторинга (monitor=future), и качать
        # нечего. Точечные серии и «только новые» — по-прежнему future.
        monitor_mode = "future" if (new_only or pairs) else "all"
        if existing:
            sonarr_id = int(existing["id"])
        else:
            response = client.add_series(
                {
                    "tmdb_id": int(tmdb_id),
                    "tvdb_id": tvdb_id,
                    "title": title.title,
                    "year": title.year,
                },
                quality_profile_id=profile_id(quality),
                seasons=selected or None,
                monitor=monitor_mode,
                # стартовый поиск при добавлении: RSS видит только свежие
                # раздачи и не находит то, что вышло раньше. Исключение —
                # «только новые»: там искать нечего.
                search=not new_only,
            )
            sonarr_id = int(response.get("id") or 0) or None
        if sonarr_id:
            detail = client.series_detail(sonarr_id)
            episodes = _episodes_ready(client, sonarr_id)
            # Нумерация сезонов в TMDb и TVDB/Sonarr часто не совпадает:
            # например, у «Sealook» TMDb делит 25 серий на 2 сезона, а TVDB
            # держит один. Нельзя мониторить несуществующий в Sonarr сезон:
            # иначе серии не включаются и загрузка не начинается.
            seasons_in_detail = {
                int(season.get("seasonNumber") or 0)
                for season in (detail or {}).get("seasons") or []
                if int(season.get("seasonNumber") or 0) > 0
            }
            seasons_in_episodes = {
                int(episode.get("seasonNumber") or 0)
                for episode in episodes
                if int(episode.get("seasonNumber") or 0) > 0
            }
            actual_seasons = sorted(seasons_in_detail | seasons_in_episodes)
            if actual_seasons:
                available_seasons = actual_seasons
                if not new_only and selected:
                    mapped = [number for number in selected if number in actual_seasons]
                    if not mapped:
                        mapped = [actual_seasons[-1]]
                        log.info(
                            "series request: seasons %s missing in Sonarr for %s, using %s",
                            selected,
                            tmdb_id,
                            mapped,
                        )
                    selected = mapped
            if isinstance(detail, dict):
                wanted_profile = profile_id(quality)
                if wanted_profile and int(detail.get("qualityProfileId") or 0) != wanted_profile:
                    # повторный запрос с другим качеством должен менять профиль,
                    # иначе Sonarr ищет по старому потолку
                    detail["qualityProfileId"] = wanted_profile
                detail["monitored"] = True
                for season in detail.get("seasons") or []:
                    number = int(season.get("seasonNumber") or 0)
                    # при выборе отдельных эпизодов сезон целиком не мониторим
                    season["monitored"] = False if pairs else number in selected
                client.update_series(detail)
            if pairs:
                wanted = {
                    (int(item.get("seasonNumber") or 0), int(item.get("episodeNumber") or 0)): int(
                        item.get("id") or 0
                    )
                    for item in episodes
                }
                ids = [wanted[pair] for pair in pairs if pair in wanted and wanted[pair]]
                if ids:
                    client.monitor_episodes(ids, True)
                    client.search_episodes(ids)
            else:
                for number in selected:
                    # флаг сезона сам по себе не включает серии — без этого
                    # Sonarr ищет по нулю серий и ничего не качает
                    ids = [
                        int(item["id"])
                        for item in episodes
                        if int(item.get("seasonNumber") or 0) == number
                        and item.get("id")
                    ]
                    if ids:
                        client.monitor_episodes(ids, True)
                    try:
                        client.search_season(sonarr_id, number)
                    except UpstreamError:
                        log.warning(
                            "season search failed for %s/%s", tmdb_id, number
                        )

    row = _row(db, user_id, int(tmdb_id))
    by_season: dict[int, list[int]] = {}
    for season, episode in pairs:
        by_season.setdefault(season, []).append(episode)
    seasons_json = [
        {
            "season": number,
            "state": "selected",
            **(
                {"episodes": sorted(by_season[number])}
                if number in by_season
                else {}
            ),
        }
        for number in selected
    ]
    if row is None:
        row = SeriesFollow(
            user_id=user_id,
            tmdb_id=int(tmdb_id),
            tvdb_id=tvdb_id,
            sonarr_id=sonarr_id,
            title=title.title,
            year=title.year,
            quality=quality,
            follow=bool(follow),
            seasons_json=seasons_json,
        )
        db.add(row)
    else:
        row.tvdb_id = tvdb_id or row.tvdb_id
        row.sonarr_id = sonarr_id or row.sonarr_id
        row.title = title.title
        row.year = title.year
        row.quality = quality
        row.follow = bool(follow)
        if new_only:
            # «только новое» меняет слежение, но не сбрасывает выбранные сезоны
            pass
        else:
            merged = {
                int(item.get("season") or 0): dict(item)
                for item in row.seasons_json or []
            }
            for item in seasons_json:
                merged[int(item["season"])] = item
            if available_seasons:
                # не оставляем в подписке сезоны, которых нет в Sonarr
                merged = {
                    number: item
                    for number, item in merged.items()
                    if number in available_seasons
                }
            row.seasons_json = [merged[key] for key in sorted(merged)]
    row.updated_at = utcnow()
    db.commit()
    db.refresh(row)
    return _view(row)


def download_episode(
    db: Session,
    *,
    user_id: str,
    tmdb_id: int,
    season: int,
    episode: int,
    quality: str = "1080p",
    confirmed_tvdb_id: int | None = None,
) -> dict[str, Any]:
    """Включить одну серию: мониторинг эпизода и поиск в Sonarr.

    Слежение за новыми сезонами не включаем и уже включённые сезоны не
    трогаем — меняется только флаг мониторинга у выбранной серии.
    """
    settings = get_settings()
    if quality not in QUALITIES:
        raise ValueError(f"unknown quality '{quality}'")
    season = int(season)
    episode = int(episode)
    if season <= 0 or episode <= 0:
        raise ValueError("season and episode must be positive")

    title = db.scalar(
        select(Title).where(
            Title.tmdb_id == int(tmdb_id), Title.media_type == "tv"
        )
    )
    if title is None:
        bundle = tmdb().title_bundle(int(tmdb_id), media_type="tv")
        title = sync_title(db, bundle["movie"])
        db.commit()

    tvdb_id: int | None = None
    sonarr_id: int | None = None
    if not settings.is_mock:
        client = sonarr()
        tvdb_id = title.tvdb_id
        if tvdb_id is None:
            external = tmdb().external_ids(int(tmdb_id), "tv")
            tvdb_id = int(external.get("tvdb_id") or 0) or None
        if tvdb_id is None:
            tvdb_id = _resolve_tvdb_id(client, int(tmdb_id), title, confirmed_tvdb_id)
        title.tvdb_id = int(tvdb_id)
        existing = client.find_by_tvdb(tvdb_id)
        if existing:
            sonarr_id = int(existing["id"])
        else:
            response = client.add_series(
                {
                    "tmdb_id": int(tmdb_id),
                    "tvdb_id": tvdb_id,
                    "title": title.title,
                    "year": title.year,
                },
                quality_profile_id=profile_id(quality),
                seasons=None,
                monitor="none",
                search=False,
            )
            sonarr_id = int(response.get("id") or 0) or None
        if sonarr_id:
            wanted = {
                (
                    int(item.get("seasonNumber") or 0),
                    int(item.get("episodeNumber") or 0),
                ): int(item.get("id") or 0)
                for item in client.episodes(sonarr_id)
            }
            episode_id = wanted.get((season, episode))
            if not episode_id:
                raise UpstreamError(
                    "sonarr",
                    f"серия S{season:02d}E{episode:02d} не найдена в Sonarr",
                    status=404,
                )
            client.monitor_episodes([episode_id], True)
            client.search_episodes([episode_id])

    row = _row(db, user_id, int(tmdb_id))
    if row is None:
        row = SeriesFollow(
            user_id=user_id,
            tmdb_id=int(tmdb_id),
            tvdb_id=tvdb_id,
            sonarr_id=sonarr_id,
            title=title.title,
            year=title.year,
            quality=quality,
            follow=False,
            seasons_json=[
                {"season": season, "state": "selected", "episodes": [episode]}
            ],
        )
        db.add(row)
    else:
        row.sonarr_id = sonarr_id or row.sonarr_id
        row.tvdb_id = tvdb_id or row.tvdb_id
        seasons = [dict(item) for item in row.seasons_json or []]
        current = next(
            (item for item in seasons if int(item.get("season") or 0) == season),
            None,
        )
        if current is None:
            seasons.append(
                {"season": season, "state": "selected", "episodes": [episode]}
            )
        elif "episodes" in current:
            # сезон выбран частично — добавляем серию к списку
            current["episodes"] = sorted(
                {int(number) for number in current.get("episodes") or []} | {episode}
            )
            current["state"] = "selected"
        # сезон выбран целиком — отдельных серий не храним
        row.seasons_json = seasons
    row.updated_at = utcnow()
    db.commit()
    db.refresh(row)
    return {**_view(row), "episode": {"season": season, "episode": episode}}


def resume_point(tmdb_id: int) -> dict[str, Any] | None:
    """Сезон и серия, на которых остановился просмотр.

    Сначала ищем недосмотренную серию (0 < прогресс < 1), иначе — последнюю
    просмотренную. По этому сезону страница и раскрывает аккордеон.
    """
    states = jellyfin().series_episodes(int(tmdb_id))
    # LastPlayedDate после POST UserData у Jellyfin может быть пустым,
    # поэтому при равных датах выбираем более позднюю серию по номеру.
    best: tuple[tuple[str, int, int], int, int, float] | None = None
    for key, state in states.items():
        try:
            season_text, episode_text = str(key).split(":")
            season, episode = int(season_text), int(episode_text)
        except (ValueError, AttributeError):
            continue
        progress = float(state.get("progress") or 0)
        if not 0 < progress < 1:
            continue
        last = str(state.get("last_played") or "")
        order = (last, season, episode)
        if best is None or order > best[0]:
            best = (order, season, episode, progress)

    if best is None:
        for key, state in states.items():
            if not state.get("watched"):
                continue
            try:
                season_text, episode_text = str(key).split(":")
                season, episode = int(season_text), int(episode_text)
            except (ValueError, AttributeError):
                continue
            last = str(state.get("last_played") or "")
            order = (last, season, episode)
            if best is None or order > best[0]:
                best = (order, season, episode, 1.0)

    if best is None:
        return None
    return {"season": best[1], "episode": best[2], "progress": best[3]}


def sonarr_files(db: Session, tmdb_id: int) -> set[tuple[int, int]]:
    """Серии, у которых уже есть файл в Sonarr: (сезон, серия).

    Нужен как запасной источник, когда Jellyfin ещё не проиндексировал
    сериал или недоступен.
    """
    if get_settings().is_mock:
        return set()
    row = db.scalar(
        select(SeriesFollow)
        .where(
            SeriesFollow.tmdb_id == int(tmdb_id),
            SeriesFollow.sonarr_id.isnot(None),
        )
        .limit(1)
    )
    if row is None or not row.sonarr_id:
        return set()
    sonarr_id = int(row.sonarr_id)

    def load() -> list[str]:
        try:
            episodes = sonarr().episodes(sonarr_id)
        except UpstreamError:
            return []
        return [
            f"{int(item.get('seasonNumber') or 0)}:{int(item.get('episodeNumber') or 0)}"
            for item in episodes
            if item.get("hasFile")
        ]

    try:
        data = cache.get_or_load(
            "sonarr", make_key("sonarr", "episode-files", sonarr_id), 120, load
        )
    except Exception:
        return set()
    result: set[tuple[int, int]] = set()
    for item in data or []:
        try:
            season, episode = str(item).split(":")
            result.add((int(season), int(episode)))
        except ValueError:
            continue
    return result


def sonarr_episodes(db: Session, tmdb_id: int) -> list[dict[str, Any]]:
    """Серии из Sonarr: сезон, номер, название, дата выхода, наличие файла.

    Нужно, когда разбивка сезонов у Sonarr и TMDb расходится (аниме: TMDb
    склеивает курсы в один сезон, Sonarr делит по годам).
    """
    if get_settings().is_mock:
        return []
    row = db.scalar(
        select(SeriesFollow)
        .where(
            SeriesFollow.tmdb_id == int(tmdb_id),
            SeriesFollow.sonarr_id.isnot(None),
        )
        .limit(1)
    )
    if row is None or not row.sonarr_id:
        return []
    sonarr_id = int(row.sonarr_id)

    def load() -> list[dict[str, Any]]:
        try:
            episodes = sonarr().episodes(sonarr_id)
        except UpstreamError:
            return []
        result: list[dict[str, Any]] = []
        for item in episodes:
            season = int(item.get("seasonNumber") or 0)
            number = int(item.get("episodeNumber") or 0)
            if season <= 0 or number <= 0:
                continue
            air = str(item.get("airDateUtc") or item.get("airDate") or "")
            result.append(
                {
                    "season": season,
                    "episode": number,
                    "title": str(item.get("title") or ""),
                    "air_date": air[:10] or None,
                    "has_file": bool(item.get("hasFile")),
                }
            )
        return result

    try:
        data = cache.get_or_load(
            "sonarr", make_key("sonarr", "episode-list", sonarr_id), 120, load
        )
    except Exception:
        return []
    return [item for item in data or [] if isinstance(item, dict)]


def set_follow(
    db: Session, *, user_id: str, tmdb_id: int, follow: bool
) -> dict[str, Any] | None:
    row = _row(db, user_id, int(tmdb_id))
    if row is None:
        return None
    row.follow = bool(follow)
    row.updated_at = utcnow()
    if row.sonarr_id and not get_settings().is_mock:
        try:
            detail = sonarr().series_detail(int(row.sonarr_id))
            if isinstance(detail, dict):
                detail["monitored"] = bool(follow)
                sonarr().update_series(detail)
        except UpstreamError:
            log.warning("follow toggle: sonarr unavailable for %s", row.tmdb_id)
    db.commit()
    db.refresh(row)
    return _view(row)


def cancel_request(db: Session, *, user_id: str, sonarr_id: int) -> bool:
    """Отменить сериал, запрошенный напрямую в Sonarr.

    У таких заявок нет строки MediaRequest: сериал добавляется из карточки,
    а в «Загрузках» висит синтетический id `series-<sonarr_id>`. Снимаем
    сериал с мониторинга (файлы не трогаем) и удаляем подписку.

    Подписку удаляем, а не оставляем с `sonarr_id=None`: иначе карточка
    считает сериал отслеживаемым, прячет выбор качества и кнопку запроса,
    а «Состояние сериала» рисует несуществующий поиск (0 из ? серий).
    """
    row = db.scalar(
        select(SeriesFollow).where(
            SeriesFollow.user_id == user_id,
            SeriesFollow.sonarr_id == int(sonarr_id),
        )
    )
    if row is None:
        return False
    if not get_settings().is_mock:
        try:
            sonarr().delete_series(int(sonarr_id))
        except UpstreamError:
            # подписку снимаем даже при недоступном Sonarr: иначе кнопка
            # «Отменить» не сработает, как и у фильмов
            log.warning("cancel series %s: sonarr unavailable", sonarr_id)
    db.delete(row)
    db.commit()
    cache.invalidate_service("sonarr")
    cache.invalidate_service("home")
    return True


def list_follows(db: Session, user_id: str) -> list[dict[str, Any]]:
    rows = db.scalars(
        select(SeriesFollow)
        .where(SeriesFollow.user_id == user_id)
        .order_by(SeriesFollow.updated_at.desc())
    ).all()
    # медиатеку читаем один раз на список: раньше каждая строка делала
    # отдельный поход за кэшем Jellyfin
    try:
        library: dict[Any, dict[str, Any]] | None = jellyfin().library()
    except Exception:
        log.warning("jellyfin library lookup failed for follows", exc_info=True)
        library = {}
    # До 1.32.15 отмена оставляла строку с sonarr_id=None и follow=False.
    # Такие строки не показываем: для карточки это «не отслеживается»,
    # повторный запрос переиспользует строку и заново заполнит sonarr_id.
    return [
        _view(row, library=library)
        for row in rows
        if row.sonarr_id is not None or row.follow
    ]


def set_quality(
    db: Session, *, user_id: str, tmdb_id: int, quality: str
) -> dict[str, Any] | None:
    """Сменить целевое качество сериала, в том числе у активной заявки.

    Без этого у запрошенного сериала не было способа поднять профиль:
    чипы качества показывались только до первого запроса, а Sonarr
    продолжал искать по старому потолку.
    """
    if quality not in QUALITIES:
        raise ValueError(f"unknown quality '{quality}'")
    row = _row(db, user_id, int(tmdb_id))
    if row is None:
        return None
    if row.quality == quality:
        return _view(row)

    if not get_settings().is_mock and row.sonarr_id:
        client = sonarr()
        detail = client.series_detail(int(row.sonarr_id))
        if isinstance(detail, dict) and detail.get("id"):
            wanted = profile_id(quality)
            if wanted and int(detail.get("qualityProfileId") or 0) != wanted:
                # повторный запрос с другим качеством должен менять профиль,
                # иначе Sonarr продолжит искать по старому потолку
                detail["qualityProfileId"] = wanted
                client.update_series(detail)
            if QUALITY_RANK.get(quality, 0) > QUALITY_RANK.get(row.quality, 0):
                try:
                    client.search_series(int(row.sonarr_id))
                except UpstreamError:
                    log.warning("quality search failed for %s", tmdb_id)
        cache.invalidate_service("sonarr")

    row.quality = quality
    row.updated_at = utcnow()
    db.commit()
    db.refresh(row)
    return _view(row)


def _state(total: int, with_file: int, monitored: bool, downloading: bool) -> str:
    if total == 0:
        return "missing"
    if with_file >= total:
        return "downloaded"
    if downloading:
        return "downloading"
    if with_file > 0:
        return "missing"
    if monitored:
        return "selected"
    return "deleted"


def _queue_stats(sonarr_id: int | None) -> dict[str, Any]:
    empty = {
        "count": 0,
        "size": 0.0,
        "sizeleft": 0.0,
        "speed": None,
        "eta_seconds": None,
        "progress": 0.0,
    }
    if not sonarr_id or get_settings().is_mock:
        return empty
    try:
        from . import downloads

        items = downloads.series_queue(int(sonarr_id))
    except Exception:
        return empty
    if not items:
        return empty
    size = sum(float(item.get("size") or 0) for item in items)
    left = sum(float(item.get("sizeleft") or 0) for item in items)
    speed = sum(float(item.get("speed") or 0) for item in items) or None
    eta = int(left / speed) if speed and left > 0 else None
    return {
        "count": len(items),
        "size": size,
        "sizeleft": left,
        "speed": speed,
        "eta_seconds": eta,
        "progress": round(max(0.0, min(1.0, (size - left) / size)), 4) if size else 0.0,
    }


def _finish_view(row: SeriesFollow, seasons: list[dict[str, Any]]) -> dict[str, Any]:
    actual = library_quality(row.tmdb_id)
    ordered = sorted(seasons, key=lambda item: int(item.get("season") or 0))
    # прогресс считаем по сезонам, за которыми следим
    tracked = [item for item in ordered if item.get("monitored")] or ordered
    episodes_total = sum(int(item.get("episodes") or 0) for item in tracked)
    with_file = sum(int(item.get("with_file") or 0) for item in tracked)
    size_bytes = sum(int(item.get("size_bytes") or 0) for item in tracked)
    queue = _queue_stats(row.sonarr_id)
    if episodes_total and with_file >= episodes_total:
        state = "available"
    elif queue["count"]:
        state = "downloading"
    elif any(item.get("monitored") for item in ordered):
        state = "searching"
    else:
        state = "requested"
    return {
        "tmdb_id": row.tmdb_id,
        "follow": row.follow,
        "quality": row.quality,
        "library_quality": actual,
        "upgrade": bool(actual) and not meets_quality(row.quality, actual),
        "seasons": ordered,
        "totals": {
            "episodes": episodes_total,
            "with_file": with_file,
            "size_bytes": size_bytes,
        },
        "queue": queue,
        "state": state,
    }


def seasons_view(db: Session, *, user_id: str, tmdb_id: int) -> dict[str, Any] | None:
    row = _row(db, user_id, int(tmdb_id))
    if row is None:
        return None
    stored = {int(item.get("season") or 0): item for item in row.seasons_json or []}
    if not row.sonarr_id or get_settings().is_mock:
        return _finish_view(
            row,
            [
                {
                    "season": number,
                    "state": item.get("state") or "selected",
                    "episodes": 0,
                    "selected_episodes": list(item.get("episodes") or []),
                    "with_file": 0,
                    "monitored": item.get("state") != "deleted",
                    "size_bytes": 0,
                }
                for number, item in sorted(stored.items())
            ],
        )

    client = sonarr()
    detail = client.series_detail(int(row.sonarr_id)) or {}
    episodes = client.episodes(int(row.sonarr_id))
    by_season: dict[int, list[dict[str, Any]]] = {}
    for episode in episodes:
        number = int(episode.get("seasonNumber") or 0)
        by_season.setdefault(number, []).append(episode)

    seasons: list[dict[str, Any]] = []
    for season in detail.get("seasons") or []:
        number = int(season.get("seasonNumber") or 0)
        if number <= 0:
            continue
        stats = season.get("statistics") or {}
        total = int(stats.get("totalEpisodeCount") or 0)
        with_file = int(stats.get("episodeFileCount") or 0)
        monitored = bool(season.get("monitored"))
        size = sum(
            int(((episode.get("episodeFile") or {}).get("size")) or 0)
            for episode in by_season.get(number, [])
        )
        downloading = any(
            str((episode.get("episodeFile") or {}).get("path") or "") == ""
            and episode.get("hasFile") is False
            and episode.get("monitored")
            for episode in by_season.get(number, [])
        )
        seasons.append(
            {
                "season": number,
                "state": _state(total, with_file, monitored, downloading),
                "episodes": total,
                "with_file": with_file,
                "monitored": monitored,
                "size_bytes": size,
            }
        )

    return _finish_view(row, seasons)


def set_season_monitor(
    db: Session, *, user_id: str, tmdb_id: int, season: int, monitored: bool
) -> dict[str, Any] | None:
    """Включить или снять мониторинг сезона в Sonarr.

    Включение сразу мониторит все серии сезона и запускает поиск:
    иначе Sonarr ищет по нулю серий и ничего не качает.
    """
    row = _row(db, user_id, int(tmdb_id))
    if row is None:
        return None
    season = int(season)
    if not get_settings().is_mock and row.sonarr_id:
        try:
            sonarr().set_season_monitored(int(row.sonarr_id), season, bool(monitored))
        except UpstreamError as exc:
            raise UpstreamError("sonarr", exc.message, status=exc.status) from exc
    seasons = [dict(item) for item in row.seasons_json or []]
    current = next(
        (item for item in seasons if int(item.get("season") or 0) == season), None
    )
    if current is None:
        if monitored:
            seasons.append({"season": season, "state": "selected"})
    else:
        current["state"] = "selected" if monitored else "deleted"
        current.pop("episodes", None)
    row.seasons_json = seasons
    row.updated_at = utcnow()
    db.commit()
    return seasons_view(db, user_id=user_id, tmdb_id=tmdb_id)


def delete_season(
    db: Session, *, user_id: str, tmdb_id: int, season: int
) -> dict[str, Any]:
    """Снять мониторинг сезона и удалить его файлы.

    Мониторинг снимается ДО удаления, иначе Sonarr сочтёт файлы
    пропавшими и скачает их заново.
    """
    row = _row(db, user_id, int(tmdb_id))
    if row is None:
        raise ValueError("follow not found")
    if get_settings().is_mock or not row.sonarr_id:
        row.seasons_json = [
            {**item, "state": "deleted"}
            if int(item.get("season") or 0) == int(season)
            else item
            for item in row.seasons_json or []
        ]
        row.updated_at = utcnow()
        db.commit()
        return {"season": int(season), "deleted_files": 0}

    client = sonarr()
    detail = client.series_detail(int(row.sonarr_id))
    if not isinstance(detail, dict):
        raise UpstreamError("sonarr", "сериал не найден в Sonarr", status=404)
    for item in detail.get("seasons") or []:
        if int(item.get("seasonNumber") or 0) == int(season):
            item["monitored"] = False
    client.update_series(detail)

    deleted = 0
    for episode in client.episodes(int(row.sonarr_id)):
        if int(episode.get("seasonNumber") or 0) != int(season):
            continue
        file_id = int((episode.get("episodeFile") or {}).get("id") or 0)
        if not file_id:
            continue
        client.delete_episode_file(file_id)
        deleted += 1

    row.seasons_json = [
        {**item, "state": "deleted"}
        if int(item.get("season") or 0) == int(season)
        else item
        for item in row.seasons_json or []
    ]
    row.updated_at = utcnow()
    db.commit()
    return {"season": int(season), "deleted_files": deleted}
