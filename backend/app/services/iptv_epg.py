"""Гибридный EPG: официальные источники вещателей → XMLTV → кэш.

Публичного документированного API у вещателей нет: часть сайтов отдаёт
403 из текущей сети (ctc.ru, domashniy.ru, mirtv.ru), часть рисует сетку
только в браузере. Единственный проверенный официальный источник —
`matchtv.ru/tvguide`: страница принимает `?date=YYYY-MM-DD` и отдаёт
расписание всех каналов «Матч» в составе ответа.

Здесь только официальный слой. XMLTV и слияние — в `iptv.py`.
"""

from __future__ import annotations

import html
import logging
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable

from ..cache import cache, make_key
from ..config import get_settings
from ..http import get_http

MSK = timezone(timedelta(hours=3))

log = logging.getLogger(__name__)

FRESH_TTL = 12 * 3600
LAST_GOOD_TTL = 30 * 86400
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)


@dataclass(frozen=True)
class Provider:
    id: str
    name: str
    url: str
    tvg_id: str
    fetch: Callable[[date], list[dict[str, Any]]]
    is_official: bool = True


def _unescape(value: str) -> str:
    return html.unescape(value).replace('\\"', '"').replace("\\\\", "\\").strip()


# {id:1,tvChannelId:2,alias:"matchtv",name:"Матч ТВ" ... } | {time:"06:00",title:"...",genre:"..."}
_MATCHTV_TOKEN = re.compile(
    r'\{id:\d+,tvChannelId:\d+,alias:"([^"]*)",name:"([^"]*)"'
    r'|\{time:"(\d\d:\d\d)",title:"((?:[^"\\]|\\.)*)",genre:"((?:[^"\\]|\\.)*)"'
)


def parse_matchtv(text: str, day: date) -> list[dict[str, Any]]:
    """Расписание «Матч ТВ» из страницы /tvguide (официальный источник)."""
    channels: dict[str, list[tuple[str, str, str]]] = {}
    current: str | None = None
    for match in _MATCHTV_TOKEN.finditer(text or ""):
        if match.group(2) is not None:
            current = _unescape(match.group(2))
            channels.setdefault(current, [])
        elif current is not None:
            channels[current].append(
                (match.group(3), _unescape(match.group(4)), _unescape(match.group(5)))
            )

    items = channels.get("Матч ТВ") or []
    programs: list[dict[str, Any]] = []
    day_start = datetime.combine(day, datetime.min.time(), tzinfo=MSK)
    previous: tuple[int, int] | None = None
    offset = 0
    for index, (clock, title, genre) in enumerate(items):
        hour, minute = (int(part) for part in clock.split(":"))
        if previous is not None and (hour, minute) < previous:
            offset += 1
        previous = (hour, minute)
        start = day_start + timedelta(days=offset, hours=hour, minutes=minute)
        if index + 1 < len(items):
            next_clock = items[index + 1][0]
            next_hour, next_minute = (int(part) for part in next_clock.split(":"))
            next_offset = offset
            if (next_hour, next_minute) < (hour, minute):
                next_offset += 1
            stop = day_start + timedelta(
                days=next_offset, hours=next_hour, minutes=next_minute
            )
        else:
            # конец последней передачи в источнике не указан
            stop = start + timedelta(hours=1)
        if not title:
            continue
        programs.append(
            {
                "start": start,
                "stop": stop,
                "title": title,
                "desc": None,
                "category": genre or None,
            }
        )
    return programs


def _matchtv_fetch(day: date) -> list[dict[str, Any]]:
    url = f"https://matchtv.ru/tvguide?date={day.isoformat()}"
    response = get_http().request("iptv", "GET", url, headers={"User-Agent": USER_AGENT})
    return parse_matchtv(response.text, day)


PROVIDERS: dict[str, Provider] = {
    "matchtv": Provider(
        id="matchtv",
        name="Матч ТВ",
        url="https://matchtv.ru/tvguide",
        tvg_id="Match.ru",
        fetch=_matchtv_fetch,
    ),
}


def _serialize(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            **item,
            "start": item["start"].isoformat(),
            "stop": item["stop"].isoformat(),
        }
        for item in items
    ]


def _deserialize(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            **item,
            "start": datetime.fromisoformat(item["start"]),
            "stop": datetime.fromisoformat(item["stop"]),
        }
        for item in items
    ]


def _provider_day(provider: Provider, day: date) -> list[dict[str, Any]]:
    fresh_key = make_key("iptv", "epg-official", provider.id, day.isoformat())
    cached = cache.get(fresh_key)
    if isinstance(cached, dict):
        return _deserialize(cached.get("items") or [])

    last_key = make_key("iptv", "epg-official-last", provider.id)
    try:
        items = provider.fetch(day)
    except Exception:
        log.warning("official epg %s failed for %s", provider.id, day.isoformat())
        items = []

    if items:
        payload = _serialize(items)
        cache.set("iptv", fresh_key, {"items": payload}, FRESH_TTL)
        cache.set(
            "iptv",
            last_key,
            {"day": day.isoformat(), "items": payload},
            LAST_GOOD_TTL,
        )
        return items

    # пустой ответ не затирает ранее полученные данные за этот же день
    previous = cache.get(last_key)
    if isinstance(previous, dict) and previous.get("day") == day.isoformat():
        return _deserialize(previous.get("items") or [])
    return []


def official_day(day: date) -> dict[str, list[dict[str, Any]]]:
    """Официальные программы за день: tvg-id канала → список передач."""
    settings = get_settings()
    if settings.is_mock:
        return {}
    result: dict[str, list[dict[str, Any]]] = {}
    for provider in PROVIDERS.values():
        items = _provider_day(provider, day)
        if not items:
            continue
        result[provider.tvg_id] = [
            {
                **item,
                "source": provider.name,
                "source_type": "official",
                "is_official": True,
            }
            for item in items
        ]
    return result


def sources() -> list[dict[str, Any]]:
    """Источники телепрограммы для настроек и отчёта."""
    settings = get_settings()
    xmltv = (settings.iptv_epg_url or "").strip()
    result = [
        {
            "name": provider.name,
            "type": "official",
            "is_official": provider.is_official,
            "url": provider.url,
            "tvg_id": provider.tvg_id,
        }
        for provider in PROVIDERS.values()
    ]
    if xmltv:
        result.append(
            {
                "name": "XMLTV",
                "type": "xmltv",
                "is_official": False,
                "url": xmltv,
                "tvg_id": None,
            }
        )
    return result
