from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Any, Literal

Profile = Literal["1080p_ru", "4k_hdr_ru", "original_subs", "any"]

PROFILE_LABELS: dict[str, str] = {
    "1080p_ru": "1080p + русская озвучка",
    "4k_hdr_ru": "4K HDR + русская озвучка",
    "original_subs": "Оригинал + субтитры",
    "any": "Любое качество",
}

PROFILE_MIN_HEIGHT: dict[str, int] = {
    "1080p_ru": 1080,
    "4k_hdr_ru": 2160,
    "original_subs": 720,
    "any": 0,
}

_RESOLUTION_RE = re.compile(
    r"(?<!\d)(2160p|2160|4k|uhd|1080p|1080i|1080|720p|720|576p|480p|480)(?!\d)",
    re.IGNORECASE,
)
_HDR_RE = re.compile(
    # «hdr» внутри HDRezka/HDRip — не HDR: нужны границы слова
    r"(?<![a-z0-9])(hdr10\+?|hdr|dolby[ ._-]?vision|do[. _-]?vi|dv)(?![a-z0-9])",
    re.IGNORECASE,
)
_RU_RE = re.compile(
    r"(?<![a-zа-я])(rus|russian|russ|dub|mvo|dvo|avo|duplicated|лиценз\w*|дубляж\w*|"
    r"дублирован\w*|"
    r"многоголос\w*|двухголос\w*|одноголос\w*|pazl|hdrezka|jaskier|newstudio|кубик\w*)(?![a-zа-я])",
    re.IGNORECASE,
)
# Nyaa: русские дубли от Kira выходят как «… Kira [SEV]»; имя персонажа
# без [SEV] маркером озвучки не считается
_KIRA_RE = re.compile(r"\bkira\b(?=\s*\[sev\])", re.IGNORECASE)
_OTHER_AUDIO_RE = re.compile(
    r"(?<![a-z])(eng|english|ukr|ukrainian|ger|german|fre|french|ita|spanish|jpn|"
    r"kor|chi|por)(?![a-z])",
    re.IGNORECASE,
)
_SOURCE_RE = re.compile(
    r"(blu[ ._-]?ray|bdrip|brrip|bdremux|remux|web[ ._-]?dl|webrip|hdtv|dvdrip|dvd)",
    re.IGNORECASE,
)

_CODEC_RE = re.compile(
    r"(?<![a-z0-9])(x265|h[ .]?265|hevc|x264|h[ .]?264|avc|av1|xvid|divx)(?![a-z0-9])",
    re.IGNORECASE,
)
_BITDEPTH_RE = re.compile(r"(?<!\d)(8|10)[ .-]?bit(?!\d)", re.IGNORECASE)
_AUDIO_CODEC_RE = re.compile(
    r"(?<![a-z])(truehd|atmos|dts[ .-]?hd(?:[ .-]?ma)?|dts[ .-]?x|dts|"
    r"e[ .-]?ac3|ddp|ac3|aac|flac|lpcm|opus)(?![a-z])",
    re.IGNORECASE,
)
_CHANNELS_RE = re.compile(
    r"(?<!\d)(7[ .]1|5[ .]1|2[ .]0|1[ .]0|mono|stereo)(?!\d)", re.IGNORECASE
)
_SUBTITLES_RE = re.compile(r"(softsub|hardsub|\bsubs?\b|субтитр\w*)", re.IGNORECASE)
_3D_RE = re.compile(
    r"(?<![a-z0-9])(3d|half[ ._-]?ou|hou|hsbs|sbs)(?![a-z0-9])", re.IGNORECASE
)
_SUB_LANGS_RE = re.compile(r"(rus|eng|ukr|ger|fre|ita|spa|jpn|kor|chi)", re.IGNORECASE)
_CAM_RE = re.compile(
    r"(?<![a-z])(camrip|cam|telesync|ts|scr|screener|dvdscr|hdcam)(?![a-z])",
    re.IGNORECASE,
)
_GROUP_RE = re.compile(r"-([A-Za-z0-9]{2,20})$")

