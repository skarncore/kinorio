from __future__ import annotations

from app.http import UpstreamError


class FakeQbittorrent:
    enabled = True

    def __init__(self, *, fail_first: bool = False, fail_always: bool = False) -> None:
        self.fail_first = fail_first
        self.fail_always = fail_always
        self.calls = 0

    def limits(self) -> dict:
        self.calls += 1
        if self.fail_always or (self.fail_first and self.calls == 1):
            raise UpstreamError("qbittorrent", "403 Forbidden", status=403)
        return {"download": 100, "upload": 50}


class FakeSonarr:
    enabled = True

    def episodes(self, _series_id: int) -> list[dict]:
        return [{"id": 5}, {"id": 6}]

    def episode(self, episode_id: int) -> dict | None:
        if episode_id == 5:
            return {"seasonNumber": 1, "episodeNumber": 2}
        return None


def test_qbittorrent_relogin_after_403(monkeypatch):
    from app.services import service_checks

    fake = FakeQbittorrent(fail_first=True)
    monkeypatch.setattr(service_checks, "qbittorrent", lambda: fake)

    result = service_checks._qbittorrent()

    assert result["ok"] is True
    assert "SID" in result["message"]
    assert fake.calls == 2


def test_qbittorrent_reports_failure(monkeypatch):
    from app.services import service_checks

    fake = FakeQbittorrent(fail_always=True)
    monkeypatch.setattr(service_checks, "qbittorrent", lambda: fake)

    result = service_checks._qbittorrent()

    assert result["ok"] is False
    assert "403" in result["message"]


def test_sonarr_episode_endpoint(monkeypatch):
    from app.services import service_checks

    monkeypatch.setattr(service_checks, "sonarr", lambda: FakeSonarr())
    monkeypatch.setattr(service_checks, "_sample_series_id", lambda: 1)

    result = service_checks._sonarr_episode()

    assert result["ok"] is True
    assert result["episode"] == "S01E02"


def test_sonarr_episode_reports_empty(monkeypatch):
    from app.services import service_checks

    class EmptySonarr(FakeSonarr):
        def episode(self, _episode_id: int) -> None:
            return None

    monkeypatch.setattr(service_checks, "sonarr", lambda: EmptySonarr())
    monkeypatch.setattr(service_checks, "_sample_series_id", lambda: 1)

    result = service_checks._sonarr_episode()

    assert result["ok"] is False
    assert "episode/5" in result["message"]


def test_run_stores_result_in_cache(monkeypatch):
    from app.services import service_checks

    class FakeSettings:
        is_mock = False

    monkeypatch.setattr(service_checks, "get_settings", lambda: FakeSettings())
    monkeypatch.setattr(service_checks, "_qbittorrent", lambda: {"ok": True})
    monkeypatch.setattr(service_checks, "_sonarr_episode", lambda: {"ok": True})

    result = service_checks.run()

    assert result["qbittorrent"]["ok"] is True
    assert result["sonarr_episode"]["ok"] is True
    assert result["checked_at"]
    assert service_checks.latest()["qbittorrent"]["ok"] is True


def test_system_checks_endpoint(client, monkeypatch):
    from app.services import service_checks

    monkeypatch.setattr(
        service_checks, "get", lambda force=False: {"forced": force, "ok": True}
    )

    assert client.get("/api/system/checks").json() == {"forced": False, "ok": True}
    assert client.post("/api/system/checks/run").json() == {"forced": True, "ok": True}
