from __future__ import annotations

import re
from datetime import timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import IndexerEvent, MediaRequest, Title
from ..utils import utcnow

# Диагностика «Почему не скачалось?» относится только к заявкам, которые
# ещё не закрыты успешно и не отменены. Фоновая проверка календаря и карточек
# не должна плодить ошибки поиска для тайтлов, которые пользователь не
# запрашивал, и для уже скачанных релизов.
HIDDEN_REQUEST_STATUSES = ("available", "cancelled")


def has_relevant_request(db: Session, tmdb_id: int, media_type: str) -> bool:
    title_id = db.scalar(
        select(Title.id).where(
            Title.tmdb_id == int(tmdb_id), Title.media_type == media_type
        )
    )
    if title_id is None:
        return False
    status = db.scalar(
        select(MediaRequest.status)
        .where(MediaRequest.title_id == title_id)
        .order_by(MediaRequest.created_at.desc())
        .limit(1)
    )
    return status is not None and status not in HIDDEN_REQUEST_STATUSES

REASONS: dict[str, dict[str, Any]] = {
    "no_results": {
        "title": "Индексатор не нашёл релиз",
        "why": "По этому названию не было ни одной раздачи или все отсеялись до проверки качества.",
        "actions": [
            "Prowlarr → Indexers: включите индексатор и нажмите Test.",
            "Проверьте, что у индексатора включены категории фильмов/сериалов.",
            "Если включён «Search freeleech only» — попробуйте выключить.",
            "Если фильм вручную находится на индексаторе, а Radarr его не видит — включите профиль «Фильмы: только Q» (movie_q_only) для этого индексатора.",
            "Если сериал использует формат «Сезон: 2 / Серии: 1-8» — включите профиль «Сериалы: русская озвучка» (tv_ru).",
        ],
        "settings": [
            ("Prowlarr", "Enable", "включён"),
            ("Prowlarr", "Categories", "Movies / TV"),
            ("Prowlarr", "Search freeleech only", "выключено"),
        ],
    },
    "audio_not_found": {
        "title": "Нет релиза с нужной озвучкой",
        "why": "Раздачи есть, но ни одна не прошла проверку русской озвучки.",
        "actions": [
            "Разрешите больше типов озвучки в Настройки → Загрузки.",
            "Добавьте студии, которые реально есть на ваших индексаторах.",
            "Если нужен только lossless — временно разрешите AC3/DD+.",
        ],
        "settings": [
            ("CinePick", "Типы озвучки", "dub, mvo, dvo"),
            ("CinePick", "Только lossless", "выключено"),
        ],
    },
    "title_mismatch": {
        "title": "Релизы есть, но название не сопоставилось",
        "why": "Индексатор вернул раздачи, но CinePick не смог связать их с фильмом или сериалом.",
        "actions": [
            "Откройте Настройки → Индексаторы → нужный индексатор → Изменить и выберите профиль CinePick.",
            "Фильмы: «Фильмы по названию» — CinePick переписывает русское название в «English Title (Year)».",
            "Сериалы: «Сериалы: двуязычные» — берётся латинская часть из «Русское / English».",
            "После смены профиля нажмите «Повторить поиск».",
        ],
        "settings": [],
    },
    "quality_mismatch": {
        "title": "Релизы не проходят по качеству",
        "why": "Найденные раздачи ниже целевого качества или не совпали по разрешению/HDR.",
        "actions": [
            "Снизьте целевое качество на шаг (например, 4K → 1080p).",
            "Разрешите больше источников: WEB-DL, WEBRip, HDTV, BDRip.",
        ],
        "settings": [
            ("CinePick", "Целевое качество", "1080p"),
            ("CinePick", "Источники", "web-dl, webrip, hdtv, bdrip"),
        ],
    },
    "quality_unknown": {
        "title": "Качество релиза не распознано",
        "why": "Релиз есть, но CinePick не смог надёжно определить разрешение или звук.",
        "actions": [
            "Разрешите не-lossless звук, если включён «только lossless».",
            "Добавьте кодеки H.264/H.265 в профиль загрузки.",
        ],
        "settings": [
            ("CinePick", "Только lossless", "выключено"),
            ("CinePick", "Кодеки", "h264, h265"),
        ],
    },
    "seeders_low": {
        "title": "Слишком мало сидов",
        "why": "Раздачи отсеяны по минимальному числу сидов.",
        "actions": [
            "В Prowlarr у индексатора очистите «Apps Minimum Seeders».",
            "Проверьте, что трекер не ограничивает выдачу по сидам.",
        ],
        "settings": [
            ("Prowlarr", "Apps Minimum Seeders", "пусто"),
        ],
    },
    "size_mismatch": {
        "title": "Размер не проходит по профилю",
        "why": "Релиз слишком большой или слишком маленький для выбранного качества.",
        "actions": [
            "Проверьте профиль качества Radarr/Sonarr.",
            "Снизьте целевое качество, если размер не помещается.",
        ],
        "settings": [
            ("Radarr/Sonarr", "Quality Profile", "текущий профиль"),
        ],
    },
    "indexer_unavailable": {
        "title": "Индексатор недоступен",
        "why": "Prowlarr не смог получить ответ от индексатора.",
        "actions": [
            "Prowlarr → Indexers: проверьте логин, пароль или cookie.",
            "Если трекер с капчей — обновите cookie или настройте FlareSolverr.",
            "Проверьте лимиты запросов и расписание индексатора.",
        ],
        "settings": [
            ("Prowlarr", "Логин/пароль или cookie", "актуальные"),
            ("Prowlarr", "Query Limit / Grab Limit", "по правилам трекера"),
        ],
    },
    "download_failed": {
        "title": "Скачивание не удалось",
        "why": "Radarr/Sonarr передал релиз, но qBittorrent не смог его скачать.",
        "actions": [
            "Проверьте адрес, логин и пароль qBittorrent в Настройки → qBittorrent.",
            "Проверьте свободное место и лимиты скорости.",
            "Убедитесь, что listen-порт доступен извне.",
        ],
        "settings": [
            ("CinePick", "qBittorrent", "на связи"),
            ("qBittorrent", "Лимиты скорости", "не мешают загрузке"),
        ],
    },
    "import_mismatch": {
        "title": "Скачалось, но не сопоставилось с фильмом",
        "why": "Radarr/Sonarr получил файл, но не смог определить, к какому фильму или сериалу он относится.",
        "actions": [
            "Проверьте профиль CinePick у индексатора: Настройки → Индексаторы → Изменить.",
            "Фильмы: «Фильмы по названию» добавляет год и английское название в имя раздачи.",
            "Сериалы: «Сериалы: двуязычные» убирает русское название перед латинским.",
            "Если файл уже скачан — запустите Manual Import и укажите правильный тайтл.",
        ],
        "settings": [],
    },
    "import_failed": {
        "title": "Файл не попал в медиатеку",
        "why": "Скачивание завершилось, но Radarr/Sonarr не импортировал файл.",
        "actions": [
            "Проверьте пути /movies и /tv в Radarr/Sonarr.",
            "Проверьте права на папки и свободное место.",
            "Запустите Manual Import для этой раздачи.",
        ],
        "settings": [
            ("Radarr/Sonarr", "Root Folder", "/movies, /tv"),
            ("Radarr/Sonarr", "Permissions", "запись разрешена"),
        ],
    },
    "other": {
        "title": "Другая ошибка индексатора",
        "why": "Событие не подошло под известные правила.",
        "actions": ["Откройте логи Prowlarr/Radarr/Sonarr и проверьте текст ошибки."],
        "settings": [],
    },
}


