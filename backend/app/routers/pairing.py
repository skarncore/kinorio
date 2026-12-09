from __future__ import annotations

import secrets
import threading
import time
from collections import deque
from datetime import datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..cache import cache
from ..config import get_settings
from ..db import get_db
from ..device_auth import hash_token
from ..models import Device, PairingCode
from ..runtime_settings import save_settings
from ..services import jellyfin_setup
from ..utils import utcnow, uuid4

router = APIRouter(prefix="/api/pair", tags=["pairing"])

CODE_TTL = timedelta(minutes=10)
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
_attempts: dict[str, deque[float]] = {}
_attempts_lock = threading.Lock()


class PairingStartOut(BaseModel):
    code: str
    expires_at: datetime


class PairingClaimIn(BaseModel):
    code: str
    device_name: str | None = None


class PairingClaimOut(BaseModel):
    device_id: str
    name: str
    username: str
    password: str


class QuickConnectStartOut(BaseModel):
    code: str
    secret: str


class QuickConnectPollOut(BaseModel):
    status: str
    user_id: str | None = None
    user_name: str | None = None


class JellyfinLinkStatusOut(BaseModel):
    linked: bool
    user_name: str | None = None


class QuickConnectApproveIn(BaseModel):
    code: str


class QuickConnectApproveOut(BaseModel):
    ok: bool


class DeviceOut(BaseModel):
    id: str
    name: str
    username: str
    created_at: datetime
    last_seen_at: datetime | None
    revoked: bool


def _normalize(code: str) -> str:
    return "".join(ch for ch in code.upper() if ch.isalnum())


def _format(code: str) -> str:
    return f"{code[:4]}-{code[4:]}" if len(code) == 8 else code


def _new_code() -> str:
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(8))


def _require_management(request: Request) -> None:
    if getattr(request.state, "auth_type", "") == "device":
        raise HTTPException(
            status_code=403,
            detail="Управление сопряжением доступно только из веб-интерфейса",
        )


def _allow_claim(ip: str) -> bool:
    now = time.monotonic()
    with _attempts_lock:
        bucket = _attempts.setdefault(ip or "unknown", deque())
        while bucket and now - bucket[0] > 60:
            bucket.popleft()
        if len(bucket) >= 10:
            return False
        bucket.append(now)
        return True


@router.post("/start", response_model=PairingStartOut)
def start_pairing(
    request: Request, db: Session = Depends(get_db)
) -> PairingStartOut:
    _require_management(request)
    now = utcnow()
    code = _new_code()
    for _ in range(5):
        existing = (
            db.query(PairingCode)
            .filter(
                PairingCode.code_hash == hash_token(code),
                PairingCode.used_at.is_(None),
                PairingCode.expires_at > now,
            )
            .first()
        )
        if existing is None:
            break
        code = _new_code()
    expires = now + CODE_TTL
    db.add(
        PairingCode(
            id=uuid4(),
            code_hash=hash_token(code),
            created_at=now,
            expires_at=expires,
        )
    )
    db.commit()
    return PairingStartOut(code=_format(code), expires_at=expires)


@router.post("/claim", response_model=PairingClaimOut)
def claim_pairing(
    payload: PairingClaimIn, request: Request, db: Session = Depends(get_db)
) -> PairingClaimOut:
    client = request.client.host if request.client else ""
    if not _allow_claim(client):
        raise HTTPException(status_code=429, detail="Слишком много попыток, подождите")
    normalized = _normalize(payload.code)
    if len(normalized) != 8:
        raise HTTPException(status_code=400, detail="Код недействителен или истёк")
    now = utcnow()
    row = (
        db.query(PairingCode)
        .filter(
            PairingCode.code_hash == hash_token(normalized),
            PairingCode.used_at.is_(None),
            PairingCode.expires_at > now,
        )
        .first()
    )
    if row is None:
        raise HTTPException(status_code=400, detail="Код недействителен или истёк")

    name = (payload.device_name or row.device_name or "Android TV").strip()[:120]
    username = f"tv-{secrets.token_hex(6)}"
    password = secrets.token_urlsafe(32)
    device = Device(
        id=uuid4(),
        name=name or "Android TV",
        username=username,
        password_hash=hash_token(password),
        created_at=now,
        last_seen_at=now,
        revoked=False,
    )
    row.used_at = now
    db.add(device)
    db.commit()
    return PairingClaimOut(
        device_id=device.id,
        name=device.name,
        username=username,
        password=password,
    )


