"""Управляемые профили качества в Radarr/Sonarr.

Чекбоксы из «Настройки → Загрузки» превращаются в профиль качества:
разрешённые источники и разрешение + custom formats для русской озвучки
и lossless. CAM/TS/TC/SCR не разрешаются никогда.
"""

from __future__ import annotations

import re

import logging
from typing import Any

from ..config import Settings, get_settings
from ..http import UpstreamError, get_http

log = logging.getLogger(__name__)

LOSSLESS_NAME = "CinePick Lossless"
THREE_D_NAME = "CinePick · 3D"
# запрет AV1: X96 (RK3566) его не декодирует; формат создаётся вручную
AV1_NAME = "CinePick · AV1"
XVID_NAME = "CinePick · XviD/DivX"
XVID_REGEX = r"(?i)(?<![a-z0-9])(xvid|divx)(?![a-z0-9])"
THREE_D_REGEX = r"(?i)(?<![a-z0-9])(3d|half[ ._-]?ou|hou|hsbs|sbs)(?![a-z0-9])"
CHANNELS_REGEX = {
    "5.1": r"(?i)(5[ ._-]?1|7[ ._-]?1)",
    "7.1": r"(?i)7[ ._-]?1",
}
CHANNELS_NAME = {"5.1": "CinePick 5.1+", "7.1": "CinePick 7.1"}
LOSSLESS_REGEX = r"(?i)(TRUEHD|DTS[- .]?HD|DTS[- .]?X|ATMOS|FLAC|LPCM)"
RU_CUSTOM_FORMAT = "Русская озвучка"
RU_PRIORITY_NAME = "CinePick · Приоритетная озвучка"
RU_TYPE_NAMES = {
    "dub": "CinePick · Дубляж",
    "mvo": "CinePick · Многоголосая",
    "dvo": "CinePick · Двухголосая",
    "avo": "CinePick · Одноголосая",
}
# Один apply создаёт/обновляет CF для 11 профилей: одинаковые форматы
# не нужно перезаписывать по разу на профиль.
_FORMAT_CACHE: dict[tuple[str, str, str | None], dict[str, Any]] = {}


def reset_format_cache() -> None:
    _FORMAT_CACHE.clear()

# Общие маркеры русской озвучки — они есть всегда, независимо от студий.
# Слова «DVO/MVO/AVO/Дубляж/Лицензия» переехали в переключаемые типы.
RU_BASE_TOKENS = (
    "RUS",
    "Russian",
    "ExKinoRay",
)

# Типы озвучки: переключаются в «Настройки → Загрузки → Русские озвучки».
# Порядок — от лучшего к худшему, но в CF все включённые равнозначны:
# приоритет задаётся отдельными профилями, если понадобится.
RU_AUDIO_TYPES: tuple[tuple[str, str, str], ...] = (
    (
        "dub",
        "Дубляж / лицензия",
        r"(?:дубл\w*|лиценз\w*|\bdub\b(?=.*(?:RUS|Russian|Рус))|\blic\.?\b|"
        r"\[D\]|\(\s*D\s*\)|"
        r"\|\s*D\s*(?:[,|]|$)|(?<![A-Za-z])D,\s*P|"
        r"(?<![A-Za-zА-Яа-я0-9])[DД](?![A-Za-zА-Яа-я0-9-]))",
    ),
    ("mvo", "Многоголосая (MVO)", r"(?:\bmvo\b|многоголос\w*|\bпм\b|\bмо\b)"),
    ("dvo", "Двухголосая (DVO)", r"(?:\bdvo\b|двухголос\w*|\bдб\b)"),
    (
        "avo",
        "Одноголосая (AVO/VO)",
        r"(?:\bavo\b|\bvo\b|одноголос\w*|авторск\w*|\bkira\b(?=\s*\[sev\]))",
    ),
)