def _reason_from_warning(warning: str | None, state: str) -> str:
    if state == "unavailable":
        return "indexer_unavailable"
    if state == "quality_unknown":
        return "quality_unknown"
    text = (warning or "").lower()
    if any(word in text for word in ("сопостав", "название не", "match", "matched")):
        return "title_mismatch"
    if any(word in text for word in ("озвуч", "audio", "дубл", "mvo", "dvo")):
        return "audio_not_found"
    if any(word in text for word in ("сид", "seeder")):
        return "seeders_low"
    if any(word in text for word in ("размер", "size")):
        return "size_mismatch"
    if any(word in text for word in ("качеств", "resolution", "hdr", "1080", "2160")):
        return "quality_mismatch"
    return "no_results"


def _configured_indexers() -> list[Any]:
    try:
        from ..torznab_config import indexers

        return indexers()
    except Exception:
        return []


def _match_indexer(
    indexer: str | None, indexer_id: int | None, media_type: str
) -> Any | None:
    """Найти прокси CinePick для индексатора, который отдал релизы."""
    configured = [item for item in _configured_indexers() if item.media == media_type]
    if indexer_id is not None:
        for item in configured:
            if int(item.indexer_id) == int(indexer_id):
                return item
    name = (indexer or "").strip().lower()
    if not name:
        return None
    for item in configured:
        if (item.prowlarr_name or "").strip().lower() == name:
            return item
    for item in configured:
        if item.slug == name:
            return item
    return None


