from __future__ import annotations

import copy
import json
import re
import time
from typing import Any

from .. import torznab_config
from ..config import get_settings
from ..http import UpstreamError, get_http
from ..runtime_settings import save_setting
from ..torznab_config import TorznabIndexer

_SCHEMA_TTL = 600.0
_schema_cache: tuple[float, list[dict[str, Any]]] | None = None

_MEDIA_PROFILES = {
    "movie": ("movie_title", "movie_q_only"),
    "tv": ("tv_ru", "tv_bilingual"),
}


def _client() -> tuple[str, str]:
    settings = get_settings()
    url = (settings.prowlarr_url or "").rstrip("/")
    key = settings.prowlarr_api_key or ""
    if not url or not key:
        raise RuntimeError("Prowlarr не настроен")
    return url, key


def _request(method: str, path: str, payload: Any = None, timeout: float = 25) -> Any:
    url, key = _client()
    response = get_http().request(
        "prowlarr",
        method,
        f"{url}{path}",
        json=payload,
        headers={"X-Api-Key": key, "Content-Type": "application/json"},
        timeout=timeout,
        max_retries=0,
    )
    if not response.content:
        return {}
    try:
        return response.json()
    except ValueError:
        return {}


_SECRET_NAMES = {"password", "cookie", "passkey", "rsskey", "rss_key", "apikey", "api_key"}


def _is_secret(field: dict[str, Any]) -> bool:
    name = str(field.get("name") or "").lower()
    return (
        field.get("type") == "password"
        or field.get("privacy") == "password"
        or name in _SECRET_NAMES
    )


def _field_value(field: dict[str, Any], value: Any) -> Any:
    kind = field.get("type")
    if kind == "checkbox":
        return bool(value)
    if kind == "number":
        if value in (None, ""):
            return None
        try:
            return float(value) if field.get("isFloat") else int(value)
        except (TypeError, ValueError):
            return None
    if kind == "select":
        options = field.get("selectOptions") or []
        for option in options:
            if str(option.get("value")) == str(value):
                return option.get("value")
        return value
    return value if value is not None else ""


def _schema(force: bool = False) -> list[dict[str, Any]]:
    global _schema_cache
    now = time.monotonic()
    if not force and _schema_cache is not None and now - _schema_cache[0] < _SCHEMA_TTL:
        return _schema_cache[1]
    data = _request("GET", "/api/v1/indexer/schema")
    items = [item for item in data if isinstance(item, dict)] if isinstance(data, list) else []
    _schema_cache = (now, items)
    return items


def schema_summaries() -> list[dict[str, Any]]:
    result = []
    for index, item in enumerate(_schema()):
        if item.get("protocol") != "torrent":
            continue
        result.append(
            {
                "id": index,
                "name": str(item.get("name") or item.get("definitionName") or ""),
                "definition_name": str(item.get("definitionName") or ""),
                "description": str(item.get("description") or ""),
                "language": str(item.get("language") or ""),
                "privacy": str(item.get("privacy") or ""),
                "protocol": str(item.get("protocol") or ""),
                "supports_search": bool(item.get("supportsSearch")),
                "implementation": str(item.get("implementation") or ""),
            }
        )
    return result


def _definition(schema_id: int) -> dict[str, Any]:
    items = _schema()
    if schema_id < 0 or schema_id >= len(items):
        raise RuntimeError("Индексатор не найден в схеме Prowlarr")
    item = items[schema_id]
    if item.get("protocol") != "torrent":
        raise RuntimeError("Поддерживаются только торрент-индексаторы")
    return item


def schema_detail(schema_id: int) -> dict[str, Any]:
    item = _definition(schema_id)
    urls = [str(url) for url in item.get("indexerUrls") or []]
    fields = []
    for field in item.get("fields") or []:
        if not isinstance(field, dict):
            continue
        if field.get("name") == "definitionFile":
            # внутреннее поле Cardigann: backend подставляет definitionName сам
            continue
        value = field.get("value")
        if field.get("selectOptionsProviderAction") == "getUrls":
            options = [{"value": url, "name": url} for url in urls]
            if not value and urls:
                value = urls[0]
            select_options = options
        else:
            select_options = field.get("selectOptions") or []
        fields.append(
            {
                "name": field.get("name"),
                "label": field.get("label"),
                "help_text": field.get("helpText"),
                "type": field.get("type"),
                "value": value,
                "advanced": bool(field.get("advanced")),
                "privacy": field.get("privacy"),
                "unit": field.get("unit"),
                "is_float": bool(field.get("isFloat")),
                "select_options": select_options,
                "text": field.get("text"),
            }
        )
    return {
        "id": schema_id,
        "name": str(item.get("name") or item.get("definitionName") or ""),
        "definition_name": str(item.get("definitionName") or ""),
        "description": str(item.get("description") or ""),
        "language": str(item.get("language") or ""),
        "privacy": str(item.get("privacy") or ""),
        "info_link": item.get("infoLink"),
        "fields": fields,
    }