# Список студий для настроек: (id, подпись) — id идёт в название релиза.
RU_STUDIOS: tuple[tuple[str, str], ...] = (
    ("Red Head Sound", "Red Head Sound"),
    ("RHS", "RHS"),
    ("LostFilm", "LostFilm"),
    ("HDRezka", "HDRezka Studio"),
    ("TVShows", "TVShows"),
    ("LE-Production", "LE-Production"),
    ("Jaskier", "Jaskier"),
    ("RuDub", "RuDub"),
    ("Кубик", "Кубик в Кубе"),
    ("Пифагор", "Пифагор"),
    ("Мосфильм", "Мосфильм-Мастер"),
    ("Невафильм", "Невафильм"),
    ("Кириллица", "Кириллица"),
    ("Sound Film", "Sound Film"),
    ("Gremlin Creative", "Gremlin Creative"),
    ("Pluto Studio", "Pluto Studio"),
    ("Lucky Production", "Lucky Production"),
    ("Flame", "Flame"),
    ("GHD", "GHD"),
    ("NewStudio", "NewStudio"),
    ("AlexFilm", "AlexFilm"),
    ("AniLibria", "AniLibria"),
    ("AniDUB", "AniDUB"),
    ("AniStar", "AniStar"),
    ("Kansai", "Kansai"),
    ("StudioBand", "StudioBand"),
    ("CineLab", "CineLab"),
    ("Focus Studio", "Focus Studio"),
    ("Сербин", "Сербин"),
    ("Гоблин", "Гоблин"),
    ("MovieDalen", "MovieDalen"),
    ("Movie Dubbing", "Movie Dubbing"),
    ("SC Produb", "SC Produb"),
    ("Flarrow Films", "Flarrow Films"),
    ("GoLTFilm", "GoLTFilm"),
    ("ColdFilm", "ColdFilm"),
    ("ViruseProject", "ViruseProject"),
    ("BaibaKo", "BaibaKo"),
    ("Selena International", "Selena International"),
    ("Амедиа", "Амедиа"),
    ("СВ-Дубль", "СВ-Дубль"),
    ("IdeaFilm", "IdeaFilm"),
    ("SHIZA Project", "SHIZA Project"),
    ("AnimeVost", "AnimeVost"),
)


def ru_regex(
    studios: list[str] | tuple[str, ...] | None = None,
    types: list[str] | tuple[str, ...] | None = None,
) -> str:
    """Регулярка для custom format: базовые маркеры + типы + выбранные студии."""
    known = {item for item, _label in RU_STUDIOS}
    patterns = {type_id: pattern for type_id, _label, pattern in RU_AUDIO_TYPES}
    enabled = (
        [type_id for type_id, _label, _pattern in RU_AUDIO_TYPES]
        if types is None
        else [str(item) for item in types]
    )
    tokens = list(RU_BASE_TOKENS)
    for studio in studios or []:
        name = str(studio).strip()
        if name in known and name not in tokens:
            tokens.append(name)
    # studio names могут содержать пробелы и дефисы — экранируем по минимуму.
    # «Sub Rus» — субтитры, а не дорожка: русский токен не должен срабатывать
    # сразу после «Sub».
    parts = []
    for token in tokens:
        if token in ("RUS", "Russian"):
            parts.append(rf"(?<!Sub ){re.escape(token)}")
        else:
            parts.append(re.escape(token))
    for type_id in enabled:
        pattern = patterns.get(type_id)
        if pattern:
            parts.append(pattern)
    return "(?i)(" + "|".join(parts) + ")"


RU_REGEX = ru_regex([item for item, _label in RU_STUDIOS])


def studio_regex(studios: list[str] | tuple[str, ...] | None) -> str | None:
    """Regex только по выбранным приоритетным студиям (без базовых маркеров)."""
    tokens = [str(item).strip() for item in (studios or []) if str(item).strip()]
    if not tokens:
        return None
    return "(?i)(" + "|".join(re.escape(token) for token in tokens) + ")"


def _type_patterns() -> dict[str, str]:
    return {type_id: pattern for type_id, _label, pattern in RU_AUDIO_TYPES}


def avo_only_regex() -> str | None:
    """AVO, только если в названии нет дубляжа/MVO/DVO.

    Иначе «MVO + AVO» получал бы и бонус за MVO, и штраф за AVO.
    """
    patterns = _type_patterns()
    avo = patterns.get("avo")
    if not avo:
        return None
    better = "|".join(
        patterns[type_id] for type_id in ("dub", "mvo", "dvo") if type_id in patterns
    )
    if better:
        return rf"(?i)^(?!.*(?:{better})).*(?:{avo})"
    return rf"(?i)(?:{avo})"