_STUDIOS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"кубик", re.IGNORECASE), "Кубик в кубе"),
    (re.compile(r"jaskier", re.IGNORECASE), "Jaskier"),
    (re.compile(r"hdrezka", re.IGNORECASE), "HDrezka"),
    (re.compile(r"newstudio", re.IGNORECASE), "NewStudio"),
    (re.compile(r"lostfilm", re.IGNORECASE), "LostFilm"),
    (re.compile(r"кириллица", re.IGNORECASE), "Кириллица"),
    (re.compile(r"лиценз", re.IGNORECASE), "Лицензия"),
    (re.compile(r"coldfilm", re.IGNORECASE), "ColdFilm"),
    (re.compile(r"viruseproject", re.IGNORECASE), "ViruseProject"),
    (re.compile(r"baibako", re.IGNORECASE), "BaibaKo"),
    (re.compile(r"selena international", re.IGNORECASE), "Selena International"),
    (re.compile(r"амедиа", re.IGNORECASE), "Амедиа"),
    (re.compile(r"св-дубль", re.IGNORECASE), "СВ-Дубль"),
    (re.compile(r"ideafilm", re.IGNORECASE), "IdeaFilm"),
    (re.compile(r"shiza project", re.IGNORECASE), "SHIZA Project"),
    (re.compile(r"animevost", re.IGNORECASE), "AnimeVost"),
)

_EDITIONS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"imax", re.IGNORECASE), "IMAX"),
    (re.compile(r"extended", re.IGNORECASE), "Extended"),
    (re.compile(r"director'?s[ .-]?cut|режисс[её]рск", re.IGNORECASE), "Director's Cut"),
    (re.compile(r"uncut", re.IGNORECASE), "Uncut"),
    (re.compile(r"remastered", re.IGNORECASE), "Remastered"),
    (re.compile(r"theatrical", re.IGNORECASE), "Theatrical"),
)

_DUB_KINDS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?<![a-z])(mvo|многоголос\w*)(?![a-z])", re.IGNORECASE), "Многоголосый"),
    (re.compile(r"(?<![a-z])(dvo|двухголос\w*)(?![a-z])", re.IGNORECASE), "Двухголосый"),
    (re.compile(r"(?<![a-z])(avo|одноголос\w*)(?![a-z])", re.IGNORECASE), "Одноголосый"),
    (re.compile(r"(дубляж\w*|dub)", re.IGNORECASE), "Дубляж"),
)

_RESOLUTION_MAP = {
    "2160p": 2160, "2160": 2160, "4k": 2160, "uhd": 2160,
    "1080p": 1080, "1080i": 1080, "1080": 1080,
    "720p": 720, "720": 720,
    "576p": 576,
    "480p": 480, "480": 480,
}

# Правдоподобие размера: сколько мегабайт в минуту физически возможно для
# качества. Radarr угадывает качество по имени, когда в нём нет тегов, и
# крупному релизу достаётся 720p. По этим потолкам видно, что качество
# распознано неверно.
MAX_MB_PER_MIN: dict[int, int] = {480: 20, 576: 20, 720: 45, 1080: 130, 2160: 400}
# Если длительность неизвестна — абсолютный потолок размера.
MAX_SIZE_GIB: dict[int, float] = {480: 3.0, 576: 3.0, 720: 6.0, 1080: 20.0, 2160: 60.0}


def quality_resolution(name: str | None) -> int:
    """«Bluray-1080p» → 1080; «Unknown» → 0."""
    tail = str(name or "").rsplit("-", 1)[-1].removesuffix("p")
    return int(tail) if tail.isdigit() else 0


QUALITY_MIN_RESOLUTION: dict[str, int] = {
    "720p": 720,
    "1080p": 1080,
    "4k": 2160,
}


def meets_quality(requested: str | None, file_quality: str | None) -> bool:
    """Файл не ниже запрошенного качества.

    Неизвестное качество файла не считаем поводом для тревоги: Radarr мог
    не распознать имя, а заявку нельзя навсегда оставить «в поиске».
    """
    need = QUALITY_MIN_RESOLUTION.get(str(requested or "").lower())
    actual = quality_resolution(file_quality)
    if not need or not actual:
        return True
    return actual >= need


