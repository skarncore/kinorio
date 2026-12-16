from __future__ import annotations

import logging
import re
from logging.handlers import RotatingFileHandler
from pathlib import Path

_SECRET_QUERY = re.compile(
    r"(?i)((?:api_key|apikey|access_token|token|password)=)[^&\s\"']+"
)


def redact(text: str) -> str:
    """Скрывает секреты в query-параметрах и тексте логов."""
    return _SECRET_QUERY.sub(r"\1***", text)


class RedactSecretsFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = redact(record.msg)
        if record.args:
            record.args = tuple(
                redact(value) if isinstance(value, str) else value
                for value in record.args
            )
        return True


def install_log_redaction() -> None:
    """Вешает фильтр на корневой логгер и шумные клиенты."""
    filt = RedactSecretsFilter()
    root = logging.getLogger()
    root.addFilter(filt)
    for name in ("httpx", "httpcore", "uvicorn.access"):
        logging.getLogger(name).addFilter(filt)


def install_file_logging(name: str) -> None:
    """Дублировать логи в data/logs/<name>.log для архива диагностики.

    В stdout по-прежнему идёт всё, что нужно docker logs; файл нужен,
    чтобы пользователь мог скачать логи из интерфейса без доступа к NAS.
    """
    try:
        from .config import data_root

        folder = Path(data_root()) / "logs"
        folder.mkdir(parents=True, exist_ok=True)
    except Exception:
        logging.getLogger(__name__).warning("file logging disabled", exc_info=True)
        return
    root = logging.getLogger()
    if any(getattr(item, "_cinepick_file", None) == name for item in root.handlers):
        return
    handler = RotatingFileHandler(
        folder / f"{name}.log",
        maxBytes=5_000_000,
        backupCount=3,
        encoding="utf-8",
    )
    handler._cinepick_file = name  # type: ignore[attr-defined]
    handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    )
    handler.addFilter(RedactSecretsFilter())
    root.addHandler(handler)
