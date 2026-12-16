"""Wikidata: семья, отношения и награды для страницы персоны.

TMDb этих данных не отдаёт. Берём только официальный Wikidata API
(`wbgetentities`), один-два запроса на персону, кэш на неделю. Если данных
нет или API недоступен — страница просто не показывает блок.
"""

from __future__ import annotations

import logging
import re
from typing import Any

from ..cache import make_key
from ..http import UpstreamError, get_http
from .base import cached_call

log = logging.getLogger(__name__)

WIKIDATA_API = "https://www.wikidata.org/w/api.php"
WIKIDATA_TTL = 7 * 24 * 3600
USER_AGENT = "CinePick/1.0 (person page; self-hosted media assistant)"
RELATION_PROPS = {
    "P26": "супруг(а)",
    "P40": "ребёнок",
    "P22": "отец",
    "P25": "мать",
    "P3373": "брат/сестра",
    "P1038": "родственник",
}
AWARD_PROP = "P166"
AWARD_WORK_PROP = "P1686"
MAX_RELATIONS = 24
MAX_AWARDS = 12


def _get(params: dict[str, Any]) -> dict[str, Any]:
    data = get_http().get_json(
        "wikidata",
        WIKIDATA_API,
        params={**params, "format": "json"},
        headers={"User-Agent": USER_AGENT},
    )
    return data if isinstance(data, dict) else {}


def _entity_value(claim: dict[str, Any]) -> str | None:
    mainsnak = claim.get("mainsnak") or {}
    if mainsnak.get("snaktype") != "value":
        return None
    value = (mainsnak.get("datavalue") or {}).get("value")
    if isinstance(value, dict) and value.get("id"):
        return str(value["id"])
    return None


def _string_value(claim: dict[str, Any]) -> str | None:
    mainsnak = claim.get("mainsnak") or {}
    if mainsnak.get("snaktype") != "value":
        return None
    value = (mainsnak.get("datavalue") or {}).get("value")
    return str(value) if isinstance(value, (str, int)) else None


def _time_value(value: Any) -> str | None:
    """Wikidata time → «2025», «2025-03» или «2025-03-02» по precision."""
    if not isinstance(value, dict):
        return None
    raw = str(value.get("time") or "")
    match = re.match(r"^[+-]?(\d{4})-(\d{2})-(\d{2})", raw)
    if not match:
        return None
    year, month, day = match.groups()
    precision = int(value.get("precision") or 0)
    if precision >= 11 and month != "00" and day != "00":
        return f"{year}-{month}-{day}"
    if precision >= 10 and month != "00":
        return f"{year}-{month}"
    return year


def _qualifier_time(claim: dict[str, Any], prop: str) -> str | None:
    qualifiers = claim.get("qualifiers") or {}
    for snak in qualifiers.get(prop) or []:
        value = (snak.get("datavalue") or {}).get("value")
        result = _time_value(value)
        if result:
            return result
    return None


def _label(entity: dict[str, Any]) -> str | None:
    labels = entity.get("labels") or {}
    for language in ("ru", "en"):
        label = labels.get(language)
        if isinstance(label, dict) and label.get("value"):
            return str(label["value"])
    return None


def _tmdb_id(entity: dict[str, Any]) -> int | None:
    for claim in (entity.get("claims") or {}).get("P4985", []):
        value = _string_value(claim)
        if value and value.isdigit():
            return int(value)
    return None


def _tmdb_movie_id(entity: dict[str, Any]) -> int | None:
    for claim in (entity.get("claims") or {}).get("P4947", []):
        value = _string_value(claim)
        if value and value.isdigit():
            return int(value)
    return None


def _qualifier_entity(claim: dict[str, Any], prop: str) -> str | None:
    for snak in (claim.get("qualifiers") or {}).get(prop) or []:
        value = (snak.get("datavalue") or {}).get("value")
        if isinstance(value, dict) and value.get("id"):
            return str(value["id"])
    return None