def build_payload(
    schema_id: int,
    name: str | None,
    values: dict[str, Any],
) -> dict[str, Any]:
    item = copy.deepcopy(_definition(schema_id))
    item["name"] = (name or "").strip() or str(item.get("name") or item.get("definitionName"))
    item["enable"] = True
    item["priority"] = int(item.get("priority") or 25)
    item["appProfileId"] = 1
    item["tags"] = []
    urls = [str(url) for url in item.get("indexerUrls") or []]
    merged = []
    for field in item.get("fields") or []:
        if not isinstance(field, dict):
            continue
        name_key = str(field.get("name") or "")
        current = field.get("value")
        if name_key in values:
            current = values[name_key]
        if field.get("name") == "definitionFile" and not current:
            current = item.get("definitionName")
        if field.get("selectOptionsProviderAction") == "getUrls" and not current and urls:
            current = urls[0]
        field = {**field, "value": _field_value(field, current)}
        merged.append(field)
    item["fields"] = merged
    return item


def existing_payload(indexer_id: int) -> dict[str, Any]:
    item = _request("GET", f"/api/v1/indexer/{indexer_id}")
    if not isinstance(item, dict):
        raise RuntimeError("Индексатор не найден")
    return item


def edit_view(indexer_id: int) -> dict[str, Any]:
    item = existing_payload(indexer_id)
    fields = []
    for field in item.get("fields") or []:
        if not isinstance(field, dict) or field.get("name") == "definitionFile":
            continue
        value = field.get("value")
        has_value = bool(value)
        if _is_secret(field):
            value = ""
        fields.append(
            {
                "name": field.get("name"),
                "label": field.get("label"),
                "help_text": field.get("helpText"),
                "type": field.get("type"),
                "value": value,
                "advanced": bool(field.get("advanced")),
                "privacy": field.get("privacy"),
                "unit": field.get("unit"),
                "is_float": bool(field.get("isFloat")),
                "select_options": field.get("selectOptions") or [],
                "text": field.get("text"),
                "has_value": has_value,
            }
        )
    return {
        "id": indexer_id,
        "name": str(item.get("name") or ""),
        "definition_name": str(item.get("definitionName") or ""),
        "description": str(item.get("description") or ""),
        "privacy": str(item.get("privacy") or ""),
        "language": str(item.get("language") or ""),
        "enable": bool(item.get("enable")),
        "priority": int(item.get("priority") or 25),
        "info_link": item.get("infoLink"),
        "fields": fields,
    }


def _merge_edit_payload(item: dict[str, Any], values: dict[str, Any]) -> dict[str, Any]:
    payload = copy.deepcopy(item)
    merged = []
    for field in payload.get("fields") or []:
        if not isinstance(field, dict):
            continue
        name_key = str(field.get("name") or "")
        if name_key in values and values[name_key] not in ("", None):
            field["value"] = _field_value(field, values[name_key])
        elif name_key in values and not _is_secret(field):
            field["value"] = _field_value(field, values[name_key])
        merged.append(field)
    payload["fields"] = merged
    return payload