# source в названии релиза -> наш ключ в настройках
_SOURCE_BY_NAME = (
    ("remux", "remux"),
    ("bdremux", "remux"),
    ("webdl", "web-dl"),
    ("web-dl", "web-dl"),
    ("webrip", "webrip"),
    ("hdtv", "hdtv"),
    ("bluray", "bdrip"),
    ("bdrip", "bdrip"),
)

_QUALITY_PRIORITY = {"remux": 5, "bluray": 4, "bdrip": 4, "webdl": 3, "webrip": 2, "hdtv": 1}


def _resolution(name: str) -> str | None:
    lowered = name.lower()
    if "2160p" in lowered:
        return "4k"
    if "1080p" in lowered:
        return "1080p"
    if "720p" in lowered:
        return "720p"
    return None


def _source(name: str) -> str | None:
    lowered = name.lower()
    for needle, source in _SOURCE_BY_NAME:
        if needle in lowered:
            return source
    return None


def _quality_allowed(name: str, resolutions: set[str], sources: set[str]) -> bool:
    resolution = _resolution(name)
    source = _source(name)
    if resolution is None or source is None:
        return False
    # HDTV-2160p — ТВ-вещание/апскейл, а не полноценный 4K: в порядке Radarr
    # он выше Bluray-1080p, поэтому «улучшал» проверенный 1080p до
    # 8-гигабайтного HDTV. Источник HDTV остаётся доступен для 720p/1080p.
    if resolution == "4k" and source == "hdtv":
        return False
    return resolution in resolutions and source in sources


def _walk(items: list[dict[str, Any]], resolutions: set[str], sources: set[str]) -> None:
    for item in items:
        nested = item.get("items") or []
        if nested:
            for child in nested:
                name = str((child.get("quality") or {}).get("name") or "")
                child["allowed"] = _quality_allowed(name, resolutions, sources)
            item["allowed"] = any(child.get("allowed") for child in nested)
        else:
            name = str((item.get("quality") or {}).get("name") or "")
            item["allowed"] = _quality_allowed(name, resolutions, sources)


def _cutoff(items: list[dict[str, Any]]) -> int | None:
    """Cutoff: только самостоятельные качества или id группы.

    Radarr не принимает в cutoff качество, которое лежит внутри группы
    («WEB 1080p»): нужен либо отдельный качественный id (Bluray, Remux,
    HDTV), либо id самой группы.
    """
    best: tuple[int, int] | None = None
    for item in items:
        if item.get("items") or not item.get("allowed"):
            continue
        quality = item.get("quality") or {}
        name = str(quality.get("name") or "").lower()
        # Remux разрешён как бонус (аниме), но целью апгрейда не становится:
        # иначе Radarr будет вечно тянуть ремуксы вместо готового BDRip
        if "remux" in name:
            continue
        priority = _QUALITY_PRIORITY.get(_source(name) or "", 0)
        if best is None or priority >= best[0]:
            best = (priority, int(quality.get("id") or 0))
    if best is not None:
        return best[1]
    for item in items:
        if item.get("items") and item.get("allowed") and item.get("id"):
            return int(item["id"])
    return None


def _arr(service: str) -> tuple[str, str]:
    settings = get_settings()
    url = str(getattr(settings, f"{service}_url") or "").rstrip("/")
    key = str(getattr(settings, f"{service}_api_key") or "")
    if not url or not key:
        raise UpstreamError(service, f"{service} не настроен", status=503)
    return url, key


def _get(service: str, path: str) -> Any:
    url, key = _arr(service)
    return get_http().get_json(
        service, f"{url}{path}", headers={"X-Api-Key": key}
    )


def _post(service: str, path: str, payload: dict[str, Any]) -> Any:
    url, key = _arr(service)
    return get_http().request(
        service,
        "POST",
        f"{url}{path}",
        json=payload,
        headers={"X-Api-Key": key},
    ).json()


def _put(service: str, path: str, payload: dict[str, Any]) -> Any:
    url, key = _arr(service)
    return get_http().request(
        service,
        "PUT",
        f"{url}{path}",
        json=payload,
        headers={"X-Api-Key": key},
    ).json()


def _find_lossless(service: str) -> dict[str, Any] | None:
    for item in _get(service, "/api/v3/customformat"):
        if item.get("name") == LOSSLESS_NAME:
            return item
    return None