def _entities(ids: list[str]) -> dict[str, dict[str, Any]]:
    """wbgetentities пачками по 50: лимит API."""
    result: dict[str, dict[str, Any]] = {}
    unique = list(dict.fromkeys(item for item in ids if item))
    for start in range(0, len(unique), 50):
        chunk = unique[start : start + 50]
        data = _get(
            {
                "action": "wbgetentities",
                "ids": "|".join(chunk),
                "props": "labels|claims",
                "languages": "ru|en",
            }
        )
        entities = data.get("entities") or {}
        if isinstance(entities, dict):
            result.update(entities)
    return result


def _relations_and_awards(wikidata_id: str) -> dict[str, Any]:
    root = _entities([wikidata_id]).get(wikidata_id) or {}
    claims = root.get("claims") or {}
    relation_claims: list[tuple[str, str, dict[str, Any]]] = []
    award_claims: list[tuple[str, dict[str, Any]]] = []
    refs: list[str] = []
    for prop, role in RELATION_PROPS.items():
        for claim in claims.get(prop) or []:
            target = _entity_value(claim)
            if not target:
                continue
            refs.append(target)
            relation_claims.append((role, target, claim))
    for claim in claims.get(AWARD_PROP) or []:
        target = _entity_value(claim)
        if not target:
            continue
        refs.append(target)
        work = _qualifier_entity(claim, AWARD_WORK_PROP)
        if work:
            refs.append(work)
        award_claims.append((target, claim))
    entities = _entities(refs) if refs else {}

    relations: list[dict[str, Any]] = []
    seen_relations: set[tuple[Any, ...]] = set()
    for role, target, claim in relation_claims:
        entity = entities.get(target) or {}
        name = _label(entity)
        if not name:
            continue
        start = _qualifier_time(claim, "P580") or _qualifier_time(claim, "P1319")
        end = _qualifier_time(claim, "P582")
        key = (name, role, start, end)
        if key in seen_relations:
            continue
        seen_relations.add(key)
        relations.append(
            {
                "name": name,
                "role": role,
                "tmdb_id": _tmdb_id(entity),
                "wikidata_id": target,
                "start": start,
                "end": end,
            }
        )

    awards: list[dict[str, Any]] = []
    seen_awards: set[tuple[Any, ...]] = set()
    for target, claim in award_claims:
        name = _label(entities.get(target) or {})
        if not name:
            continue
        year = _qualifier_time(claim, "P585")
        work_qid = _qualifier_entity(claim, AWARD_WORK_PROP)
        work_entity = entities.get(work_qid or "") or {}
        work = _label(work_entity) if work_qid else None
        work_tmdb_id = _tmdb_movie_id(work_entity) if work_qid else None
        key = (name, year, work)
        if key in seen_awards:
            continue
        seen_awards.add(key)
        awards.append(
            {
                "name": name,
                "year": year,
                "work": work,
                "work_tmdb_id": work_tmdb_id,
            }
        )

    return {
        "relations": relations[:MAX_RELATIONS],
        "awards": awards[:MAX_AWARDS],
    }


def person_extras(wikidata_id: str | None) -> dict[str, Any]:
    """Семья/отношения и награды по Q-id; пустой результат при проблемах."""
    if not wikidata_id:
        return {"relations": [], "awards": []}

    def load() -> dict[str, Any]:
        try:
            return _relations_and_awards(str(wikidata_id))
        except UpstreamError:
            log.warning("wikidata person %s failed", wikidata_id, exc_info=True)
            return {"relations": [], "awards": []}
        except Exception:
            log.warning("wikidata person %s failed", wikidata_id, exc_info=True)
            return {"relations": [], "awards": []}

    return cached_call(
        "wikidata",
        make_key("wikidata", "person2", str(wikidata_id)),
        WIKIDATA_TTL,
        load,
    )