def _target_profile(
    media_type: str, reason_code: str, dropped: list[dict[str, Any]]
) -> str | None:
    if reason_code not in ("title_mismatch", "import_mismatch"):
        return None
    if media_type == "tv":
        bilingual = any(
            re.search(r"[а-яё]", str(item.get("title") or ""), re.I)
            and re.search(r"[a-z]", str(item.get("title") or ""), re.I)
            for item in dropped
        )
        return "tv_bilingual" if bilingual else "tv_ru"
    return "movie_title"


def _profile_rows(
    media_type: str,
    reason_code: str,
    indexer: str | None,
    indexer_id: int | None,
    dropped: list[dict[str, Any]],
) -> list[dict[str, str]]:
    target = _target_profile(media_type, reason_code, dropped)
    if target is None:
        return []
    found = _match_indexer(indexer, indexer_id, media_type)
    if found is not None:
        name = (found.prowlarr_name or found.slug).strip()
        current = found.profile
        value = (
            f"{current} — уже включено"
            if current == target
            else f"сейчас {current} → нужно {target}"
        )
        return [
            {
                "where": "CinePick · Индексаторы",
                "name": f"«{name}» профиль",
                "value": value,
            }
        ]
    # индексатор ещё не описан в CinePick — показываем, что выбрать при добавлении
    rows = []
    for item in _configured_indexers():
        if item.media != media_type:
            continue
        name = (item.prowlarr_name or item.slug).strip()
        rows.append(
            {
                "where": "CinePick · Индексаторы",
                "name": f"«{name}» профиль",
                "value": f"{item.profile} → нужно {target}",
            }
        )
    return rows