def _jellyfin_url() -> str:
    url = (get_settings().jellyfin_url or "").strip().rstrip("/")
    if not url:
        raise HTTPException(status_code=400, detail="Сначала укажите адрес Jellyfin")
    return url


@router.post("/jellyfin/start", response_model=QuickConnectStartOut)
def start_jellyfin_quick_connect(request: Request) -> QuickConnectStartOut:
    _require_management(request)
    try:
        result = jellyfin_setup.quick_connect_start(_jellyfin_url())
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return QuickConnectStartOut(code=result["code"], secret=result["secret"])


@router.get("/jellyfin/poll", response_model=QuickConnectPollOut)
def poll_jellyfin_quick_connect(
    secret: str, request: Request, db: Session = Depends(get_db)
) -> QuickConnectPollOut:
    _require_management(request)
    if not secret.strip():
        raise HTTPException(status_code=400, detail="Пустой Quick Connect secret")
    try:
        result = jellyfin_setup.quick_connect_poll(_jellyfin_url(), secret.strip())
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if result.get("status") != "ok":
        return QuickConnectPollOut(status="pending")
    save_settings(
        db,
        {
            "jellyfin_user_token": result["token"],
            "jellyfin_user_id": result.get("user_id") or "",
        },
    )
    cache.invalidate_service("jellyfin")
    return QuickConnectPollOut(
        status="ok",
        user_id=result.get("user_id") or None,
        user_name=result.get("user_name") or None,
    )


@router.get("/jellyfin/status", response_model=JellyfinLinkStatusOut)
def jellyfin_link_status(request: Request) -> JellyfinLinkStatusOut:
    _require_management(request)
    token = (get_settings().jellyfin_user_token or "").strip()
    if not token:
        return JellyfinLinkStatusOut(linked=False)
    return JellyfinLinkStatusOut(
        linked=True,
        user_name=jellyfin_setup.quick_connect_user_name(_jellyfin_url(), token),
    )


@router.post("/jellyfin/approve", response_model=QuickConnectApproveOut)
def approve_jellyfin_quick_connect(
    payload: QuickConnectApproveIn, request: Request
) -> QuickConnectApproveOut:
    """Подтвердить код, который Jellyfin показывает на новом устройстве."""
    _require_management(request)
    code = "".join(ch for ch in payload.code if ch.isdigit())
    if len(code) != 6:
        raise HTTPException(status_code=400, detail="Код Jellyfin состоит из 6 цифр")
    token = (get_settings().jellyfin_user_token or "").strip()
    if not token:
        raise HTTPException(
            status_code=409,
            detail="Сначала привяжите Jellyfin через Quick Connect",
        )
    try:
        ok = jellyfin_setup.quick_connect_authorize(_jellyfin_url(), token, code)
    except Exception as exc:  # noqa: BLE001
        status = getattr(exc, "status", None)
        if status in (400, 404):
            raise HTTPException(
                status_code=400,
                detail="Код не найден или уже истёк — обновите его на телевизоре",
            ) from exc
        if status in (401, 403):
            raise HTTPException(
                status_code=409,
                detail="Привязка Jellyfin недействительна — привяжите заново",
            ) from exc
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not ok:
        raise HTTPException(
            status_code=400,
            detail="Код не найден или уже истёк — обновите его на телевизоре",
        )
    return QuickConnectApproveOut(ok=True)


@router.get("/devices", response_model=list[DeviceOut])
def list_devices(
    request: Request, db: Session = Depends(get_db)
) -> list[DeviceOut]:
    _require_management(request)
    rows = db.query(Device).order_by(Device.created_at.desc()).all()
    return [
        DeviceOut(
            id=row.id,
            name=row.name,
            username=row.username,
            created_at=row.created_at,
            last_seen_at=row.last_seen_at,
            revoked=row.revoked,
        )
        for row in rows
    ]


@router.delete("/devices/{device_id}")
def revoke_device(
    device_id: str, request: Request, db: Session = Depends(get_db)
) -> dict[str, Any]:
    _require_management(request)
    row = db.get(Device, device_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Устройство не найдено")
    row.revoked = True
    db.commit()
    return {"ok": True}
