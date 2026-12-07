from __future__ import annotations

import logging
import re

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
