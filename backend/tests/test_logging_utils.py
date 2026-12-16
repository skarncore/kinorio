from __future__ import annotations

import logging

from app.logging_utils import RedactSecretsFilter, redact


def test_redact_query_secrets():
    text = "GET https://api.example/3/x?api_key=secret123&language=ru token=abc password=pw"
    cleaned = redact(text)

    assert "secret123" not in cleaned
    assert "abc" not in cleaned
    assert "pw" not in cleaned
    assert "language=ru" in cleaned


def test_filter_redacts_message_and_args():
    record = logging.LogRecord(
        name="httpx",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="HTTP Request: %s",
        args=("https://example/api?access_token=supersecret&x=1",),
        exc_info=None,
    )

    RedactSecretsFilter().filter(record)

    assert "supersecret" not in record.args[0]
    assert "access_token=***" in record.args[0]
