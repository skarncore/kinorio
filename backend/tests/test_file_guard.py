from __future__ import annotations

from app.services import file_guard


PROFILE_1080 = {"items": [{"quality": {"name": "Bluray-1080p"}, "allowed": True}]}
PROFILE_4K = {
    "items": [
        {"quality": {"name": "Bluray-1080p"}, "allowed": True},
        {"quality": {"name": "Bluray-2160p"}, "allowed": True},
    ]
}


class FakeRadarr:
    enabled = True

    def __init__(self, movies: list[dict], profile: dict) -> None:
        self._movies = movies
        self.profile = profile
        self.deleted: list[int] = []
        self.blocklisted: list[int] = []

    def movies(self):
        return self._movies

    def quality_profile(self, _profile_id: int) -> dict:
        return self.profile

    def grabbed_history(self, _movie_id: int) -> dict:
        return {"id": 99, "eventType": "grabbed"}

    def mark_history_failed(self, history_id: int) -> None:
        self.blocklisted.append(history_id)

    def delete_movie_file(self, file_id: int) -> None:
        self.deleted.append(file_id)

    def search_movie(self, _movie_id: int) -> None:  # pragma: no cover
        raise AssertionError("должен использоваться подбор релиза, а не широкий поиск")


class _Request:
    def __init__(self, status: str = "upgrading") -> None:
        self.status = status


def _request(status: str = "upgrading") -> _Request:
    return _Request(status)


def _movie(quality: str, *, tmdb_id: int = 120, file_id: int = 5) -> dict:
    return {
        "id": 262,
        "tmdbId": tmdb_id,
        "title": "Фильм",
        "hasFile": True,
        "qualityProfileId": 8,
        "movieFile": {
            "id": file_id,
            "quality": {"quality": {"name": quality}},
        },
    }


def setup_function(_func):
    from app.cache import cache

    cache.invalidate_service("file-guard")


def test_removes_fake_sd_file_below_profile(monkeypatch):
    client = FakeRadarr([_movie("Bluray-480p")], PROFILE_1080)
    monkeypatch.setattr(file_guard, "_open_requests", lambda: {120: _request()})
    monkeypatch.setattr(file_guard, "_recover", lambda *a, **k: None)
    monkeypatch.setattr(file_guard.notify, "send", lambda *a, **k: None)

    assert file_guard.run(arr=client) == 1
    assert client.deleted == [5]
    assert client.blocklisted == [99]


def test_keeps_allowed_1080p_file_for_4k_profile(monkeypatch):
    client = FakeRadarr([_movie("Bluray-1080p")], PROFILE_4K)
    monkeypatch.setattr(file_guard, "_open_requests", lambda: {120: _request()})
    monkeypatch.setattr(file_guard, "_recover", lambda *a, **k: None)

    assert file_guard.run(arr=client) == 0
    assert client.deleted == []


def test_ignores_available_request_before_status_refresh(monkeypatch):
    client = FakeRadarr([_movie("Bluray-480p")], PROFILE_1080)
    monkeypatch.setattr(file_guard, "_open_requests", lambda: {120: _request("available")})
    monkeypatch.setattr(file_guard, "_recover", lambda *a, **k: None)

    assert file_guard.run(arr=client) == 0
    assert client.deleted == []


def test_ignores_movie_without_open_request(monkeypatch):
    client = FakeRadarr([_movie("Bluray-480p")], PROFILE_1080)
    monkeypatch.setattr(file_guard, "_open_requests", lambda: {})
    monkeypatch.setattr(file_guard, "_recover", lambda *a, **k: None)

    assert file_guard.run(arr=client) == 0
    assert client.deleted == []


def test_does_not_delete_same_movie_twice(monkeypatch):
    client = FakeRadarr([_movie("Bluray-480p")], PROFILE_1080)
    monkeypatch.setattr(file_guard, "_open_requests", lambda: {120: _request()})
    monkeypatch.setattr(file_guard, "_recover", lambda *a, **k: None)
    monkeypatch.setattr(file_guard.notify, "send", lambda *a, **k: None)

    assert file_guard.run(arr=client) == 1
    assert file_guard.run(arr=client) == 0
    assert client.deleted == [5]
