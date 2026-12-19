from __future__ import annotations

import base64
import gzip
import hashlib
import logging
import re
import threading
import time
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Any
from urllib.parse import quote, urljoin, urlparse
from xml.etree import ElementTree as ET

from ..cache import cache, make_key
from ..config import get_settings
from ..http import UpstreamError, get_http
from ..mocks import fixtures
from . import iptv_epg, net_guard
from .base import cached_call

log = logging.getLogger(__name__)

MSK = timezone(timedelta(hours=3))

# часть CDN отдаёт поток только браузерному клиенту с Referer своего сайта
CHROME_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)

_ATTR_RE = re.compile(r'([\w-]+)="([^"]*)"')


@dataclass
class Stream:
    """Один поток канала. Метаданные — производные от источника и проверки."""

    stream_id: str
    url: str
    stream_type: str = "hls"
    source_name: str = ""
    source_type: str = "catalog"
    is_official: bool = False
    # статус источника для подписи в интерфейсе, см. _permission()
    permission: str = "public_catalog"
    source_page: str | None = None
    # резерв из каталога: пробуем только если других живых потоков нет
    reserve: bool = False
    priority: int = 3
    resolution: str | None = None
    height: int | None = None
    bitrate: int | None = None
    availability: str = "unknown"
    last_checked: str | None = None


@dataclass
class Channel:
    id: str
    name: str
    group: str | None
    logo: str | None
    url: str
    tvg_id: str | None = None
    quality: str | None = None
    bitrate: int | None = None
    format: str = "hls"
    streams: list[Stream] = field(default_factory=list)


# Источники потоков в порядке приоритета из ТЗ.
# «Официальности» CDN-ссылок из каталогов мы не подтверждаем, поэтому
# метка `is_official` ставится только проверенным источникам (пока таких нет).
SOURCE_PRIORITY = {
    "official": 0,  # подтверждённый официальный поток вещателя
    "cdn": 1,  # CDN-адрес вещателя из официального списка кандидатов
    "provider": 2,  # плейлист пользователя
    "free-tv": 3,  # проверенный сторонний каталог
    "catalog": 4,  # широкий каталог iptv-org (резерв)
}
SOURCE_NAMES = {
    "official": "Официальный поток",
    "cdn": "CDN вещателя",
    "provider": "Провайдер",
    "free-tv": "Free-TV",
    "catalog": "iptv-org",
}
OFFICIAL_SOURCES = {"official"}

_QUALITY_RANK = {"4K": 4, "1080p": 3, "720p": 2, "SD": 1}


# Первый канал: ссылка на поток выдаётся официальным API 1tv.ru и живёт
# недолго, поэтому в каталоге хранится маркер, а не сам адрес.
ONE_TV_STREAM = "1tv://live"
ONE_TV_API = "https://stream.1tv.ru/api/playlist/1tvch-v1_as_array.json"
DASH_PROXY_PATH = "/api/iptv/dash"


def _stream_type(url: str) -> str:
    if url == ONE_TV_STREAM:
        return "dash"
    return "dash" if (url or "").lower().split("?")[0].endswith(".mpd") else "hls"


def resolve_one_tv() -> str | None:
    """Свежий подписанный DASH-адрес Первого канала (API 1tv.ru, без DRM)."""
    settings = get_settings()
    if settings.is_mock:
        return None

    def load() -> dict[str, Any]:
        response = get_http().request(
            "iptv",
            "GET",
            ONE_TV_API,
            headers={"User-Agent": CHROME_UA, "Referer": "https://www.1tv.ru/"},
            timeout=10,
            max_retries=0,
        )
        payload = response.json()
        mpd = payload.get("mpd") or []
        return {"url": mpd[0]} if mpd else {}

    try:
        cached = cached_call("iptv", make_key("iptv", "1tv-resolve"), 20, load)
    except Exception:
        return None
    return cached.get("url") if isinstance(cached, dict) else None


def rewrite_mpd(text: str, base_url: str) -> str:
    """MPD -> наши ссылки: плеер ходит через /api/iptv/dash."""

    def to_proxy(value: str) -> str:
        absolute = urljoin(base_url, value.strip())
        # $Number%09d$ и подобные шаблоны dash.js подставляет сам —
        # их нельзя кодировать, иначе сегменты не находятся
        placeholders: list[str] = []

        def keep(match: re.Match[str]) -> str:
            placeholders.append(match.group(0))
            return f"__dashph{len(placeholders) - 1}__"

        protected = re.sub(r"\$[^$]*\$", keep, absolute)
        encoded = quote(protected, safe="")
        for index, placeholder in enumerate(placeholders):
            encoded = encoded.replace(f"__dashph{index}__", placeholder)
        return f"{DASH_PROXY_PATH}?url={encoded}"

    text = re.sub(
        r'(\b(?:media|initialization|sourceURL)=")([^"]+)"',
        lambda match: f"{match.group(1)}{to_proxy(match.group(2))}\"",
        text,
    )
    return re.sub(
        r"<BaseURL>([^<]+)</BaseURL>",
        lambda match: f"<BaseURL>{to_proxy(match.group(1))}</BaseURL>",
        text,
    )


def _stream_id(url: str) -> str:
    digest = hashlib.sha1((url or "").encode("utf-8")).hexdigest()[:10]
    return f"s{digest}"


# Статусы источника. Официальным открытым считается только тот, у которого
# есть документированный API/разрешение; CDN вещателя — «официальный
# веб-плеер», потому что внешняя интеграция не документирована.
#   official_public | official_web_player | licensed_partner
#   public_catalog  | user_playlist      | subscription
#   drm             | unverified         | unavailable
OFFICIAL_HOSTS: dict[str, str] = {
    "live.smotrim.ru": "https://smotrim.ru/",
    "tvspas.mediacdn.ru": "https://spastv.ru/",
    "spas.mediacdn.ru": "https://spastv.ru/",
    "tvchannelstream1.tvzvezda.ru": "https://tvzvezda.ru/",
    "hls.mirtv.cdnvideo.ru": "https://mirtv.ru/",
    "cdn.ntv.ru": "https://www.ntv.ru/",
}