def test_payload(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        result = _request("POST", "/api/v1/indexer/test", payload)
    except UpstreamError as exc:
        return {"ok": False, "message": exc.message}
    if isinstance(result, list) and result:
        message = "; ".join(
            str(item.get("errorMessage") or item)
            for item in result
            if isinstance(item, dict)
        )
        return {"ok": False, "message": message or "Prowlarr отклонил настройки"}
    return {"ok": True, "message": "Индексатор ответил"}


def create_indexer(payload: dict[str, Any]) -> dict[str, Any]:
    item = _request(
        "POST",
        "/api/v1/indexer?forceSave=true",
        payload,
        timeout=120,
    )
    return item if isinstance(item, dict) else {}


def update_indexer(indexer_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    item = _request("PUT", f"/api/v1/indexer/{indexer_id}?forceSave=true", payload)
    return item if isinstance(item, dict) else {}


def delete_indexer(indexer_id: int) -> None:
    _request("DELETE", f"/api/v1/indexer/{indexer_id}")


def _proxy_entries() -> list[dict[str, Any]]:
    try:
        data = json.loads(get_settings().torznab_indexers or "[]")
    except ValueError:
        return []
    if isinstance(data, dict):
        data = data.get("indexers") or []
    return [item for item in data if isinstance(item, dict)] if isinstance(data, list) else []


def proxy_view(indexer_id: int) -> list[dict[str, Any]]:
    return [
        {
            "slug": item.get("slug"),
            "media": item.get("media"),
            "profile": item.get("profile"),
            "channel_title": item.get("channel_title"),
            "priority": item.get("priority"),
            "watch": bool(item.get("watch")),
        }
        for item in _proxy_entries()
        if int(item.get("indexer_id") or 0) == indexer_id
    ]


def torznab_slug(values: dict[str, Any]) -> str | None:
    """Slug прокси из `apiPath` индексатора Prowlarr: `/torznab/<slug>`."""
    match = re.search(r"/torznab/([a-z0-9-]+)", str(values.get("apiPath") or ""))
    return match.group(1) if match else None


def _source_indexer_id(slug: str | None) -> int | None:
    if not slug:
        return None
    config = torznab_config.by_slug(slug)
    return config.indexer_id if config is not None else None


def all_indexers() -> list[dict[str, Any]]:
    data = _request("GET", "/api/v1/indexer")
    items = data if isinstance(data, list) else []
    result = []
    for item in items:
        if not isinstance(item, dict) or item.get("id") is None:
            continue
        indexer_id = int(item["id"])
        fields = [f for f in item.get("fields") or [] if isinstance(f, dict)]
        auth_names = {
            "username",
            "password",
            "cookie",
            "passkey",
            "rsskey",
            "rss_key",
            "apikey",
            "api_key",
            "token",
            "email",
            "login",
        }
        auth = [
            str(f.get("name"))
            for f in fields
            if str(f.get("name") or "").lower() in auth_names
            and f.get("type") not in ("info", "checkbox", "select")
        ]
        values = {
            str(f.get("name")): f.get("value")
            for f in fields
            if f.get("name")
        }
        is_torznab = str(item.get("implementation") or "") == "Torznab"
        slug = torznab_slug(values) if is_torznab else None
        # Прокси CinePick — только те Torznab-индексаторы, чей slug есть в
        # TORZNAB_INDEXERS. Внешние Torznab-прокси (например, rtproxy)
        # остаются обычными индексаторами: их настраивают в Prowlarr.
        is_proxy = is_torznab and slug is not None and _source_indexer_id(slug) is not None
        result.append(
            {
                "id": indexer_id,
                "name": str(item.get("name") or f"#{indexer_id}"),
                "enable": bool(item.get("enable")),
                "privacy": str(item.get("privacy") or ""),
                "protocol": str(item.get("protocol") or ""),
                "implementation": str(item.get("implementation") or ""),
                "supports_search": bool(item.get("supportsSearch")),
                "auth_fields": auth,
                "proxy": proxy_view(indexer_id),
                "is_proxy": is_proxy,
                "base_url": str(values.get("baseUrl") or ""),
                "torznab_slug": slug,
                "source_indexer_id": _source_indexer_id(slug) if is_proxy else None,
            }
        )
    return result


def validate_proxy(
    *,
    indexer_id: int,
    name: str,
    media: str,
    profile: str,
    slug: str,
) -> None:
    TorznabIndexer.model_validate(
        {
            "slug": slug.strip().lower(),
            "indexer_id": int(indexer_id),
            "media": media,
            "profile": profile,
            "channel_title": "CinePick",
            "priority": 100,
            "prowlarr_name": name,
            "watch": False,
        }
    )


def upsert_proxy(
    db: Any,
    *,
    indexer_id: int,
    name: str,
    media: str,
    profile: str,
    slug: str,
    channel_title: str = "CinePick",
    priority: int = 100,
    watch: bool = False,
) -> None:
    entries = _proxy_entries()
    entry = {
        "slug": slug.strip().lower(),
        "indexer_id": int(indexer_id),
        "media": media,
        "profile": profile,
        "channel_title": channel_title.strip() or "CinePick",
        "priority": int(priority),
        "prowlarr_name": name,
        "watch": bool(watch),
    }
    TorznabIndexer.model_validate(entry)
    # Один индексатор может быть и movie, и tv: правим только выбранный media,
    # остальные прокси сохраняем.
    entries = [
        item
        for item in entries
        if not (
            int(item.get("indexer_id") or 0) == indexer_id
            and str(item.get("media") or "") == media
        )
        and str(item.get("slug") or "") != entry["slug"]
    ]
    entries.append(entry)
    save_setting(db, "torznab_indexers", json.dumps(entries, ensure_ascii=False))


def remove_proxy(db: Any, indexer_id: int, media: str | None = None) -> None:
    entries = [
        item
        for item in _proxy_entries()
        if not (
            int(item.get("indexer_id") or 0) == indexer_id
            and (media is None or str(item.get("media") or "") == media)
        )
    ]
    save_setting(db, "torznab_indexers", json.dumps(entries, ensure_ascii=False))


def profiles() -> dict[str, tuple[str, ...]]:
    return _MEDIA_PROFILES
