from __future__ import annotations

from typing import Any
from urllib.parse import quote

from ..http import UpstreamError, get_http

_CLIENT = (
    'MediaBrowser Client="CinePick", Device="Setup", '
    'DeviceId="cinepick-setup", Version="1.0"'
)


def _url(base: str, path: str) -> str:
    return f"{base.rstrip('/')}{path}"


def _request(
    url: str,
    method: str,
    path: str,
    *,
    headers: dict[str, str] | None = None,
    payload: dict[str, Any] | None = None,
) -> Any:
    response = get_http().request(
        "jellyfin",
        method,
        _url(url, path),
        json=payload,
        headers=headers or {},
        timeout=20,
        max_retries=0,
    )
    if not response.content:
        return None
    try:
        return response.json()
    except ValueError:
        return None


def public_info(url: str) -> dict[str, Any]:
    data = _request(url, "GET", "/System/Info/Public")
    return data if isinstance(data, dict) else {}


def _startup_user_name(url: str) -> str:
    data = _request(url, "GET", "/Startup/User", headers={"Authorization": _CLIENT})
    if isinstance(data, dict):
        return str(data.get("Name") or "")
    return ""


def _create_first_admin(url: str, username: str, password: str) -> None:
    existing = _startup_user_name(url)
    # "root" — дефолтная заготовка Jellyfin, пользователя ещё нет.
    if not existing or existing == "root":
        try:
            _request(
                url,
                "POST",
                "/Startup/User",
                headers={"Authorization": _CLIENT},
                payload={"Name": username, "Password": password},
            )
        except UpstreamError as exc:
            # Пользователь уже создан параллельно/предыдущей попыткой.
            if exc.status not in (403, 409):
                raise
    try:
        _request(
            url,
            "POST",
            "/Startup/Complete",
            headers={"Authorization": _CLIENT},
        )
    except UpstreamError as exc:
        if exc.status not in (403, 409):
            raise


def _authenticate(url: str, username: str, password: str) -> dict[str, Any]:
    data = _request(
        url,
        "POST",
        "/Users/AuthenticateByName",
        headers={"Authorization": _CLIENT},
        payload={"Username": username, "Pw": password},
    )
    if not isinstance(data, dict) or not data.get("AccessToken"):
        raise UpstreamError("jellyfin", "не удалось войти администратором")
    return data


def _existing_key(url: str, token: str) -> str | None:
    data = _request(
        url,
        "GET",
        "/Auth/Keys",
        headers={"Authorization": f'MediaBrowser Token="{token}"'},
    )
    items = data.get("Items", []) if isinstance(data, dict) else []
    for item in items:
        if (
            isinstance(item, dict)
            and item.get("AppName") == "CinePick"
            and item.get("AccessToken")
        ):
            return str(item["AccessToken"])
    return None


def _create_key(url: str, token: str) -> str:
    headers = {"Authorization": f'MediaBrowser Token="{token}"'}
    _request(url, "POST", "/Auth/Keys?App=CinePick", headers=headers)
    key = _existing_key(url, token)
    if not key:
        raise UpstreamError("jellyfin", "API-ключ создан, но не найден в списке")
    return key


def provision(url: str, username: str, password: str) -> dict[str, Any]:
    """Создаёт первого админа при необходимости и выпускает API-ключ.

    Пароль администратора используется только в этом вызове и никуда не
    сохраняется.
    """
    if not username.strip() or not password:
        raise UpstreamError("jellyfin", "нужны логин и пароль администратора")

    info = public_info(url)
    created_admin = False
    if not info.get("StartupWizardCompleted", True):
        _create_first_admin(url, username.strip(), password)
        created_admin = True

    auth = _authenticate(url, username.strip(), password)
    token = str(auth["AccessToken"])
    user = auth.get("User") or {}
    api_key = _existing_key(url, token) or _create_key(url, token)
    return {
        "api_key": api_key,
        "user_id": str(user.get("Id") or ""),
        "user_name": str(user.get("Name") or username.strip()),
        "created_admin": created_admin,
    }


def quick_connect_start(url: str) -> dict[str, str]:
    data = _request(
        url,
        "POST",
        "/QuickConnect/Initiate",
        headers={"Authorization": _CLIENT},
    )
    if not isinstance(data, dict) or not data.get("Secret") or not data.get("Code"):
        raise UpstreamError("jellyfin", "Quick Connect не вернул код")
    return {"secret": str(data["Secret"]), "code": str(data["Code"])}


def _user_headers(token: str) -> dict[str, str]:
    # Jellyfin 12.x не принимает X-Emby-Token; MediaBrowser работает на 10–12.
    return {"Authorization": f'MediaBrowser Token="{token}"'}


def quick_connect_authorize(url: str, token: str, code: str) -> bool:
    """Подтвердить код Quick Connect от имени пользователя Jellyfin."""
    data = _request(
        url,
        "POST",
        f"/QuickConnect/Authorize?code={quote(str(code), safe='')}",
        headers=_user_headers(token),
    )
    return bool(data)


def quick_connect_user_name(url: str, token: str) -> str | None:
    """Имя пользователя, которому принадлежит сохранённый токен Jellyfin."""
    try:
        data = _request(url, "GET", "/Users/Me", headers=_user_headers(token))
    except UpstreamError:
        return None
    if isinstance(data, dict):
        name = str(data.get("Name") or "").strip()
        return name or None
    return None


def quick_connect_poll(url: str, secret: str) -> dict[str, Any]:
    try:
        state = _request(
            url,
            "GET",
            f"/QuickConnect/Connect?secret={secret}",
            headers={"Authorization": _CLIENT},
        )
    except UpstreamError as exc:
        if exc.status == 404:
            return {"status": "pending"}
        raise
    if not isinstance(state, dict) or not state.get("Authenticated"):
        return {"status": "pending"}
    data = _request(
        url,
        "POST",
        "/Users/AuthenticateWithQuickConnect",
        headers={"Authorization": _CLIENT},
        payload={"Secret": secret},
    )
    if not isinstance(data, dict) or not data.get("AccessToken"):
        raise UpstreamError("jellyfin", "Quick Connect не вернул токен")
    user = data.get("User") or {}
    return {
        "status": "ok",
        "token": str(data["AccessToken"]),
        "user_id": str(user.get("Id") or ""),
        "user_name": str(user.get("Name") or ""),
    }
