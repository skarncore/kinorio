from __future__ import annotations

from typing import Any

from ..config import get_settings
from ..http import get_http


class JellyseerrClient:
    def __init__(self) -> None:
        self.settings = get_settings()
        self.mock = self.settings.is_mock
        self.enabled = bool(self.settings.jellyseerr_url and self.settings.jellyseerr_api_key)

    @property
    def _headers(self) -> dict[str, str]:
        return {"X-Api-Key": self.settings.jellyseerr_api_key}

    def create_request(self, media_type: str, tmdb_id: int) -> dict[str, Any]:
        if self.mock:
            return {"id": f"jellyseerr-{media_type}-{tmdb_id}", "status": "requested"}
        if not self.enabled:
            raise RuntimeError("jellyseerr is not configured")
        payload: dict[str, Any] = {"mediaType": media_type, "mediaId": tmdb_id}
        if media_type == "tv":
            payload["seasons"] = "all"
        response = get_http().request(
            "jellyseerr",
            "POST",
            f"{self.settings.jellyseerr_url.rstrip('/')}/api/v1/request",
            json=payload,
            headers=self._headers,
        )
        return response.json()

    def status(self, external_id: str) -> str:
        if self.mock:
            return "requested"
        if not self.enabled:
            return "requested"
        data = get_http().get_json(
            "jellyseerr",
            f"{self.settings.jellyseerr_url.rstrip('/')}/api/v1/request/{external_id}",
            headers=self._headers,
        )
        raw = int((data.get("request") or data).get("status") or 1)
        return {1: "requested", 2: "downloading", 3: "requested"}.get(raw, "requested")


def jellyseerr() -> JellyseerrClient:
    return JellyseerrClient()