def _permission(url: str, source: str) -> tuple[str, str | None]:
    """Статус источника и страница-первоисточник для подписи в интерфейсе."""
    if url == ONE_TV_STREAM:
        return "official_public", "https://www.1tv.ru/live"
    page = OFFICIAL_HOSTS.get(urlparse(url).hostname or "")
    if page:
        return "official_web_player", page
    if source == "provider":
        return "user_playlist", None
    return "public_catalog", None


def _make_stream(url: str, source: str) -> Stream:
    permission, source_page = _permission(url, source)
    return Stream(
        stream_id=_stream_id(url),
        url=url,
        stream_type=_stream_type(url),
        source_name=SOURCE_NAMES.get(source, source),
        source_type=source,
        is_official=source in OFFICIAL_SOURCES,
        permission=permission,
        source_page=source_page,
        priority=SOURCE_PRIORITY.get(source, 5),
    )


def _quality_rank(label: str | None) -> int:
    return _QUALITY_RANK.get(label or "", 0)


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-") or "channel"


def _split_extinf(line: str) -> tuple[dict[str, str], str]:
    """Отделяет атрибуты от названия: запятая внутри кавычек не считается."""
    in_quotes = False
    split_at = -1
    for index, char in enumerate(line):
        if char == '"':
            in_quotes = not in_quotes
        elif char == "," and not in_quotes:
            split_at = index
            break
    attrs_part = line[:split_at] if split_at >= 0 else line
    name = line[split_at + 1 :].strip() if split_at >= 0 else ""
    return dict(_ATTR_RE.findall(attrs_part)), name


def parse_playlist(text: str) -> list[Channel]:
    """M3U/M3U8: #EXTINF с атрибутами tvg-id, tvg-logo, group-title."""
    channels: list[Channel] = []
    pending: dict[str, str] | None = None
    for raw_line in (text or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("#EXTINF"):
            attrs, name = _split_extinf(line)
            pending = {**attrs, "name": name}
            continue
        if line.startswith("#"):
            continue
        if pending is None:
            continue
        name = pending.get("name") or pending.get("tvg-name") or ""
        identifier = pending.get("tvg-id") or _slug(name) or _slug(line)
        channels.append(
            Channel(
                id=identifier,
                name=name or identifier,
                group=pending.get("group-title") or None,
                logo=pending.get("tvg-logo") or None,
                url=line,
                tvg_id=pending.get("tvg-id") or None,
            )
        )
        pending = None
    return channels


def parse_xmltv_time(value: str | None) -> datetime | None:
    if not value:
        return None
    raw = value.strip()
    for fmt in ("%Y%m%d%H%M%S %z", "%Y%m%d%H%M%S"):
        try:
            parsed = datetime.strptime(raw, fmt)
        except ValueError:
            continue
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=MSK)
    return None


def parse_xmltv(text: str) -> tuple[dict[str, str], list[dict[str, Any]]]:
    """XMLTV -> (id канала -> display-name, список программ)."""
    root = ET.fromstring(text)
    channels: dict[str, str] = {}
    for node in root.findall("channel"):
        channel_id = node.get("id") or ""
        name = (node.findtext("display-name") or "").strip()
        if channel_id and name:
            channels[channel_id] = name
    programs: list[dict[str, Any]] = []
    for node in root.findall("programme"):
        start = parse_xmltv_time(node.get("start"))
        stop = parse_xmltv_time(node.get("stop"))
        if not start or not stop:
            continue
        programs.append(
            {
                "channel": node.get("channel") or "",
                "start": start,
                "stop": stop,
                "title": (node.findtext("title") or "").strip(),
                "desc": (node.findtext("desc") or "").strip() or None,
                "category": (node.findtext("category") or "").strip() or None,
            }
        )
    return channels, programs


FREE_TV_FEDERAL: dict[str, str] = {
    "ChannelOne.ru": "Первый канал",
    "Russia1.ru": "Россия 1",
    "Match.ru": "Матч ТВ",
    "NTV.ru": "НТВ",
    "5Kanal.ru": "Пятый канал",
    "RussiaK.ru": "Россия К",
    "Russia24.ru": "Россия 24",
    "Karusel.ru": "Карусель",
    "OTR.ru": "ОТР",
    "TVCentr.ru": "ТВ Центр",
    "RENTV.ru": "РЕН ТВ",
    "TelekanalSpas.ru": "Спас",
    "STS.ru": "СТС",
    "Domashniy.ru": "Домашний",
    "TV3.ru": "ТВ-3",
    "Pyatnitsa.ru": "Пятница!",
    "TelekanalZvezda.ru": "Звезда",
    "Mir.ru": "Мир",
    "TNT.ru": "ТНТ",
    "MuzTV.ru": "Муз-ТВ",
}

# Дополнительные варианты потоков из официальных CDN (только реальные URL).
EXTRA_STREAMS: dict[str, list[str]] = {
    "Russia24.ru": [
        # официальный CDN ВГТРК (Smotrim), проверен: 1080p, 200 OK
        "https://live.smotrim.ru/vgtrk/0/russia24-hd/index.m3u8",
        "https://vgtrkregion-reg.cdnvideo.ru/vgtrk/0/russia24-hd/1080p.m3u8",
        "https://vgtrkregion-reg.cdnvideo.ru/vgtrk/0/russia24-hd/720p.m3u8",
    ],
    "ChannelOne.ru": [
        ONE_TV_STREAM,
        "https://edge1.1internet.tv/dash-live2/streams/1tv-dvr/1tvdash.mpd",
    ],
    "TelekanalSpas.ru": [
        # официальный CDN вещателя (spastv.ru), проверен 13.11.2026:
        # 200 OK, HLS до 1024x576, без DRM
        "https://tvspas.mediacdn.ru/cdn/spas/playlist.m3u8",
    ],
}