def recommend(
    reason_code: str,
    media_type: str = "movie",
    *,
    indexer: str | None = None,
    indexer_id: int | None = None,
    dropped: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    base = REASONS.get(reason_code, REASONS["other"])
    settings = get_settings()
    quality = (
        settings.download_series_quality
        if media_type == "tv"
        else settings.download_movie_quality
    )
    rows = []
    for where, name, value in base.get("settings", []):
        if name == "Целевое качество":
            value = quality
        rows.append({"where": where, "name": name, "value": value})
    rows.extend(
        _profile_rows(
            media_type, reason_code, indexer, indexer_id, list(dropped or [])
        )
    )
    return {
        "title": base["title"],
        "why": base["why"],
        "actions": list(base["actions"]),
        "settings": rows,
    }


def record_event(
    db: Session,
    *,
    tmdb_id: int,
    media_type: str,
    title_name: str,
    stage: str,
    reason_code: str,
    message: str | None = None,
    indexer: str | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    now = utcnow()
    row = db.scalar(
        select(IndexerEvent).where(
            IndexerEvent.tmdb_id == int(tmdb_id),
            IndexerEvent.media_type == media_type,
            IndexerEvent.stage == stage,
            IndexerEvent.reason_code == reason_code,
        )
    )
    if row is None:
        db.add(
            IndexerEvent(
                tmdb_id=int(tmdb_id),
                media_type=media_type,
                title_name=title_name[:300],
                stage=stage,
                reason_code=reason_code,
                message=(message or "")[:500] or None,
                indexer=(indexer or "")[:120] or None,
                details_json=details or {},
                occurrences=1,
                first_seen_at=now,
                last_seen_at=now,
            )
        )
    else:
        row.title_name = title_name[:300]
        row.message = (message or row.message or "")[:500] or None
        row.indexer = (indexer or row.indexer or "")[:120] or None
        row.details_json = details or row.details_json
        row.occurrences += 1
        row.last_seen_at = now
        row.resolved_at = None
    db.commit()


def record_release_outcome(
    db: Session,
    *,
    tmdb_id: int,
    media_type: str,
    title_name: str,
    state: str,
    warning: str | None,
    profile: str,
    indexer: str | None,
    release_count: int,
    dropped: list[dict[str, Any]] | None = None,
    indexers: list[dict[str, Any]] | None = None,
) -> None:
    if state == "ok":
        resolve_title(db, tmdb_id, media_type, stage="search")
        return
    if state in ("skipped", "skipped_in_library"):
        return
    if not has_relevant_request(db, tmdb_id, media_type):
        return
    reason = _reason_from_warning(warning, state)
    dropped = list(dropped or [])
    indexers = list(indexers or [])
    if not indexer and indexers:
        indexer = str(indexers[0].get("name") or "") or None
    message = warning
    if dropped:
        samples = "; ".join(
            f"«{str(item.get('title') or '')[:120]}»" for item in dropped[:3]
        )
        if samples:
            message = f"{warning or 'Релизы не сопоставились'}. Например: {samples}"
    record_event(
        db,
        tmdb_id=tmdb_id,
        media_type=media_type,
        title_name=title_name,
        stage="search",
        reason_code=reason,
        message=message,
        indexer=indexer,
        details={
            "state": state,
            "profile": profile,
            "releases": release_count,
            "dropped": dropped,
            "indexers": indexers,
        },
    )


def record_webhook_failure(
    db: Session,
    *,
    tmdb_id: int,
    media_type: str,
    title_name: str,
    event_type: str,
    payload: dict[str, Any],
    indexer: str | None = None,
) -> None:
    text = event_type.lower()
    if text in ("downloadfailed", "downloadfailure"):
        stage, reason = "download", "download_failed"
    elif "failed" in text or "manualinteraction" in text:
        stage = "import"
        blob = str(payload.get("message") or payload.get("downloadInfo") or "").lower()
        reason = (
            "import_mismatch"
            if any(word in blob for word in ("match", "сопостав", "unknown movie", "unknown series"))
            else "import_failed"
        )
    else:
        return
    message = (
        payload.get("message")
        or payload.get("downloadInfo", {}).get("message")
        if isinstance(payload.get("downloadInfo"), dict)
        else payload.get("message")
    )
    record_event(
        db,
        tmdb_id=tmdb_id,
        media_type=media_type,
        title_name=title_name,
        stage=stage,
        reason_code=reason,
        message=str(message or "")[:500] or None,
        indexer=indexer,
        details={"event": text},
    )


def resolve_title(
    db: Session, tmdb_id: int, media_type: str, *, stage: str | None = None
) -> None:
    rows = db.scalars(
        select(IndexerEvent).where(
            IndexerEvent.tmdb_id == int(tmdb_id),
            IndexerEvent.media_type == media_type,
            IndexerEvent.resolved_at.is_(None),
            *([IndexerEvent.stage == stage] if stage else []),
        )
    ).all()
    if not rows:
        return
    now = utcnow()
    for row in rows:
        row.resolved_at = now
    db.commit()


def event_view(row: IndexerEvent) -> dict[str, Any]:
    return {
        "id": row.id,
        "tmdb_id": row.tmdb_id,
        "media_type": row.media_type,
        "title_name": row.title_name,
        "stage": row.stage,
        "reason_code": row.reason_code,
        "message": row.message,
        "indexer": row.indexer,
        "occurrences": row.occurrences,
        "first_seen_at": row.first_seen_at.isoformat(),
        "last_seen_at": row.last_seen_at.isoformat(),
        "resolved": row.resolved_at is not None,
        "recommendation": recommend(
            row.reason_code,
            row.media_type,
            indexer=row.indexer,
            indexer_id=_indexer_id_of(row),
            dropped=_dropped_of(row),
        ),
    }


def _details_of(row: IndexerEvent) -> dict[str, Any]:
    details = row.details_json if isinstance(row.details_json, dict) else {}
    return details


def _indexer_id_of(row: IndexerEvent) -> int | None:
    items = _details_of(row).get("indexers")
    if not isinstance(items, list) or not items:
        return None
    raw = items[0].get("id") if isinstance(items[0], dict) else None
    try:
        return int(raw) if raw is not None else None
    except (TypeError, ValueError):
        return None


def _dropped_of(row: IndexerEvent) -> list[dict[str, Any]]:
    dropped = _details_of(row).get("dropped")
    return dropped if isinstance(dropped, list) else []


def list_events(db: Session, days: int = 14) -> list[dict[str, Any]]:
    since = utcnow() - timedelta(days=max(1, days))
    rows = db.scalars(
        select(IndexerEvent)
        .where(
            IndexerEvent.resolved_at.is_(None),
            IndexerEvent.last_seen_at >= since,
        )
        .order_by(IndexerEvent.last_seen_at.desc())
    ).all()
    relevant: dict[tuple[int, str], bool] = {}
    events: list[dict[str, Any]] = []
    for row in rows:
        key = (int(row.tmdb_id), row.media_type)
        if key not in relevant:
            relevant[key] = has_relevant_request(db, *key)
        if relevant[key]:
            events.append(event_view(row))
    return events


def title_events(db: Session, tmdb_id: int, media_type: str) -> list[dict[str, Any]]:
    if not has_relevant_request(db, tmdb_id, media_type):
        return []
    rows = db.scalars(
        select(IndexerEvent)
        .where(
            IndexerEvent.tmdb_id == int(tmdb_id),
            IndexerEvent.media_type == media_type,
            IndexerEvent.resolved_at.is_(None),
        )
        .order_by(IndexerEvent.last_seen_at.desc())
    ).all()
    return [event_view(row) for row in rows]