def size_contradicts_quality(
    size: int, quality: str | None, runtime_minutes: int = 0
) -> bool:
    """Размер не сходится с заявленным качеством — верить качеству нельзя."""
    resolution = quality_resolution(quality)
    size = int(size or 0)
    if not resolution or size <= 0:
        return False
    minutes = int(runtime_minutes or 0)
    if minutes > 0:
        ceiling = MAX_MB_PER_MIN.get(resolution)
        return bool(ceiling) and size / 2**20 / minutes > ceiling
    ceiling_gib = MAX_SIZE_GIB.get(resolution)
    return bool(ceiling_gib) and size > ceiling_gib * 2**30


def resolution_from_size(size: int, runtime_minutes: int = 0) -> int | None:
    """Наименьшее качество, для которого такой размер правдоподобен."""
    size = int(size or 0)
    if size <= 0:
        return None
    minutes = int(runtime_minutes or 0)
    if minutes > 0:
        mb_per_min = size / 2**20 / minutes
        for resolution in (480, 576, 720, 1080, 2160):
            if mb_per_min <= MAX_MB_PER_MIN[resolution]:
                return resolution
        return 2160
    gib = size / 2**30
    for resolution in (480, 576, 720, 1080, 2160):
        if gib <= MAX_SIZE_GIB[resolution]:
            return resolution
    return 2160


@dataclass
class ReleaseInfo:
    resolution: int | None = None
    resolution_label: str | None = None
    hdr: bool = False
    hdr_known: bool = False
    audio_language: str | None = None  # "ru" | "other" | None (unknown)
    source: str | None = None
    codec: str | None = None
    bit_depth: int | None = None
    audio_codec: str | None = None
    audio_channels: str | None = None
    audio_kind: str | None = None
    studio: str | None = None
    subtitles: str | None = None
    edition: list[str] = field(default_factory=list)
    cam: bool = False
    is_3d: bool = False
    release_group: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class QualityVerdict:
    matches: bool | None  # True / False / None (unknown)
    reason: str
    info: ReleaseInfo


def parse_release_title(raw: str) -> ReleaseInfo:
    match = _RESOLUTION_RE.search(raw)
    resolution = None
    label = None
    if match:
        key = match.group(1).lower()
        resolution = _RESOLUTION_MAP.get(key)
        if resolution:
            label = f"{resolution}p"

    hdr_known = bool(_HDR_RE.search(raw))
    audio: str | None = None
    if _RU_RE.search(raw) or _KIRA_RE.search(raw):
        audio = "ru"
    elif _OTHER_AUDIO_RE.search(raw):
        audio = "other"

    source_match = _SOURCE_RE.search(raw)
    source = source_match.group(1).lower().replace(" ", "-") if source_match else None

    codec_match = _CODEC_RE.search(raw)
    codec = _codec_label(codec_match.group(1)) if codec_match else None

    depth_match = _BITDEPTH_RE.search(raw)
    bit_depth = int(depth_match.group(1)) if depth_match else None

    audio_matches = [m.group(1) for m in _AUDIO_CODEC_RE.finditer(raw)]
    audio_codec = _audio_codec_label(audio_matches)
    channels_match = _CHANNELS_RE.search(raw)
    audio_channels = channels_match.group(1).replace(" ", ".") if channels_match else None

    audio_kind = next(
        (label for pattern, label in _DUB_KINDS if pattern.search(raw)), None
    )
    studio = next((label for pattern, label in _STUDIOS if pattern.search(raw)), None)
    edition = [label for pattern, label in _EDITIONS if pattern.search(raw)]

    subtitles = None
    if _SUBTITLES_RE.search(raw):
        subtitles = "SoftSub" if re.search(r"softsub", raw, re.IGNORECASE) else "Есть"
        langs = {
            lang.capitalize() for lang in _SUB_LANGS_RE.findall(raw)
        }
        if langs:
            subtitles = f"{subtitles} · {'/'.join(sorted(langs))}"

    without_ext = re.sub(r"\.(mkv|mp4|avi|m4v|ts|mov|webm)$", "", raw, flags=re.IGNORECASE)
    group_match = _GROUP_RE.search(without_ext)
    release_group = (
        group_match.group(1)
        if group_match and not _RESOLUTION_RE.fullmatch(group_match.group(1))
        else None
    )

    return ReleaseInfo(
        resolution=resolution,
        resolution_label=label,
        hdr=hdr_known,
        hdr_known=hdr_known,
        audio_language=audio,
        source=source,
        codec=codec,
        bit_depth=bit_depth,
        audio_codec=audio_codec,
        audio_channels=audio_channels,
        audio_kind=audio_kind,
        studio=studio,
        subtitles=subtitles,
        edition=edition,
        cam=bool(_CAM_RE.search(raw)),
        is_3d=bool(_3D_RE.search(raw)),
        release_group=release_group,
    )