# Резервные потоки из публичных каталогов: официальность не подтверждена,
# поэтому приоритет и статус — как у каталога (`public_catalog`).
# Адреса ngenix проверены 13.11.2026: 200 OK, HLS 450p, сегменты 1–9 МБ/с.
_NGENIX = "https://zabava-htlive.cdn.ngenix.net/hls/{}/variant.m3u8"

# Альтернативы, которые конкурируют с остальными потоками на общих правилах.
CATALOG_STREAMS: dict[str, list[str]] = {
    "2x2.ru": [
        # публичный каталог ngenix; провайдерские адреса не публикуем
        _NGENIX.format("CH_2X2"),
    ],
}

# Резервы «последней надежды»: 450p, включаются только когда другие потоки
# канала мертвы, чтобы не подменять работающий источник низким качеством.
RESERVE_STREAMS: dict[str, list[str]] = {
    "ChannelOne.ru": [_NGENIX.format("CH_1TVSD")],
    "Russia1.ru": [_NGENIX.format("CH_RUSSIA1")],
    "RussiaK.ru": [_NGENIX.format("CH_RUSSIAK")],
    "Russia24.ru": [_NGENIX.format("CH_RUSSIA24")],
    "NTV.ru": [_NGENIX.format("CH_NTV")],
    "5Kanal.ru": [_NGENIX.format("CH_5TV")],
    "Karusel.ru": [_NGENIX.format("CH_KARUSEL")],
    "OTR.ru": [_NGENIX.format("CH_OTR")],
    "TVCentr.ru": [_NGENIX.format("CH_TVC")],
    "RENTV.ru": [_NGENIX.format("CH_RENTV")],
    "TelekanalSpas.ru": [_NGENIX.format("CH_SPAS")],
    "STS.ru": [_NGENIX.format("CH_STS")],
    "Domashniy.ru": [_NGENIX.format("CH_DOMASHNIY")],
    "TV3.ru": [_NGENIX.format("CH_TV3")],
    "Pyatnitsa.ru": [_NGENIX.format("CH_PYATNIZZA")],
    "TelekanalZvezda.ru": [_NGENIX.format("CH_ZVEZDA")],
    "Mir.ru": [_NGENIX.format("CH_MIR")],
    "TNT.ru": [_NGENIX.format("CH_TNT")],
    "MuzTV.ru": [_NGENIX.format("CH_MUZTV")],
    "Che.ru": [_NGENIX.format("CH_PERETZ")],
    "Solnce.ru": [_NGENIX.format("CH_DISNEY")],
    "STSLove.ru": [_NGENIX.format("CH_STSLOVE")],
    "Subbota.ru": [_NGENIX.format("CH_SUPER")],
    "TNT4.ru": [_NGENIX.format("CH_TNT4")],
    "U.ru": [_NGENIX.format("CH_U")],
}

_ROW_URL_RE = re.compile(r"\((https?://[^)]+)\)")
_ROW_LOGO_RE = re.compile(r'src="([^"]+)"')
_ROW_CLEAN_RE = re.compile(r"[ⓈⒼⓎⓄⓋ]")
_QUALITY_SUFFIX_RE = re.compile(r"\s*\((?:\d{3,4}p|FHD|HD|UHD|4K)\)\s*$", re.IGNORECASE)


def _free_tv_text() -> str:
    settings = get_settings()
    url = (settings.iptv_free_tv_url or "").strip()
    if not url:
        return ""
    return net_guard.safe_get("iptv", url).text


def parse_free_tv(text: str) -> list[Channel]:
    """Таблица Free-TV: | # | Channel | [>](url) | logo | EPG id |."""
    channels: list[Channel] = []
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line.startswith("|"):
            continue
        parts = [part.strip() for part in line.strip("|").split("|")]
        if len(parts) < 5:
            continue
        tvg_id = parts[4].strip()
        name = FREE_TV_FEDERAL.get(tvg_id)
        if not name:
            continue
        url_match = _ROW_URL_RE.search(parts[2])
        if not url_match:
            continue
        logo_match = _ROW_LOGO_RE.search(parts[3])
        channels.append(
            Channel(
                id=tvg_id,
                name=name,
                group="Федеральные",
                logo=logo_match.group(1) if logo_match else None,
                url=url_match.group(1),
                tvg_id=tvg_id,
            )
        )
    return channels


def _free_tv_channels() -> list[Channel]:
    settings = get_settings()
    if settings.is_mock:
        return []

    def load() -> list[dict[str, Any]]:
        return [asdict(channel) for channel in parse_free_tv(_free_tv_text())]

    try:
        cached = cached_call(
            "iptv",
            make_key("iptv", "free-tv2", settings.iptv_free_tv_url),
            settings.iptv_free_tv_ttl,
            load,
        )
    except Exception:
        return []
    return [Channel(**item) for item in cached]


def _quality_label(height: int | None) -> str | None:
    if not height:
        return None
    if height >= 2000:
        return "4K"
    if height >= 1000:
        return "1080p"
    if height >= 700:
        return "720p"
    return "SD"


