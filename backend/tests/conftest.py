from __future__ import annotations

import json
import os
import tempfile

_TMP = tempfile.mkdtemp(prefix="cinepick-tests-")
os.environ["MOCK_MODE"] = "true"
os.environ["DATABASE_URL"] = f"sqlite:///{_TMP}/test.db"
os.environ["PROWLARR_JITTER_MS"] = "0"
os.environ["HTTP_MAX_RETRIES"] = "0"
os.environ["ENABLE_WORKER"] = "false"
# в тестах TestClient не с loopback: разрешаем анонимно, security-тесты
# включают fail-closed через monkeypatch
os.environ["WEB_ALLOW_ANONYMOUS"] = "true"
# реальный .env может содержать пароль — в тестах он не нужен
os.environ["WEB_AUTH_PASSWORD"] = ""
os.environ["WEBHOOK_TOKEN"] = "test-token"
os.environ["TORZNAB_INDEXERS"] = json.dumps([{'slug': 'tv-main', 'indexer_id': 1, 'media': 'tv', 'profile': 'tv_ru', 'channel_title': 'CinePick · TV', 'prowlarr_name': 'Tracker A', 'priority': 10}, {'slug': 'movies-main', 'indexer_id': 1, 'media': 'movie', 'profile': 'movie_title', 'channel_title': 'CinePick · Movies', 'prowlarr_name': 'Tracker A', 'priority': 10}, {'slug': 'movies-q', 'indexer_id': 2, 'media': 'movie', 'profile': 'movie_q_only', 'channel_title': 'CinePick · Movies Q', 'prowlarr_name': 'Tracker B'}, {'slug': 'tv-bilingual', 'indexer_id': 3, 'media': 'tv', 'profile': 'tv_bilingual', 'channel_title': 'CinePick · TV Bilingual', 'prowlarr_name': 'Tracker C'}])
os.environ["TORZNAB_WATCH_SLUG"] = "tv-main"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.cache import cache  # noqa: E402
from app.circuit import reset_breakers  # noqa: E402
from app.db import Base, SessionLocal, engine, run_migrations  # noqa: E402
from app.main import app as fastapi_app  # noqa: E402
from app.metrics import metrics  # noqa: E402


def _build_schema() -> None:
    """Схема строится миграциями — так же, как в рабочем окружении."""
    Base.metadata.drop_all(bind=engine)
    with engine.begin() as connection:
        connection.exec_driver_sql("DROP TABLE IF EXISTS alembic_version")
    run_migrations()
    # старые соединения могли держать снимок схемы до миграций
    engine.dispose()


@pytest.fixture(autouse=True)
def reset_state():
    from app.runtime_settings import reset_runtime_overrides

    from app.services.base import reset_memo
    from app.services.net_guard import reset_dns_cache

    reset_runtime_overrides()
    reset_memo()
    reset_dns_cache()
    _build_schema()
    metrics.reset()
    reset_breakers()
    cache._locks.clear()
    yield
    reset_runtime_overrides()
    Base.metadata.drop_all(bind=engine)


@pytest.fixture
def client():
    with TestClient(fastapi_app) as test_client:
        yield test_client


@pytest.fixture
def db():
    with SessionLocal() as session:
        yield session