def _create_lossless(service: str) -> dict[str, Any]:
    return _post(
        service,
        "/api/v3/customformat",
        {
            "name": LOSSLESS_NAME,
            "includeCustomFormatWhenRenaming": False,
            "specifications": [
                {
                    "name": "Lossless",
                    "implementation": "ReleaseTitleSpecification",
                    "negate": False,
                    "required": False,
                    "fields": [{"name": "value", "value": LOSSLESS_REGEX}],
                }
            ],
        },
    )


def _find_3d(service: str) -> dict[str, Any] | None:
    for item in _get(service, "/api/v3/customformat"):
        if item.get("name") == THREE_D_NAME:
            return item
    return None


def _find_av1(service: str) -> dict[str, Any] | None:
    for item in _get(service, "/api/v3/customformat"):
        if item.get("name") == AV1_NAME:
            return item
    return None


def _find_xvid(service: str) -> dict[str, Any] | None:
    for item in _get(service, "/api/v3/customformat"):
        if item.get("name") == XVID_NAME:
            return item
    return None


def _create_xvid(service: str) -> dict[str, Any]:
    return _post(
        service,
        "/api/v3/customformat",
        {
            "name": XVID_NAME,
            "includeCustomFormatWhenRenaming": False,
            "specifications": [
                {
                    "name": "XviD/DivX",
                    "implementation": "ReleaseTitleSpecification",
                    "negate": False,
                    "required": False,
                    "fields": [{"name": "value", "value": XVID_REGEX}],
                }
            ],
        },
    )


def _create_3d(service: str) -> dict[str, Any]:
    return _post(
        service,
        "/api/v3/customformat",
        {
            "name": THREE_D_NAME,
            "includeCustomFormatWhenRenaming": False,
            "specifications": [
                {
                    "name": "3D",
                    "implementation": "ReleaseTitleSpecification",
                    "negate": False,
                    "required": False,
                    "fields": [{"name": "value", "value": THREE_D_REGEX}],
                }
            ],
        },
    )


def _find_channels(service: str, channels: str) -> dict[str, Any] | None:
    name = CHANNELS_NAME.get(channels)
    if not name:
        return None
    for item in _get(service, "/api/v3/customformat"):
        if item.get("name") == name:
            return item
    return None


def _create_channels(service: str, channels: str) -> dict[str, Any]:
    name = CHANNELS_NAME[channels]
    return _post(
        service,
        "/api/v3/customformat",
        {
            "name": name,
            "includeCustomFormatWhenRenaming": False,
            "specifications": [
                {
                    "name": name,
                    "implementation": "ReleaseTitleSpecification",
                    "negate": False,
                    "required": False,
                    "fields": [
                        {"name": "value", "value": CHANNELS_REGEX.get(channels, "")}
                    ],
                }
            ],
        },
    )


def ensure_ru_format(service: str, regex: str | None = None) -> dict[str, Any]:
    """Создать или обновить custom format «Русская озвучка»."""
    cache_key = (service, "ru", regex)
    cached = _FORMAT_CACHE.get(cache_key)
    if cached is not None:
        return cached
    payload: dict[str, Any] = {
        "name": RU_CUSTOM_FORMAT,
        "includeCustomFormatWhenRenaming": False,
        "specifications": [
            {
                "name": RU_CUSTOM_FORMAT,
                "implementation": "ReleaseTitleSpecification",
                "negate": False,
                "required": False,
                "fields": [{"name": "value", "value": regex or RU_REGEX}],
            }
        ],
    }
    existing = _ru_format(service)
    if existing:
        payload["id"] = existing["id"]
        result = _put(service, f"/api/v3/customformat/{existing['id']}", payload)
    else:
        result = _post(service, "/api/v3/customformat", payload)
    _FORMAT_CACHE[cache_key] = result
    return result


def _ru_format(service: str) -> dict[str, Any] | None:
    for item in _get(service, "/api/v3/customformat"):
        if item.get("name") == RU_CUSTOM_FORMAT:
            return item
    return None


def _find_named_format(service: str, name: str) -> dict[str, Any] | None:
    for item in _get(service, "/api/v3/customformat"):
        if item.get("name") == name:
            return item
    return None


