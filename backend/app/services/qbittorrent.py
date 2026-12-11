from __future__ import annotations

import json
import logging
import re
import time
from typing import Any

from ..config import get_settings
from ..http import UpstreamError, get_http

log = logging.getLogger(__name__)

PAUSED_STATES = {"pausedDL", "pausedUP", "stoppedDL", "stoppedUP"}

_cookie: str | None = None
_cookie_at: float = 0.0
_COOKIE_TTL = 600.0


def reset_session() -> None:
    """Сбросить закэшированный SID после смены адреса или учётных данных."""
    global _cookie, _cookie_at
    _cookie = None
    _cookie_at = 0.0


class QBittorrentClient:
    """Minimal WebUI API client: pause/resume downloads by torrent hash."""

    def __init__(self) -> None:
        self.settings = get_settings()
        self.mock = self.settings.is_mock
        self.enabled = not self.mock and bool(
            self.settings.qbittorrent_url
            and self.settings.qbittorrent_username
            and self.settings.qbittorrent_password
        )

    def _base(self) -> str:
        return self.settings.qbittorrent_url.rstrip("/")

    def _login(self) -> str:
        """Cookie для API; пустая строка — сервер пускает без авторизации."""
        global _cookie, _cookie_at
        now = time.monotonic()
        if _cookie is not None and now - _cookie_at < _COOKIE_TTL:
            return _cookie
        cookie = self._login_once()
        if not cookie:
            if not self._allows_anonymous():
                raise UpstreamError("qbittorrent", "login returned no SID cookie")
            # qBittorrent с bypass-аутентификацией (whitelist подсетей)
            # отвечает 204 без Set-Cookie и пускает API без cookie. Падать
            # здесь нельзя: иначе паки и управление загрузками ломаются на
            # ровном месте, хотя сервер доступен.
            log.info(
                "qbittorrent: логин без SID, API доступен без cookie "
                "(bypass-аутентификация)"
            )
            cookie = ""
        _cookie = cookie
        _cookie_at = now
        return cookie

    def _login_once(self) -> str | None:
        """Одна попытка логина: Set-Cookie из ответа, затем общий jar."""
        response = get_http().request(
            "qbittorrent",
            "POST",
            f"{self._base()}/api/v2/auth/login",
            data={
                "username": self.settings.qbittorrent_username,
                "password": self.settings.qbittorrent_password,
            },
            headers={"Referer": self._base()},
        )
        if response.status_code not in (200, 204):
            raise UpstreamError("qbittorrent", "login failed", status=response.status_code)
        # qBittorrent 5 names the cookie QBT_SID_<port>, older versions use SID.
        for name, value in response.cookies.items():
            if "SID" in name.upper():
                return f"{name}={value}"
        # qBittorrent 5 отвечает 204 без Set-Cookie, если в запросе уже был
        # живой SID: общий httpx-клиент хранит его в своём jar. Без этого
        # fallback каждая перелогинка после истечения TTL падала с
        # «login returned no SID cookie» до конца серверной сессии.
        cookie = get_http().cookie(self._base(), "SID") or ""
        if cookie:
            return cookie
        log.warning(
            "qbittorrent: логин вернул %s без Set-Cookie, в jar нет SID",
            response.status_code,
        )
        return None

    def _allows_anonymous(self) -> bool:
        """Пускает ли qBittorrent API без cookie (bypass-аутентификация)."""
        try:
            response = get_http().request(
                "qbittorrent",
                "GET",
                f"{self._base()}/api/v2/app/version",
                timeout=5,
            )
        except UpstreamError:
            return False
        return response.status_code == 200

    def _auth_headers(self, *, referer: bool = False) -> dict[str, str]:
        """Заголовки для API: cookie, если он есть, и Referer для POST."""
        cookie = self._login()
        headers: dict[str, str] = {}
        if cookie:
            headers["Cookie"] = cookie
        if referer:
            headers["Referer"] = self._base()
        return headers

    def _post(self, path: str, data: dict[str, Any]) -> None:
        response = get_http().request(
            "qbittorrent",
            "POST",
            f"{self._base()}{path}",
            data=data,
            headers=self._auth_headers(referer=True),
        )
        if response.status_code not in (200, 204):
            # qBittorrent отвечает 415 «Fails.» и текстом причины: без тела
            # в логе видно только «pack add failed» и ничего больше
            body = " ".join((response.text or "").split())[:200]
            message = f"{path}: {body}" if body else path
            raise UpstreamError("qbittorrent", message, status=response.status_code)

    def set_limits(
        self, *, download: int | None = None, upload: int | None = None
    ) -> None:
        """Лимиты скорости в байтах в секунду (0 — без ограничения)."""
        if not self.enabled:
            raise UpstreamError("qbittorrent", "not configured", status=503)
        pairs = (
            ("setDownloadLimit", "setGlobalDownloadLimit", download),
            ("setUploadLimit", "setGlobalUploadLimit", upload),
        )
        for path, legacy, value in pairs:
            if value is None:
                continue
            try:
                self._post(f"/api/v2/transfer/{path}", {"limit": int(value)})
            except UpstreamError:
                # qBittorrent 4.x называет методы иначе
                self._post(f"/api/v2/transfer/{legacy}", {"limit": int(value)})

    def limits(self) -> dict[str, int]:
        if not self.enabled:
            return {}
        prefs = get_http().get_json(
            "qbittorrent",
            f"{self._base()}/api/v2/app/preferences",
            headers=self._auth_headers(),
        )
        return {
            "download": int(prefs.get("dl_limit") or 0),
            "upload": int(prefs.get("up_limit") or 0),
        }

    def torrents(self) -> dict[str, dict[str, Any]]:
        if not self.enabled:
            return {}
        data = get_http().get_json(
            "qbittorrent",
            f"{self._base()}/api/v2/torrents/info",
            headers=self._auth_headers(),
        )
        return {
            str(item.get("hash") or "").lower(): item
            for item in data
            if isinstance(item, dict) and item.get("hash")
        }

    def torrent(self, torrent_hash: str) -> dict[str, Any] | None:
        return self.torrents().get(str(torrent_hash).lower())

    def add(
        self,
        url: str,
        *,
        paused: bool = True,
        category: str | None = None,
        save_path: str | None = None,
    ) -> str | None:
        """Добавить торрент (магнит или ссылку на .torrent).

        Возвращает хеш добавленного торрента, если qBittorrent его сообщил
        (5.x: `added_torrent_ids`, магнит: `xt=urn:btih:…`), иначе None.
        Хеш нужен вызывающему: имя торрента внутри .torrent не совпадает с
        названием раздачи, поэтому ждать по имени нельзя.
        """
        if not self.enabled:
            raise UpstreamError("qbittorrent", "not configured", status=503)
        data: dict[str, Any] = {
            "urls": url,
            # 5.x понимает stopped, 4.x — paused; отправляем оба
            "paused": "true" if paused else "false",
            "stopped": "true" if paused else "false",
            "autoTMM": "false",
        }
        if category:
            data["category"] = category
        if save_path:
            data["savepath"] = save_path
        response = get_http().request(
            "qbittorrent",
            "POST",
            f"{self._base()}/api/v2/torrents/add",
            data=data,
            headers=self._auth_headers(referer=True),
        )
        added = self._parse_add(response)
        if added:
            return added
        # магнит: хеш известен до постановки в очередь, qBittorrent 4.x
        # отвечает текстом «Ok.» и id не сообщает
        magnet = re.search(r"xt=urn:btih:([0-9a-zA-Z]{32,40})", url, re.I)
        return magnet.group(1).lower() if magnet else None

    def add_bytes(
        self,
        content: bytes,
        filename: str,
        *,
        paused: bool = True,
        category: str | None = None,
        save_path: str | None = None,
    ) -> str | None:
        """Добавить торрент содержимым .torrent, а не ссылкой.

        Так мы сами видим, что трекер вернул вместо файла (например, «лимит
        торрент-файлов в сутки»), и не тратим лимит дважды: один раз на
        проверку, второй — на скачивание qBittorrent'ом.
        """
        if not self.enabled:
            raise UpstreamError("qbittorrent", "not configured", status=503)
        if not content:
            raise UpstreamError("qbittorrent", "empty torrent", status=400)
        data: dict[str, Any] = {
            "paused": "true" if paused else "false",
            "stopped": "true" if paused else "false",
            "autoTMM": "false",
        }
        if category:
            data["category"] = category
        if save_path:
            data["savepath"] = save_path
        response = get_http().request(
            "qbittorrent",
            "POST",
            f"{self._base()}/api/v2/torrents/add",
            data=data,
            files={
                "torrents": (
                    filename or "release.torrent",
                    content,
                    "application/x-bittorrent",
                )
            },
            headers=self._auth_headers(referer=True),
        )
        return self._parse_add(response)

    def _parse_add(self, response: Any) -> str | None:
        # qBittorrent 5.x отвечает 202 и JSON
        # {"success_count":0,"pending_count":1,…}. Это не ошибка.
        if response.status_code not in (200, 202, 204):
            body = " ".join((response.text or "").split())[:200]
            raise UpstreamError(
                "qbittorrent",
                f"add: {body or response.status_code}",
                status=response.status_code,
            )
        body = (response.text or "").strip()
        added_ids: list[str] = []
        if body.startswith("{"):
            try:
                info = json.loads(body)
            except ValueError:
                info = {}
            if info:
                raw_ids = info.get("added_torrent_ids") or []
                if isinstance(raw_ids, list):
                    added_ids = [
                        str(item).strip().lower() for item in raw_ids if str(item).strip()
                    ]
                added = int(info.get("success_count") or 0)
                pending = int(info.get("pending_count") or 0)
                if not added and not pending and not added_ids:
                    raise UpstreamError(
                        "qbittorrent", f"add: {body[:200]}", status=response.status_code
                    )
        return added_ids[0] if added_ids else None

    def logs(self, limit: int = 500) -> list[dict[str, Any]]:
        """Журнал qBittorrent для архива диагностики."""
        if self.mock or not self.enabled:
            return []
        response = get_http().request(
            "qbittorrent",
            "GET",
            f"{self._base()}/api/v2/log/main",
            params={"last_known_id": -1},
            headers=self._auth_headers(referer=True),
        )
        if not response.content:
            return []
        try:
            data = response.json()
        except ValueError:
            return []
        return data[-limit:] if isinstance(data, list) else []

    def files(self, torrent_hash: str) -> list[dict[str, Any]]:
        if not self.enabled:
            return []
        data = get_http().get_json(
            "qbittorrent",
            f"{self._base()}/api/v2/torrents/files",
            params={"hash": torrent_hash},
            headers=self._auth_headers(),
        )
        return [item for item in data if isinstance(item, dict)] if isinstance(data, list) else []

    def set_file_priorities(self, torrent_hash: str, indices: list[int]) -> None:
        """Оставить только выбранные файлы (остальным priority 0)."""
        if not self.enabled:
            return
        current = self.files(torrent_hash)
        skip = [
            int(item.get("index"))
            for item in current
            if int(item.get("index") or 0) not in indices
        ]
        if skip:
            self._post(
                "/api/v2/torrents/filePrio",
                # файлы — через «|»: qBittorrent 5.x ждёт именно такой разделитель
                {"hash": torrent_hash, "id": "|".join(str(i) for i in skip), "priority": 0},
            )
        if indices:
            self._post(
                "/api/v2/torrents/filePrio",
                {
                    "hash": torrent_hash,
                    "id": "|".join(str(i) for i in indices),
                    "priority": 1,
                },
            )

    def remove(self, torrent_hash: str, *, delete_files: bool = False) -> None:
        self._post(
            "/api/v2/torrents/delete",
            {"hashes": torrent_hash, "deleteFiles": "true" if delete_files else "false"},
        )

    def stop(self, torrent_hash: str) -> None:
        self._post("/api/v2/torrents/stop", {"hashes": torrent_hash})

    def start(self, torrent_hash: str) -> None:
        self._post("/api/v2/torrents/start", {"hashes": torrent_hash})


def qbittorrent() -> QBittorrentClient:
    return QBittorrentClient()