def probe_stream(url: str, *, force: bool = False) -> dict[str, Any]:
    """Реальное качество потока по манифесту, без догадок по названию.

    `force=True` — сетевой запрос в обход кэша (плановая проверка потоков).
    """
    settings = get_settings()
    if settings.is_mock:
        return {"ok": True, "quality": None, "height": None, "bitrate": None, "format": "hls"}

    def load() -> dict[str, Any]:
        target = url
        if url == ONE_TV_STREAM:
            target = resolve_one_tv() or ""
            if not target:
                raise UpstreamError("iptv", "1tv: не удалось получить ссылку")
        parsed_url = urlparse(target)
        headers = {
            "User-Agent": CHROME_UA,
            "Referer": f"{parsed_url.scheme}://{parsed_url.netloc}/",
        }
        response = net_guard.safe_get(
            "iptv",
            target,
            headers=headers,
            # проверка потока не должна ждать ретраев и больших Retry-After;
            # читаем только начало манифеста, иначе живой MPEG-TS читается вечно
            timeout=6.0,
            max_retries=0,
            max_bytes=262_144,
        )
        content_type = response.headers.get("content-type", "")
        text = response.text
        is_dash = (
            target.lower().split("?")[0].endswith(".mpd")
            or "dash+xml" in content_type
        )
        heights: list[int] = []
        bitrates: list[int] = []
        if is_dash:
            for width, height, bandwidth in re.findall(
                r'width="(\d+)"[^>]*height="(\d+)"[^>]*bandwidth="(\d+)"',
                text,
            ):
                heights.append(int(height))
                bitrates.append(int(bandwidth))
        else:
            for match in re.finditer(
                r"#EXT-X-STREAM-INF:([^\n]+)", text, re.IGNORECASE
            ):
                attrs = match.group(1)
                res = re.search(r"RESOLUTION=(\d+)x(\d+)", attrs)
                if res:
                    heights.append(int(res.group(2)))
                bw = re.search(r"BANDWIDTH=(\d+)", attrs)
                if bw:
                    bitrates.append(int(bw.group(1)))
        height = max(heights) if heights else None
        return {
            "ok": True,
            "quality": _quality_label(height),
            "height": height,
            "bitrate": max(bitrates) if bitrates else None,
            "format": "dash" if is_dash else "hls",
            "fail_count": 0,
            "checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }

    key = make_key("iptv", "probe3", url)

    def previous() -> dict[str, Any] | None:
        value = cache.get(key)
        return value if isinstance(value, dict) else None

    def failed(before: dict[str, Any] | None) -> dict[str, Any]:
        # одна неудача может быть случайной: помечаем поток мёртвым
        # только после двух провалов подряд
        count = int((before or {}).get("fail_count") or 0) + 1
        return {
            "ok": False,
            "quality": None,
            "height": None,
            "bitrate": None,
            "format": "dash" if url.lower().endswith(".mpd") else "hls",
            "fail_count": count,
            "checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }

    if force:
        try:
            value = load()
        except Exception:
            value = failed(previous())
        # неудачу тоже запоминаем, иначе в списке не отличить мёртвый поток
        cache.set("iptv", key, value, 86400)
        return value

    try:
        return cached_call("iptv", key, 86400, load)
    except Exception:
        value = failed(previous())
        cache.set("iptv", key, value, 86400)
        return value


def _probe_key(url: str) -> str:
    return make_key("iptv", "probe3", url)


_probe_local = threading.local()
_MISSING = object()


def _prefetch_probes(urls: set[str]) -> dict[str, dict[str, Any]]:
    """Все статусы проб для набора URL одним запросом к api_cache."""
    by_key = {url: _probe_key(url) for url in urls}
    loaded = cache.get_many(list(by_key.values()))
    return {
        url: value
        for url, key in by_key.items()
        if isinstance((value := loaded.get(key)), dict)
    }


def cached_probe(url: str) -> dict[str, Any] | None:
    """Только чтение результата проверки, без сетевого запроса."""
    prefetched = getattr(_probe_local, "values", None)
    if prefetched is not None:
        return prefetched.get(url)
    value = cache.get(_probe_key(url))
    return value if isinstance(value, dict) else None


def _catalog_text() -> str:
    settings = get_settings()
    if settings.is_mock:
        return fixtures.iptv_catalog_playlist()
    url = (settings.iptv_catalog_url or "").strip()
    if not url:
        return ""
    response = net_guard.safe_get("iptv", url)
    return response.text


def _playlist_text() -> str:
    settings = get_settings()
    if settings.is_mock:
        return fixtures.iptv_playlist()
    url = (settings.iptv_playlist_url or "").strip()
    if not url:
        return ""
    response = net_guard.safe_get("iptv", url)
    return response.text


def _epg_text() -> str:
    settings = get_settings()
    if settings.is_mock:
        return fixtures.iptv_epg_xmltv()
    url = (settings.iptv_epg_url or "").strip()
    if not url:
        return ""
    response = net_guard.safe_get("iptv", url)
    content = response.content
    if content[:2] == b"\x1f\x8b" or url.lower().endswith(".gz"):
        try:
            return gzip.decompress(content).decode("utf-8", errors="replace")
        except OSError:
            return response.text
    return response.text


def _source_key(value: str) -> str:
    settings = get_settings()
    if settings.is_mock:
        return "mock"
    return (value or "").strip() or "none"


def _catalog_key() -> str:
    settings = get_settings()
    return make_key("iptv", "catalog7", _source_key(settings.iptv_catalog_url))


def _playlist_key() -> str:
    settings = get_settings()
    return make_key("iptv", "playlist2", _source_key(settings.iptv_playlist_url))



def _provider_channels() -> list[Channel]:
    settings = get_settings()
    if not settings.is_mock and not (settings.iptv_playlist_url or "").strip():
        return []

    def load() -> list[dict[str, Any]]:
        try:
            return [asdict(channel) for channel in parse_playlist(_playlist_text())]
        except Exception:
            raise UpstreamError("iptv", "не удалось загрузить плейлист")

    cached = cached_call("iptv", _playlist_key(), settings.iptv_channels_ttl, load)
    return [Channel(**item) for item in cached]


_CATALOG_SUFFIX_RE = re.compile(
    r"\s*[\[(](?:\d{3,4}p|Geo-blocked|Not 24/7|\d+fps)[\])]\s*$",
    re.IGNORECASE,
)

_CATALOG_GROUPS = {
    "music": "Музыка",
    "entertainment": "Развлечения",
    "news": "Новости",
    "movies": "Кино",
    "sports": "Спорт",
    "kids": "Детские",
    "documentary": "Документальные",
    "education": "Образование",
    "culture": "Культура",
    "family": "Семейные",
    "comedy": "Комедия",
    "lifestyle": "Стиль жизни",
    "religious": "Религиозные",
    "science": "Наука",
    "travel": "Путешествия",
    "weather": "Погода",
    "business": "Бизнес",
    "animation": "Анимация",
    "auto": "Авто",
    "cooking": "Кулинария",
    "outdoor": "Природа",
    "shop": "Магазины",
    "series": "Сериалы",
    "classic": "Классика",
    "legislative": "Законодательство",
    "public": "Общественные",
    "relax": "Релакс",
    "general": "Общие",
    "undefined": "Прочее",
}


def _translate_group(group: str | None) -> str | None:
    if not group:
        return None
    parts = [part.strip() for part in group.split(";") if part.strip()]
    if not parts:
        return group
    return " · ".join(_CATALOG_GROUPS.get(part.lower(), part) for part in parts)


FEDERAL_GROUP = "Федеральные"
GEO_GROUP = "Гео-блок"

_FEDERAL_KEYS = {
    "channel one",
    "russia 1",
    "russia 24",
    "russia k",
    "ntv",
    "match tv",
    "channel 5",
    "tv center",
    "ren tv",
    "karusel",
    "otr",
    "spas",
    "sts",
    "domashny",
    "domashniy",
    "tv 3",
    "pyatnitsa",
    "zvezda",
    "mir",
    "tnt",
    "muz tv",
    "первый канал",
    "россия 1",
    "россия 24",
    "россия к",
    "культура",
    "нтв",
    "матч тв",
    "пятый канал",
    "тв центр",
    "твц",
    "рен тв",
    "карусель",
    "отр",
    "спас",
    "стс",
    "домашний",
    "тв 3",
    "пятница",
    "звезда",
    "мир",
    "тнт",
    "муз тв",
}


def _federal_key(name: str) -> str:
    value = name.lower()
    value = re.sub(r"\((?:russia|россия)\)", " ", value)
    value = re.sub(r"\bhd\b", " ", value)
    value = re.sub(r"\+\d+", " ", value)
    value = re.sub(r"[^0-9a-zа-я]+", " ", value).strip()
    return value


def _is_federal(name: str) -> bool:
    return _federal_key(name) in _FEDERAL_KEYS





def _clean_catalog_channel(channel: Channel) -> Channel:
    name = channel.name
    geo = "geo-blocked" in name.lower()
    while _CATALOG_SUFFIX_RE.search(name):
        name = _CATALOG_SUFFIX_RE.sub("", name).strip()
    group = _translate_group(channel.group)
    if geo:
        group = GEO_GROUP
    return Channel(
        id=channel.id,
        name=name or channel.name,
        group=group,
        logo=channel.logo,
        url=channel.url,
        tvg_id=channel.tvg_id,
    )


def _catalog_channels() -> list[Channel]:
    settings = get_settings()
    # Как и провайдерский плейлист, в mock-режиме каталог берём из фикстур:
    # флаг отключает реальные внешние адреса, а не демо-данные.
    if not settings.is_mock and not settings.iptv_catalog_enabled:
        return []

    def load() -> list[dict[str, Any]]:
        return [
            asdict(_clean_catalog_channel(channel))
            for channel in parse_playlist(_catalog_text())
        ]

    try:
        cached = cached_call(
            "iptv", _catalog_key(), settings.iptv_catalog_ttl, load
        )
    except Exception:
        return []
    return [Channel(**item) for item in cached]


def _channel_key(name: str) -> str:
    return re.sub(r"[^0-9a-zа-я]+", " ", name.lower()).strip()


# один и тот же канал в разных источниках помечен по-разному
_TVG_ALIASES = {
    "channel5.ru": "5kanal.ru",
    "spas.ru": "telekanalspas.ru",
    "zvezda.ru": "telekanalzvezda.ru",
    "tvcenter.ru": "tvcentr.ru",
    "tv3.ru": "tv3.ru",
}


# в XMLTV канал может называться иначе, чем в каталоге потоков
_EPG_NAME_ALIASES = {
    "россия к": "культура",  # teleguide: id=5 «Культура»
    "спас": "спас тв",  # teleguide: id=222 «Спас ТВ»
}


def _epg_name_key(value: str | None) -> str:
    key = re.sub(r"[^0-9a-zа-я]+", " ", (value or "").lower()).strip()
    return _EPG_NAME_ALIASES.get(key, key)


def _tvg_key(tvg_id: str | None) -> str:
    # iptv-org помечает варианты как ChannelOne.ru@SD — база без суффикса
    base = (tvg_id or "").split("@")[0].strip().lower()
    base = _TVG_ALIASES.get(base, base)
    return _channel_key(base)


def _apply_probe(stream: Stream, apply_checks: bool) -> None:
    """Подтягивает в поток результат последней проверки манифеста."""
    probe = cached_probe(stream.url) if apply_checks else None
    if not probe:
        return
    if probe.get("ok") is False:
        # поток скрываем только после двух провалов подряд
        failures = int(probe.get("fail_count") or 0)
        stream.availability = "offline" if failures >= 2 else "unknown"
    else:
        stream.availability = "online"
        stream.resolution = probe.get("quality")
        stream.height = probe.get("height")
        stream.bitrate = probe.get("bitrate")
        stream.stream_type = str(probe.get("format") or stream.stream_type)
    stream.last_checked = probe.get("checked_at")


def _best_stream(streams: list[Stream]) -> Stream | None:
    """Лучший доступный: сначала реальное разрешение, затем приоритет."""
    ranked = [stream for stream in streams if stream.availability != "offline"]
    if not ranked:
        return None
    # резерв из каталога берём, только если живых обычных потоков нет
    usable = [stream for stream in ranked if not stream.reserve] or ranked
    return min(
        usable,
        key=lambda stream: (
            -_quality_rank(stream.resolution),
            stream.priority,
            stream.stream_id,
        ),
    )


def _all_channels(apply_checks: bool = True) -> list[tuple[Channel, str]]:
    """Free-TV → провайдер → каталог; варианты одного канала объединяются."""
    entries: dict[str, dict[str, Any]] = {}

    def add(channel: Channel, source: str) -> None:
        key = _tvg_key(channel.tvg_id) or _channel_key(channel.name)
        entry = entries.setdefault(
            key, {"channel": channel, "source": source, "streams": []}
        )
        if SOURCE_PRIORITY.get(source, 5) < SOURCE_PRIORITY.get(entry["source"], 5):
            entry["channel"] = channel
            entry["source"] = source
        if channel.url and all(stream.url != channel.url for stream in entry["streams"]):
            entry["streams"].append(_make_stream(channel.url, source))

    for channel in _free_tv_channels():
        add(channel, "free-tv")
    for channel in _provider_channels():
        add(channel, "provider")
    for channel in _catalog_channels():
        add(channel, "catalog")

    for tvg_id, urls in EXTRA_STREAMS.items():
        entry = entries.get(_channel_key(tvg_id))
        if entry is None:
            continue
        for url in urls:
            existing = next(
                (stream for stream in entry["streams"] if stream.url == url), None
            )
            if existing is None:
                source = "official" if url == ONE_TV_STREAM else "cdn"
                entry["streams"].append(_make_stream(url, source))
                continue
            # тот же адрес уже пришёл из каталога — помечаем как CDN вещателя
            existing.source_type = "cdn"
            existing.source_name = SOURCE_NAMES["cdn"]
            existing.priority = SOURCE_PRIORITY["cdn"]
            existing.permission, existing.source_page = _permission(
                existing.url, "cdn"
            )

    for source_map, is_reserve in (
        (CATALOG_STREAMS, False),
        (RESERVE_STREAMS, True),
    ):
        for tvg_id, urls in source_map.items():
            entry = entries.get(_channel_key(tvg_id))
            if entry is None:
                continue
            for url in urls:
                if any(stream.url == url for stream in entry["streams"]):
                    continue
                stream = _make_stream(url, "catalog")
                if is_reserve:
                    # резерв: уступает любому живому потоку канала
                    stream.reserve = True
                    stream.priority = SOURCE_PRIORITY["catalog"] + 1
                entry["streams"].append(stream)

    prepared: list[tuple[Channel, str]] = []
    federal_seen: set[str] = set()
    previous_prefetch = getattr(_probe_local, "values", _MISSING)
    if apply_checks:
        # один запрос к api_cache на все потоки вместо сотен чтений в цикле
        urls = {
            stream.url
            for entry in entries.values()
            for stream in entry["streams"]
        }
        _probe_local.values = _prefetch_probes(urls)
    try:
        for entry in entries.values():
            base: Channel = entry["channel"]
            streams: list[Stream] = entry["streams"]
            for stream in streams:
                _apply_probe(stream, apply_checks)
            if apply_checks:
                # мёртвые потоки в список не попадают; канал остаётся со
                # статусом «недоступен», если живых потоков не осталось
                alive = [stream for stream in streams if stream.availability != "offline"]
                if alive:
                    streams = alive

            group = base.group
            federal = group != GEO_GROUP and _is_federal(base.name)
            if federal:
                key = _federal_key(base.name)
                if key in federal_seen:
                    continue
                federal_seen.add(key)
                group = FEDERAL_GROUP
            best = _best_stream(streams) or streams[0]
            prepared.append(
                (
                    Channel(
                        id=base.id,
                        name=base.name,
                        group=group,
                        logo=base.logo,
                        url=best.url,
                        tvg_id=base.tvg_id,
                        quality=best.resolution,
                        bitrate=best.bitrate,
                        format=best.stream_type,
                        streams=streams,
                    ),
                    entry["source"],
                )
            )
    finally:
        if previous_prefetch is _MISSING:
            try:
                del _probe_local.values
            except AttributeError:
                pass
        else:
            _probe_local.values = previous_prefetch

    def rank(item: tuple[Channel, str]) -> tuple[int, str, str]:
        group = item[0].group or "Прочее"
        if group == FEDERAL_GROUP:
            position = 0
        elif group == GEO_GROUP:
            position = 2
        else:
            position = 1
        return (position, group.lower(), item[0].name.lower())

    prepared.sort(key=rank)
    return prepared


def _primary_stream(channel: Channel) -> Stream | None:
    for stream in channel.streams:
        if stream.url == channel.url:
            return stream
    return channel.streams[0] if channel.streams else None



LOGO_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)
LOGO_CACHE_TTL = 7 * 86400
LOGO_MAX_BYTES = 512 * 1024

_logo_lock = threading.Lock()
_logo_warming = False
_last_logo_warm_at = 0.0


def logo_cache_key(url: str) -> str:
    return make_key("iptv", "logo", url)


def fetch_logo(url: str) -> tuple[bytes, str] | None:
    """Забрать логотип с кэшем на 7 дней (общий для прокси и прогрева)."""
    key = logo_cache_key(url)
    cached = cache.get(key)
    if isinstance(cached, dict) and cached.get("data"):
        try:
            return base64.b64decode(cached["data"]), str(cached.get("type") or "image/png")
        except Exception:
            pass
    try:
        response = net_guard.safe_get("iptv", url, headers={"User-Agent": LOGO_UA})
    except Exception:
        return None
    content_type = response.headers.get("content-type", "")
    if not content_type.startswith("image/") or len(response.content) > LOGO_MAX_BYTES:
        return None
    cache.set(
        "iptv",
        key,
        {"type": content_type, "data": base64.b64encode(response.content).decode()},
        LOGO_CACHE_TTL,
    )
    return response.content, content_type


def warm_logos(
    items: list[dict[str, Any]], *, limit: int = 250, pause: float = 0.35
) -> None:
    """Фоновый прогрев логотипов после обновления каталога каналов.

    Один проход, не больше `limit` картинок, с паузой между запросами:
    кэш остаётся тёплым, а чужие CDN не получают пачку параллельных хитов.
    """
    global _logo_warming
    urls = [str(item.get("logo")) for item in items if item.get("logo")]
    if not urls:
        return
    with _logo_lock:
        if _logo_warming:
            return
        _logo_warming = True

    def run() -> None:
        global _logo_warming
        try:
            done = 0
            for url in dict.fromkeys(urls):
                if done >= limit:
                    break
                if cache.contains(logo_cache_key(url)):
                    continue
                fetch_logo(url)
                done += 1
                time.sleep(pause)
        finally:
            with _logo_lock:
                _logo_warming = False

    threading.Thread(target=run, name="iptv-logos", daemon=True).start()


def _maybe_warm_logos(items: list[dict[str, Any]]) -> None:
    """Не чаще раза в 6 часов: прогрев в фоне после сборки каталога."""
    global _last_logo_warm_at
    now = time.time()
    if now - _last_logo_warm_at < 6 * 3600:
        return
    _last_logo_warm_at = now
    # только первый экран: полный прогрев 250 логотипов создаёт лишний трафик
    warm_logos(items, limit=30)


CHANNELS_FRESH_TTL = 60
CHANNELS_STALE_TTL = 3600
_channels_lock = threading.Lock()
_channels_inflight: set[str] = set()


def _channels_keys() -> tuple[str, str]:
    settings = get_settings()
    parts = (
        "channels-v1",
        _source_key(settings.iptv_playlist_url),
        _source_key(settings.iptv_catalog_url),
        _source_key(settings.iptv_epg_url),
        bool(settings.iptv_catalog_enabled),
        datetime.now(MSK).date().isoformat(),
    )
    return make_key("iptv", *parts), make_key("iptv", *parts, "last")


def _store_channels(
    fresh_key: str, stale_key: str, result: list[dict[str, Any]]
) -> None:
    cache.set("iptv", fresh_key, result, CHANNELS_FRESH_TTL)
    cache.set("iptv", stale_key, result, CHANNELS_STALE_TTL)


def _refresh_channels_async(fresh_key: str, stale_key: str) -> None:
    with _channels_lock:
        if fresh_key in _channels_inflight:
            return
        _channels_inflight.add(fresh_key)

    def run() -> None:
        try:
            result = _build_channels()
            if result:
                _store_channels(fresh_key, stale_key, result)
        except Exception:
            log.warning("iptv channels refresh failed", exc_info=True)
        finally:
            with _channels_lock:
                _channels_inflight.discard(fresh_key)

    threading.Thread(target=run, name="iptv-channels", daemon=True).start()


def _build_channels() -> list[dict[str, Any]]:
    """Каналы плейлиста и каталога + «сейчас» и «далее» из программы."""
    parsed = _all_channels()
    if not parsed:
        return []
    today = datetime.now(MSK).date()
    programs = _epg_day(today)
    now = datetime.now(MSK)
    result: list[dict[str, Any]] = []
    for channel, source in parsed:
        items = _day_programs(programs, channel)
        current = next(
            (item for item in items if item["start"] <= now < item["stop"]), None
        )
        upcoming = next((item for item in items if item["start"] > now), None)
        primary = _primary_stream(channel)
        result.append(
            {
                "id": channel.id,
                "name": channel.name,
                "group": channel.group,
                "logo": channel.logo,
                "url": channel.url,
                "source": source,
                "source_name": (
                    primary.source_name if primary else SOURCE_NAMES.get(source, source)
                ),
                "is_official": bool(primary and primary.is_official),
                "permission": primary.permission if primary else "unverified",
                "source_page": primary.source_page if primary else None,
                "availability": primary.availability if primary else "unknown",
                "last_checked": primary.last_checked if primary else None,
                "streams": [asdict(stream) for stream in channel.streams],
                "quality": channel.quality,
                "bitrate": channel.bitrate,
                "format": channel.format,
                "tvg_id": channel.tvg_id,
                "now": _program_view(current),
                "next": _program_view(upcoming),
            }
        )
    _maybe_warm_logos(result)
    return result


def channels() -> list[dict[str, Any]]:
    """Готовый список каналов из кэша; сборка — только на холодном старте.

    Свежая копия живёт минуту (как Cache-Control ответа), дальше отдаём
    прошлую и пересобираем в фоне, чтобы страница не ждала EPG и пробы.
    """
    if get_settings().is_mock:
        return _build_channels()

    fresh_key, stale_key = _channels_keys()
    cached = cache.get(fresh_key)
    if isinstance(cached, list):
        return cached

    stale = cache.get(stale_key)
    if isinstance(stale, list):
        _refresh_channels_async(fresh_key, stale_key)
        return stale

    with _channels_lock:
        cached = cache.get(fresh_key)
        if isinstance(cached, list):
            return cached
    result = _build_channels()
    if result:
        _store_channels(fresh_key, stale_key, result)
    return result


def _epg_label() -> str:
    settings = get_settings()
    url = (settings.iptv_epg_url or "").strip()
    if not url:
        return "XMLTV"
    try:
        return urlparse(url).hostname or "XMLTV"
    except ValueError:
        return "XMLTV"


def _epg_day(day: date) -> dict[str, dict[str, list[dict[str, Any]]]]:
    settings = get_settings()

    def load() -> dict[str, Any]:
        start = datetime.combine(day, datetime.min.time(), tzinfo=MSK)
        end = start + timedelta(days=1)
        by_id: dict[str, list[dict[str, Any]]] = {}
        by_name: dict[str, list[dict[str, Any]]] = {}
        label = _epg_label()
        text = _epg_text()
        if text:
            names_by_id, all_programs = parse_xmltv(text)
            for program in all_programs:
                if program["stop"] <= start or program["start"] >= end:
                    continue
                item = {
                    **program,
                    "start": program["start"].isoformat(),
                    "stop": program["stop"].isoformat(),
                    "source": label,
                    "source_type": "xmltv",
                    "is_official": False,
                }
                by_id.setdefault(program["channel"], []).append(item)
                display = names_by_id.get(program["channel"])
                if display:
                    by_name.setdefault(_epg_name_key(display), []).append(item)
        for items in list(by_id.values()) + list(by_name.values()):
            items.sort(key=lambda item: item["start"])

        official: dict[str, list[dict[str, Any]]] = {}
        for tvg_id, programs in iptv_epg.official_day(day).items():
            kept = [
                {
                    **program,
                    "start": program["start"].isoformat(),
                    "stop": program["stop"].isoformat(),
                }
                for program in programs
                if program["stop"] > start and program["start"] < end
            ]
            if kept:
                kept.sort(key=lambda item: item["start"])
                official[tvg_id] = kept
        return {"ids": by_id, "names": by_name, "official": official}

    cached = cached_call("iptv", _epg_key(day), settings.iptv_epg_ttl, load)
    return {
        group: {
            key: [
                {
                    **program,
                    "start": datetime.fromisoformat(program["start"]),
                    "stop": datetime.fromisoformat(program["stop"]),
                }
                for program in programs
            ]
            for key, programs in cached.get(group, {}).items()
        }
        for group in ("ids", "names", "official")
    }


def _overlaps(left: dict[str, Any], right: dict[str, Any]) -> bool:
    return left["start"] < right["stop"] and right["start"] < left["stop"]


def _day_programs(
    day_data: dict[str, dict[str, list[dict[str, Any]]]], channel: Channel
) -> list[dict[str, Any]]:
    """Официальные программы приоритетнее XMLTV; XMLTV закрывает пропуски."""
    official = day_data.get("official", {}).get(channel.tvg_id or "") or []
    base: list[dict[str, Any]] = []
    for key in (channel.tvg_id, channel.id):
        if key and key in day_data["ids"]:
            base = day_data["ids"][key]
            break
    if not base:
        base = day_data["names"].get(_epg_name_key(channel.name)) or []
    if not official:
        return base
    merged = [item for item in base if not any(_overlaps(item, other) for other in official)]
    seen = {(item["start"], item["title"]) for item in merged}
    for item in official:
        if (item["start"], item["title"]) in seen:
            continue
        merged.append(item)
    merged.sort(key=lambda item: item["start"])
    return merged


def _epg_key(day: date) -> str:
    settings = get_settings()
    return make_key(
        "iptv",
        "epg5",
        _source_key(settings.iptv_epg_url),
        ",".join(sorted(iptv_epg.PROVIDERS)),
        day.isoformat(),
    )


def _program_view(program: dict[str, Any] | None) -> dict[str, Any] | None:
    if not program:
        return None
    return {
        "title": program["title"],
        "desc": program["desc"],
        "category": program["category"],
        "source": program.get("source"),
        "source_type": program.get("source_type") or "xmltv",
        "is_official": bool(program.get("is_official")),
        "start": program["start"].isoformat(),
        "stop": program["stop"].isoformat(),
    }


def guide(day_text: str | None = None) -> dict[str, Any]:
    """Сетка передач на дату (Москва)."""
    try:
        day = date.fromisoformat(day_text) if day_text else datetime.now(MSK).date()
    except ValueError:
        day = datetime.now(MSK).date()

    parsed = _all_channels()
    if not parsed:
        return {"date": day.isoformat(), "timezone": "Europe/Moscow", "channels": []}
    programs = _epg_day(day)
    return {
        "date": day.isoformat(),
        "timezone": "Europe/Moscow",
        "sources": iptv_epg.sources(),
        "channels": [
            {
                "id": channel.id,
                "name": channel.name,
                "group": channel.group,
                "logo": channel.logo,
                "url": channel.url,
                "source": source,
                "programs": [
                    _program_view(program)
                    for program in _day_programs(programs, channel)
                ],
            }
            for channel, source in parsed
        ],
    }


def settings_view() -> dict[str, Any]:
    settings = get_settings()
    return {
        "playlist_url": settings.iptv_playlist_url or "",
        "epg_url": settings.iptv_epg_url or "",
        "catalog_enabled": bool(settings.iptv_catalog_enabled),
        "configured": bool(
            settings.is_mock
            or settings.iptv_playlist_url
            or settings.iptv_catalog_enabled
        ),
        "timezone": "Europe/Moscow",
    }