def ensure_named_format(service: str, name: str, regex: str) -> dict[str, Any]:
    """Создать или обновить custom format с заданной регуляркой."""
    cache_key = (service, name, regex)
    cached = _FORMAT_CACHE.get(cache_key)
    if cached is not None:
        return cached
    payload: dict[str, Any] = {
        "name": name,
        "includeCustomFormatWhenRenaming": False,
        "specifications": [
            {
                "name": name,
                "implementation": "ReleaseTitleSpecification",
                "negate": False,
                "required": False,
                "fields": [{"name": "value", "value": regex}],
            }
        ],
    }
    existing = _find_named_format(service, name)
    if existing:
        payload["id"] = existing["id"]
        result = _put(service, f"/api/v3/customformat/{existing['id']}", payload)
    else:
        result = _post(service, "/api/v3/customformat", payload)
    _FORMAT_CACHE[cache_key] = result
    return result


def _specs(
    settings: Settings, prefix: str, resolution_override: str | None = None
) -> tuple[set[str], set[str], bool, bool, str, bool]:
    sources = {item for item in getattr(settings, f"download_{prefix}_sources").split(",") if item}
    quality = resolution_override or str(getattr(settings, f"download_{prefix}_quality"))
    # 4K-профили держат 1080p запасным качеством: Radarr предпочитает 2160p,
    # а 1080p берёт только если 4K не проходит (нет сидов, размер, качество).
    resolutions = {"4k", "1080p"} if quality == "4k" else {quality}
    channels = str(getattr(settings, f"download_{prefix}_channels"))
    return (
        sources,
        resolutions,
        bool(getattr(settings, f"download_{prefix}_lossless")),
        bool(getattr(settings, f"download_{prefix}_lossless_only")),
        channels,
        bool(getattr(settings, f"download_{prefix}_channels_only", False)),
    )


