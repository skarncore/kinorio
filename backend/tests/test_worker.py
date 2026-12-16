from __future__ import annotations

from app import runtime_settings, worker


def test_worker_applies_runtime_settings(monkeypatch):
    """Настройки из интерфейса живут в БД — воркер обязан их подхватить."""
    applied: list[dict] = []
    monkeypatch.setattr(
        runtime_settings, "load_overrides", lambda: applied.append({}) or {}
    )

    worker._load_runtime_settings()

    assert applied == [{}]


def test_worker_survives_settings_failure(monkeypatch):
    def boom() -> dict:
        raise RuntimeError("database is locked")

    monkeypatch.setattr(runtime_settings, "load_overrides", boom)

    # недоступная база настроек не должна ронять запуск воркера
    worker._load_runtime_settings()


def test_start_worker_loads_settings_before_scheduling(monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(
        worker, "_load_runtime_settings", lambda: calls.append("settings")
    )

    class FakeScheduler:
        def __init__(self, *_args, **_kwargs) -> None:
            calls.append("scheduler")

        def add_job(self, *_args, **_kwargs) -> None:
            pass

        def start(self) -> None:
            calls.append("start")

    from apscheduler.schedulers import background

    monkeypatch.setattr(background, "BackgroundScheduler", FakeScheduler)

    worker.start_worker()

    assert calls[0] == "settings"
    assert "start" in calls


def test_downloads_sync_calls_history(monkeypatch):
    """Уведомления по фильмам не должны зависеть от открытой страницы."""
    from app.services import downloads

    calls: list[list] = []
    monkeypatch.setattr(downloads, "active", lambda: ["item"])
    monkeypatch.setattr(
        downloads, "sync_history", lambda _db, items: calls.append(items)
    )

    worker.downloads_sync()

    assert calls == [["item"]]


def test_downloads_sync_survives_upstream_failure(monkeypatch):
    from app.services import downloads

    def boom():
        raise RuntimeError("radarr is down")

    monkeypatch.setattr(downloads, "active", boom)

    worker.downloads_sync()  # не должно бросить исключение


def test_start_worker_schedules_downloads_sync(monkeypatch):
    jobs: list[str] = []

    class FakeScheduler:
        def __init__(self, *_args, **_kwargs) -> None:
            pass

        def add_job(self, _func, *_args, **kwargs) -> None:
            jobs.append(str(kwargs.get("id")))

        def start(self) -> None:
            pass

    from apscheduler.schedulers import background

    monkeypatch.setattr(background, "BackgroundScheduler", FakeScheduler)
    monkeypatch.setattr(worker, "_load_runtime_settings", lambda: None)

    worker.start_worker()

    assert "downloads_sync" in jobs