_CODEC_LABELS = {
    "x264": "H.264",
    "h264": "H.264",
    "h.264": "H.264",
    "avc": "H.264",
    "x265": "H.265",
    "h265": "H.265",
    "h.265": "H.265",
    "hevc": "H.265",
    "av1": "AV1",
    "xvid": "XviD",
    "divx": "DivX",
}

_AUDIO_LABELS = {
    "truehd": "TrueHD",
    "atmos": "Atmos",
    "dtshdma": "DTS-HD MA",
    "dts-hd ma": "DTS-HD MA",
    "dtshd": "DTS-HD",
    "dts-hd": "DTS-HD",
    "dtsx": "DTS:X",
    "dts-x": "DTS:X",
    "dts": "DTS",
    "eac3": "E-AC3",
    "e-ac3": "E-AC3",
    "ddp": "E-AC3",
    "ac3": "AC3",
    "aac": "AAC",
    "flac": "FLAC",
    "lpcm": "LPCM",
    "opus": "Opus",
}


def _label_key(value: str) -> str:
    return re.sub(r"[ ._-]", "", value.lower())


def _codec_label(value: str) -> str:
    return _CODEC_LABELS.get(_label_key(value), value.upper())


def _audio_codec_label(matches: list[str]) -> str | None:
    if not matches:
        return None
    labels: list[str] = []
    for value in matches:
        label = _AUDIO_LABELS.get(_label_key(value), value.upper())
        if label not in labels:
            labels.append(label)
    return " ".join(labels[:2])


def evaluate_release(raw: str, profile: str) -> QualityVerdict:
    info = parse_release_title(raw)
    return evaluate_info(info, profile)


def evaluate_info(info: ReleaseInfo, profile: str) -> QualityVerdict:
    if profile not in PROFILE_MIN_HEIGHT:
        return QualityVerdict(False, f"unknown quality profile '{profile}'", info)

    if profile == "any":
        if info.resolution is None:
            return QualityVerdict(None, "resolution unknown", info)
        return QualityVerdict(True, "any quality", info)

    min_height = PROFILE_MIN_HEIGHT[profile]

    if info.resolution is None:
        return QualityVerdict(None, "resolution unknown", info)

    if info.resolution < min_height:
        return QualityVerdict(False, f"resolution {info.resolution}p < {min_height}p", info)

    # XviD/DivX в 1080p/4K — почти всегда SD или апскейл с «1080p» в названии
    if profile in ("1080p_ru", "4k_hdr_ru") and (info.codec or "").lower() in (
        "xvid",
        "divx",
    ):
        return QualityVerdict(False, "XviD/DivX несовместим с 1080p/4K", info)

    if profile in ("1080p_ru", "4k_hdr_ru"):
        if info.audio_language is None:
            return QualityVerdict(None, "audio language unknown", info)
        if info.audio_language != "ru":
            return QualityVerdict(False, "no russian audio", info)

    if profile == "4k_hdr_ru" and not info.hdr:
        return QualityVerdict(False, "HDR not detected", info)

    return QualityVerdict(True, "matches profile", info)


def library_quality_label(height: int | None, hdr: bool = False) -> str | None:
    if not height:
        return None
    if height >= 2000:
        return "4K HDR" if hdr else "4K"
    if height >= 1000:
        return "1080p"
    if height >= 700:
        return "720p"
    return f"{height}p"