def build_plan(
    service: str,
    profile_name: str,
    prefix: str,
    template_id: int,
    resolution_override: str | None = None,
    allow_remux: bool = False,
) -> dict[str, Any]:
    settings = get_settings()
    sources, resolutions, lossless, lossless_only, channels, channels_only = _specs(
        settings, prefix, resolution_override
    )
    if allow_remux:
        sources.add("remux")
    template = _get(service, f"/api/v3/qualityprofile/{int(template_id)}")
    items = template.get("items") or []
    _walk(items, resolutions, sources)
    studios = [
        item.strip()
        for item in (settings.download_ru_studios or "").split(",")
        if item.strip()
    ]
    types = [
        item.strip()
        for item in (getattr(settings, "download_ru_types", "") or "").split(",")
        if item.strip()
    ]
    regex = ru_regex(studios, types)
    priority_studios = [
        item.strip()
        for item in (getattr(settings, "download_ru_priority_studios", "") or "").split(",")
        if item.strip()
    ]
    priority_score = int(getattr(settings, "download_ru_priority_score", 20) or 0)
    type_scores = {
        "dub": int(getattr(settings, "download_ru_dub_score", 20) or 0),
        "mvo": int(getattr(settings, "download_ru_mvo_score", 10) or 0),
        "dvo": int(getattr(settings, "download_ru_dvo_score", 5) or 0),
        "avo": int(getattr(settings, "download_ru_avo_score", -20) or 0),
    }
    patterns = _type_patterns()
    ru_formats: list[dict[str, Any]] = []
    priority_regex = studio_regex(priority_studios)
    if priority_regex and priority_score:
        ru_formats.append(
            {
                "name": RU_PRIORITY_NAME,
                "regex": priority_regex,
                "score": priority_score,
                "kind": "priority",
            }
        )
    for type_id, _label, _pattern in RU_AUDIO_TYPES:
        if type_id not in types:
            continue
        score = type_scores.get(type_id, 0)
        if not score:
            continue
        pattern = avo_only_regex() if type_id == "avo" else patterns.get(type_id)
        if not pattern:
            continue
        ru_formats.append(
            {
                "name": RU_TYPE_NAMES.get(type_id, f"CinePick · {type_id.upper()}"),
                "regex": pattern,
                "score": score,
                "kind": "type",
            }
        )

    ru = _ru_format(service)
    channels_format = _find_channels(service, channels) if channels != "2.0" else None
    lossless_format = _find_lossless(service)
    three_d_format = _find_3d(service) if settings.download_exclude_3d else None
    format_items: list[dict[str, Any]] = []
    min_score = 0
    if ru:
        format_items.append({"format": int(ru["id"]), "name": ru["name"], "score": 100})
        min_score += 100
        for item in ru_formats:
            format_items.append(
                {
                    "format": 0,
                    "name": item["name"],
                    "score": int(item["score"]),
                }
            )
        # штраф за AVO не должен запрещать единственную доступную дорожку:
        # порог опускается на сумму отрицательных весов типов
        penalty = sum(
            int(item["score"])
            for item in ru_formats
            if item["kind"] == "type" and int(item["score"]) < 0
        )
        min_score = max(0, min_score + penalty)
    if channels != "2.0":
        format_items.append(
            {
                "format": int(channels_format["id"]) if channels_format else 0,
                "name": CHANNELS_NAME.get(channels, ""),
                "score": 20,
            }
        )
        if channels_only:
            min_score += 20
    if lossless:
        format_items.append(
            {
                "format": int(lossless_format["id"]) if lossless_format else 0,
                "name": LOSSLESS_NAME,
                "score": 30,
            }
        )
        if lossless_only:
            min_score += 30
    if settings.download_exclude_3d:
        format_items.append(
            {
                "format": int(three_d_format["id"]) if three_d_format else 0,
                "name": THREE_D_NAME,
                "score": -10000,
            }
        )
    # запрет AV1 уже стоит в профилях — сохраняем его при перезаписи,
    # иначе «Применить» тихо снимает блок и AV1 снова проходит
    av1_format = _find_av1(service)
    if av1_format:
        format_items.append(
            {"format": int(av1_format["id"]), "name": AV1_NAME, "score": -10000}
        )

    # XviD/DivX несовместим с 1080p/4K: такие релизы почти всегда SD или
    # апскейл, а в названии может стоять «1080p». Для 720p-профилей оставляем
    # как есть — DVD-рип там легитимен.
    hd_profile = any(
        str((child.get("quality") or {}).get("name") or "").endswith(("1080p", "2160p"))
        for item in items
        for child in (item.get("items") or [item])
        if child.get("allowed")
    )
    xvid_format = _find_xvid(service) if hd_profile else None
    if xvid_format:
        format_items.append(
            {"format": int(xvid_format["id"]), "name": XVID_NAME, "score": -10000}
        )

    allowed = []
    for item in items:
        for child in item.get("items") or [item]:
            if child.get("allowed"):
                quality = child.get("quality") or {}
                allowed.append(str(quality.get("name")))

    return {
        "service": service,
        "name": profile_name,
        "template_id": int(template_id),
        "allowed": allowed,
        "cutoff": _cutoff(items),
        "min_format_score": min_score,
        "channels": channels,
        "channels_only": channels_only,
        "lossless": lossless,
        "lossless_only": lossless_only,
        "create_channels": channels != "2.0" and channels_format is None,
        "create_lossless": lossless and lossless_format is None,
        "create_3d": settings.download_exclude_3d and three_d_format is None,
        "create_xvid": hd_profile and xvid_format is None,
        "items": items,
        "formatItems": format_items,
        "ru_regex": regex,
        "ru_formats": ru_formats,
    }


