from __future__ import annotations

from app.services import queue_guard


PROFILE_1080 = {"items": [{"quality": {"name": "Bluray-1080p"}, "allowed": True}]}
PROFILE_4K = {
    "items": [
        {"quality": {"name": "Bluray-1080p"}, "allowed": True},
        {"quality": {"name": "Bluray-2160p"}, "allowed": True},
    ]
}
PROFILE_4K_ONLY = {"items": [{"quality": {"name": "Bluray-2160p"}, "allowed": True}]}


class FakeRadarr:
    enabled = True

    def __init__(self, queue: list[dict], profile: dict) -> None:
        self.records = queue
        self.profile = profile
        self.removed: list[tuple[int, bool]] = []
        self.searched: list[int] = []

    def queue(self):
        return self.records

    def quality_profile(self, _profile_id: int) -> dict:
        return self.profile

    def remove_queue(self, record_id: int, *, blocklist: bool = True) -> None:
        self.removed.append((record_id, blocklist))

    def search_movie(self, movie_id: int) -> None:  # pragma: no cover
        self.searched.append(movie_id)


def _record(
    quality: str,
    *,
    movie_id: int = 7,
    status: str = "downloading",
    rec_id: int = 1,
    size: int = 0,
):
    return {
        "id": rec_id,
        "status": status,
        "title": "Some.Release.2160p",
        "size": size,
        "quality": {"quality": {"name": quality}},
        "movieId": movie_id,
        "movie": {
            "id": movie_id,
            "title": "Фильм",
            "qualityProfileId": 7,
            "tmdbId": 120,
        },
    }


def setup_function(_func):
    from app.cache import cache

    cache.invalidate_service("queue-guard")


def test_removes_sd_download_for_1080p_profile(monkeypatch):
    client = FakeRadarr([_record("Bluray-480p")], PROFILE_1080)
    monkeypatch.setattr(queue_guard, "_recover", lambda *a, **k: None)

    assert queue_guard.run(arr=client) == 1
    assert client.removed == [(1, True)]


def test_removes_remux_when_profile_disallows_it(monkeypatch):
    client = FakeRadarr([_record("Remux-2160p")], PROFILE_4K)
    monkeypatch.setattr(queue_guard, "_recover", lambda *a, **k: None)

    assert queue_guard.run(arr=client) == 1
    assert client.removed == [(1, True)]


def test_keeps_allowed_quality(monkeypatch):
    client = FakeRadarr([_record("Bluray-1080p")], PROFILE_1080)
    monkeypatch.setattr(queue_guard, "_recover", lambda *a, **k: None)

    assert queue_guard.run(arr=client) == 0
    assert client.removed == []


def test_ignores_completed_records(monkeypatch):
    client = FakeRadarr([_record("Bluray-480p", status="completed")], PROFILE_1080)
    monkeypatch.setattr(queue_guard, "_recover", lambda *a, **k: None)

    assert queue_guard.run(arr=client) == 0


def test_does_not_repeat_within_hour(monkeypatch):
    client = FakeRadarr([_record("Bluray-480p")], PROFILE_1080)
    monkeypatch.setattr(queue_guard, "_recover", lambda *a, **k: None)

    assert queue_guard.run(arr=client) == 1
    assert queue_guard.run(arr=client) == 0
    assert client.removed == [(1, True)]


def test_min_resolution_from_profile():
    assert queue_guard._min_resolution({"Bluray-1080p", "Bluray-2160p"}) == 1080
    assert queue_guard._min_resolution({"Bluray-2160p"}) == 2160
    assert queue_guard._min_resolution(set()) == 1080


def test_keeps_huge_file_with_guessed_720p(monkeypatch):
    """У раздачи без тегов Radarr ставит 720p — 11.7 ГБ под 720p не бывает."""
    client = FakeRadarr(
        [_record("WEBDL-720p", size=int(11.7 * 2**30))], PROFILE_1080
    )
    monkeypatch.setattr(queue_guard, "_runtime", lambda _tmdb_id: 0)
    monkeypatch.setattr(queue_guard, "_recover", lambda *a, **k: None)

    assert queue_guard.run(arr=client) == 0
    assert client.removed == []


def test_removes_small_sd_by_size(monkeypatch):
    """Настоящий 480p на 1.4 ГБ размеру соответствует — снимаем."""
    client = FakeRadarr([_record("Bluray-480p", size=int(1.4 * 2**30))], PROFILE_1080)
    monkeypatch.setattr(queue_guard, "_recover", lambda *a, **k: None)

    assert queue_guard.run(arr=client) == 1
    assert client.removed == [(1, True)]


def test_runtime_decides_plausibility(monkeypatch):
    monkeypatch.setattr(queue_guard, "_runtime", lambda _tmdb_id: 120)
    monkeypatch.setattr(queue_guard, "_recover", lambda *a, **k: None)

    normal = FakeRadarr([_record("WEBDL-720p", size=int(3 * 2**30))], PROFILE_1080)
    assert queue_guard.run(arr=normal) == 1
    assert normal.removed == [(1, True)]

    queue_guard.cache.invalidate_service("queue-guard")
    huge = FakeRadarr([_record("WEBDL-720p", size=int(8 * 2**30))], PROFILE_1080)
    assert queue_guard.run(arr=huge) == 0
    assert huge.removed == []


def test_remux_still_removed_when_size_fits(monkeypatch):
    """Remux вне профиля снимаем: разрешение совпадает с минимумом профиля."""
    monkeypatch.setattr(queue_guard, "_runtime", lambda _tmdb_id: 152)
    monkeypatch.setattr(queue_guard, "_recover", lambda *a, **k: None)
    client = FakeRadarr([_record("Remux-2160p", size=int(57 * 2**30))], PROFILE_4K)

    assert queue_guard.run(arr=client) == 1
    assert client.removed == [(1, True)]


def test_removes_1080p_when_profile_is_4k_only(monkeypatch):
    """1080p под 4K-профилем — не угаданное качество, снимаем даже крупный файл."""
    monkeypatch.setattr(queue_guard, "_runtime", lambda _tmdb_id: 120)
    monkeypatch.setattr(queue_guard, "_recover", lambda *a, **k: None)
    client = FakeRadarr([_record("Bluray-1080p", size=int(20 * 2**30))], PROFILE_4K_ONLY)

    assert queue_guard.run(arr=client) == 1
    assert client.removed == [(1, True)]
