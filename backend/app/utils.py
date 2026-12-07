from __future__ import annotations

import uuid
from datetime import datetime, timezone


def uuid4() -> str:
    return uuid.uuid4().hex


def utcnow() -> datetime:
    """Naive UTC — consistent with SQLite storage."""
    return datetime.now(timezone.utc).replace(tzinfo=None)