def apply_plan(plan: dict[str, Any]) -> dict[str, Any]:
    service = plan["service"]
    if plan.get("cutoff") is None:
        raise UpstreamError(service, "нет разрешённых качеств для профиля", status=400)
    ru = ensure_ru_format(service, plan.get("ru_regex"))
    if not any(item["name"] == RU_CUSTOM_FORMAT for item in plan["formatItems"]):
        plan["formatItems"].append(
            {"format": int(ru["id"]), "name": ru["name"], "score": 100}
        )
        penalty = sum(
            int(item["score"])
            for item in plan.get("ru_formats") or []
            if item["kind"] == "type" and int(item["score"]) < 0
        )
        plan["min_format_score"] = max(
            0, int(plan.get("min_format_score") or 0) + 100 + penalty
        )
    else:
        for item in plan["formatItems"]:
            if item["name"] == RU_CUSTOM_FORMAT:
                item["format"] = int(ru["id"])
    for item in plan.get("ru_formats") or []:
        created = ensure_named_format(
            service, str(item["name"]), str(item["regex"])
        )
        target = next(
            (
                format_item
                for format_item in plan["formatItems"]
                if format_item["name"] == item["name"]
            ),
            None,
        )
        if target is None:
            plan["formatItems"].append(
                {
                    "format": int(created["id"]),
                    "name": item["name"],
                    "score": int(item["score"]),
                }
            )
        else:
            target["format"] = int(created["id"])
            target["score"] = int(item["score"])
    if plan.get("create_channels"):
        # план строится заранее для всех профилей сразу: к моменту применения
        # формат мог создать предыдущий план, поэтому перепроверяем
        created = _find_channels(service, plan["channels"]) or _create_channels(
            service, plan["channels"]
        )
        for item in plan["formatItems"]:
            if item["name"] == CHANNELS_NAME.get(plan["channels"]):
                item["format"] = int(created["id"])
    if plan.get("create_lossless"):
        created = _find_lossless(service) or _create_lossless(service)
        for item in plan["formatItems"]:
            if item["name"] == LOSSLESS_NAME:
                item["format"] = int(created["id"])
    if plan.get("create_3d"):
        created = _find_3d(service) or _create_3d(service)
        for item in plan["formatItems"]:
            if item["name"] == THREE_D_NAME:
                item["format"] = int(created["id"])
    if plan.get("create_xvid"):
        created = _find_xvid(service) or _create_xvid(service)
        plan["formatItems"].append(
            {"format": int(created["id"]), "name": XVID_NAME, "score": -10000}
        )
    if service == "sonarr":
        # Sonarr 4 требует полный список Custom Formats в профиле: иначе API
        # отвечает 400 «All Custom Formats and no extra ones need to be
        # present inside your Profile!». Отсутствующие добавляем со score 0.
        known = {
            int(item["format"])
            for item in plan["formatItems"]
            if item.get("format")
        }
        for fmt in _get(service, "/api/v3/customformat") or []:
            try:
                fmt_id = int(fmt["id"])
            except (KeyError, TypeError, ValueError):
                continue
            if fmt_id not in known:
                plan["formatItems"].append(
                    {"format": fmt_id, "name": str(fmt.get("name") or ""), "score": 0}
                )
    existing = next(
        (p for p in _get(service, "/api/v3/qualityprofile") if p.get("name") == plan["name"]),
        None,
    )
    payload = {
        "name": plan["name"],
        "upgradeAllowed": True,
        "cutoff": plan["cutoff"],
        "items": plan["items"],
        "minFormatScore": plan["min_format_score"],
        "cutoffFormatScore": 0,
        "minUpgradeFormatScore": 1,
        "formatItems": plan["formatItems"],
        # язык релиза не фильтруем: русскую дорожку требует наш CF,
        # а определение языка по названию ошибается на двуязычных раздачах
        "language": {"id": -1, "name": "Any"},
    }
    if existing:
        payload["id"] = existing["id"]
        result = _put(service, f"/api/v3/qualityprofile/{existing['id']}", payload)
    else:
        result = _post(service, "/api/v3/qualityprofile", payload)
    return {"id": int(result.get("id")), "name": str(result.get("name") or plan["name"])}