def library_matches_profile(height: int | None, profile: str, hdr: bool = False) -> bool | None:
    """Jellyfin exposes resolution (and HDR), not audio language.

    Audio is assumed to be handled by the user's library; resolution is the
    comparable dimension. Unknown height produces None, never a false 'ok'.
    """
    if not height:
        return None
    if profile == "any":
        return True
    min_height = PROFILE_MIN_HEIGHT.get(profile)
    if min_height is None:
        return None
    if height < min_height:
        return False
    if profile == "4k_hdr_ru" and not hdr:
        return False
    return True


def _normalize_name(value: str | None) -> str:
    # \w в Python 3 юникодный: сохраняет тамильские, тайские и любые
    # другие письменности, иначе от «மூக்குத்தி அம்மன் 2» оставалась «2»
    return re.sub(r"[^\w]+", " ", (value or "").lower()).strip()


_YEAR_TOKEN = re.compile(r"\b(19|20)\d{2}\b")


def _years_in(title: str | None) -> set[int]:
    return {int(match.group(0)) for match in _YEAR_TOKEN.finditer(title or "")}


def release_year_mismatch(
    release_title: str | None, *names: str | None, year: int | None = None
) -> bool:
    """Год в имени релиза расходится с годом фильма больше чем на год.

    Годы, входящие в само название («1917», «Blade Runner 2049»), не
    считаются годом релиза. Если года в имени нет, сравнивать нечего —
    расхождения нет.
    """
    if not year or not release_title:
        return False
    name_years: set[int] = set()
    for name in names:
        name_years |= _years_in(name)
    release_years = _years_in(release_title) - name_years
    try:
        wanted = int(year)
    except (TypeError, ValueError):
        return False
    return bool(release_years) and all(
        abs(item - wanted) > 1 for item in release_years
    )


def is_relevant_release(
    release_title: str, *names: str | None, year: int | None = None
) -> bool:
    """Относится ли релиз к искомому тайтлу (по названию или оригиналу).

    Индексаторы иногда игнорируют запрос и отдают популярное — например,
    на запрос «12 12 12» приходит «Записки аптекаря». Такие релизы
    отбрасываем по фразе или пересечению значимых слов.

    Если известен год фильма, отсеиваем одноимённые релизы другого года:
    «Ebenezer (1998)» не должен считаться релизом «Ebenezer» 2026. Годы,
    входящие в само название («1917», «Blade Runner 2049»), не считаются
    годом релиза. Допуск ±1 год: трекеры часто указывают год премьеры, а
    TMDb — мировой прокат.
    """
    release = _normalize_name(release_title)
    if not release:
        return False
    release_words = set(release.split())
    matched = False
    for name in names:
        normalized = _normalize_name(name)
        if not normalized:
            continue
        if normalized in release:
            matched = True
            break
        words = [word for word in set(normalized.split()) if len(word) >= 3]
        if words:
            hits = sum(1 for word in words if word in release_words)
            if hits / len(words) >= 0.7:
                matched = True
                break
    if not matched:
        return False
    if year:
        if release_year_mismatch(release_title, *names, year=year):
            return False
    return True


def rank_releases(
    releases: list[dict[str, Any]], profile: str
) -> list[dict[str, Any]]:
    """Сортировка релизов: соответствие профилю, сеятели, размер."""

    def score(release: dict[str, Any]) -> tuple:
        verdict = evaluate_release(str(release.get("title", "")), profile)
        return (
            {True: 2, None: 1, False: 0}[verdict.matches],
            int(release.get("seeders") or 0),
            int(release.get("size") or 0),
        )

    return sorted(releases, key=score, reverse=True)


def pick_best_release(
    releases: list[dict[str, Any]], profile: str
) -> tuple[dict[str, Any] | None, QualityVerdict | None]:
    """Pick the best matching release. Returns (None, None) if list is empty."""
    best: tuple[dict[str, Any], QualityVerdict, tuple] | None = None
    for release in releases:
        raw_title = str(release.get("title", ""))
        verdict = evaluate_release(raw_title, profile)
        score = (
            {True: 2, None: 1, False: 0}[verdict.matches],
            int(release.get("seeders") or 0),
            int(release.get("size") or 0),
        )
        if best is None or score > best[2]:
            best = (release, verdict, score)
    if best is None:
        return None, None
    return best[0], best[1]
