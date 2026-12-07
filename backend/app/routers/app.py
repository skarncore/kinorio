"""Раздача Android-обёртки CinePick."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

router = APIRouter(prefix="/api/app", tags=["app"])

APK_DIR = Path(__file__).resolve().parents[3] / "android" / "cinepick-tv"
APK_PATH = APK_DIR / "cinepick-tv.apk"
VERSION_PATH = APK_DIR / "version.json"


@router.get("/android", include_in_schema=False)
def android_apk() -> FileResponse:
    if not APK_PATH.exists():
        raise HTTPException(status_code=404, detail="APK не собран")
    return FileResponse(
        APK_PATH,
        media_type="application/vnd.android.package-archive",
        filename="cinepick-tv.apk",
    )


@router.get("/version")
def app_version() -> dict:
    """Версия APK, которую отдаёт сервер: приложение сравнивает со своей."""
    if not APK_PATH.exists() or not VERSION_PATH.exists():
        raise HTTPException(status_code=404, detail="APK не собран")
    try:
        data = json.loads(VERSION_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise HTTPException(status_code=500, detail="version.json не читается") from exc
    return {
        "version_name": str(data.get("version_name") or ""),
        "version_code": int(data.get("version_code") or 0),
        "url": "/api/app/android",
    }