def _plan_specs() -> list[
    tuple[str, str, str, str, int, str | None, bool]
]:
    """Список планов: ключ, сервис, имя, префикс, шаблон, 4K/720p, remux."""
    settings = get_settings()
    movie_template = int(settings.radarr_quality_profile_id)
    series_template = int(settings.sonarr_quality_profile_id)
    return [
        (
            "movie_1080p",
            "radarr",
            "CinePick · Фильмы 1080p",
            "movie",
            movie_template,
            None,
            False,
        ),
        (
            "movie_4k",
            "radarr",
            "CinePick · Фильмы 4K",
            "movie",
            int(settings.radarr_quality_profile_4k_id),
            "4k",
            False,
        ),
        (
            "movie_animation_1080p",
            "radarr",
            "CinePick · Мультфильмы 1080p",
            "movie",
            movie_template,
            None,
            False,
        ),
        (
            "movie_animation_4k",
            "radarr",
            "CinePick · Мультфильмы 4K",
            "movie",
            int(settings.radarr_quality_profile_4k_id),
            "4k",
            False,
        ),
        # аниме-линия: 1080p пускает Remux (русских изданий мало),
        # 4K — только 2160p без Remux (решение от 19.11)
        (
            "movie_anime_1080p",
            "radarr",
            "CinePick · Аниме 1080p",
            "movie",
            movie_template,
            None,
            True,
        ),
        (
            "movie_anime_4k",
            "radarr",
            "CinePick · Аниме 4K",
            "movie",
            int(settings.radarr_quality_profile_4k_id),
            "4k",
            False,
        ),
        (
            "series_anime_1080p",
            "sonarr",
            "CinePick · Аниме 1080p",
            "series",
            series_template,
            None,
            True,
        ),
        (
            "series_anime_4k",
            "sonarr",
            "CinePick · Аниме 4K",
            "series",
            int(settings.sonarr_quality_profile_4k_id),
            "4k",
            False,
        ),
        (
            "series_720p",
            "sonarr",
            "CinePick · Сериалы 720p",
            "series",
            int(getattr(settings, "sonarr_quality_profile_720p_id", 0) or series_template),
            "720p",
            False,
        ),
        (
            "series_1080p",
            "sonarr",
            "CinePick · Сериалы 1080p",
            "series",
            series_template,
            None,
            False,
        ),
        (
            "series_4k",
            "sonarr",
            "CinePick · Сериалы 4K",
            "series",
            int(settings.sonarr_quality_profile_4k_id),
            "4k",
            False,
        ),
    ]


def plan_all() -> dict[str, Any]:
    return {
        key: build_plan(
            service,
            name,
            prefix,
            template,
            resolution_override=resolution,
            allow_remux=allow,
        )
        for key, service, name, prefix, template, resolution, allow in _plan_specs()
    }


PROFILE_FIELDS = {
    "movie_1080p": "radarr_quality_profile_id",
    "movie_4k": "radarr_quality_profile_4k_id",
    "movie_animation_1080p": "radarr_quality_profile_animation_id",
    "movie_animation_4k": "radarr_quality_profile_animation_4k_id",
    "movie_anime_1080p": "radarr_quality_profile_anime_id",
    "movie_anime_4k": "radarr_quality_profile_anime_4k_id",
    "series_1080p": "sonarr_quality_profile_id",
    "series_720p": "sonarr_quality_profile_720p_id",
    "series_4k": "sonarr_quality_profile_4k_id",
    "series_anime_1080p": "sonarr_quality_profile_anime_id",
    "series_anime_4k": "sonarr_quality_profile_anime_4k_id",
}


def apply_all(
    db: Any, *, services: set[str] | None = None
) -> dict[str, Any]:
    """Создать/обновить управляемые профили и сохранить их id.

    Ошибка на одном плане или сервисе (например, Sonarr недоступен) не
    прерывает цикл: уже применённые профили сохраняются, а ошибки попадают
    в ``failed``. ``services`` ограничивает план сервисами, которые точно
    доступны.
    """
    reset_format_cache()
    applied: dict[str, Any] = {}
    failed: dict[str, str] = {}
    plans: dict[str, Any] = {}
    try:
        plans = plan_all()
    except Exception:  # noqa: BLE001 — план одного сервиса мог упасть
        for key, service, name, prefix, template, resolution, allow in _plan_specs():
            if services is not None and service not in services:
                continue
            try:
                plans[key] = build_plan(
                    service,
                    name,
                    prefix,
                    template,
                    resolution_override=resolution,
                    allow_remux=allow,
                )
            except UpstreamError as exc:
                failed[key] = exc.message
            except Exception as exc:  # noqa: BLE001
                failed[key] = str(exc)[:200]

    for key, plan in plans.items():
        if services is not None and plan.get("service") not in services:
            continue
        try:
            applied[key] = apply_plan(plan)
        except UpstreamError as exc:
            failed[key] = exc.message
        except Exception as exc:  # noqa: BLE001 — отчёт важнее падения обвязки
            failed[key] = str(exc)[:200]

    if applied:
        from ..runtime_settings import save_setting

        for key, field in PROFILE_FIELDS.items():
            if key in applied:
                save_setting(db, field, int(applied[key]["id"]))
    return {"applied": applied, "failed": failed}
