from __future__ import annotations

from app.models import MediaRequest, PackDownload, Title
from app.services import auto_search, packs

GIB = 1024**3


class FakeSettings:
    is_mock = False
    auto_search_cooldown_hours = 6
    auto_search_min_interval_seconds = 0


class FakeTorrent:
    enabled = True

    def __init__(self, files: list[dict]) -> None:
        self.files_list = files
        self.map: dict[str, dict] = {}
        self.removed: list[tuple[str, bool]] = []
        self.started: list[str] = []
        self.priorities: list[tuple[str, list[int]]] = []

    def torrents(self) -> dict[str, dict]:
        return dict(self.map)

    def add(self, url: str, *, paused: bool = True, category: str | None = None) -> str:
        self.map["abc"] = {
            "hash": "abc",
            "name": "Шрек (Гоблин) 5.1 AC3",
            "progress": 0.0,
            "state": "pausedDL",
        }
        return "abc"

    def files(self, _hash: str) -> list[dict]:
        return self.files_list

    def set_file_priorities(self, hash_: str, indices: list[int]) -> None:
        self.priorities.append((hash_, indices))

    def start(self, hash_: str) -> None:
        self.started.append(hash_)

    def remove(self, hash_: str, *, delete_files: bool = False) -> None:
        self.removed.append((hash_, delete_files))
        self.map.pop(hash_, None)


class FakeRadarr:
    enabled = True

    def __init__(self) -> None:
        self.searches: list[int] = []
        self.monitored: list[tuple[int, bool]] = []

    def movie_info(self, _tmdb_id: int) -> dict:
        return {"id": 7, "hasFile": False}

    def queue(self) -> list[dict]:
        return []

    def search_movie(self, movie_id: int) -> None:
        self.searches.append(movie_id)

    def set_monitored(self, movie_id: int, monitored: bool) -> dict:
        self.monitored.append((movie_id, monitored))
        return {}


def _release(title: str) -> dict:
    return {
        "title": title,
        "download_url": "http://prowlarr/1",
        "size": 400 * 1024**2,
        "seeders": 2,
        "indexer": "NoNaMe",
        "audio_language": "ru",
    }


def test_single_candidate_accepts_non_pack():
    raw = _release("Шрек (Гоблин) 5.1 AC3")
    assert packs.candidate_from_release(raw, single=True) is not None
    assert packs.candidate_from_release(raw) is None


def test_manual_candidates_require_russian_audio():
    marked = _release("Шрек (Гоблин) 5.1 AC3")
    unmarked = {**marked, "audio_language": None}
    assert len(auto_search._manual_candidates([marked], "1080p")) == 1
    assert auto_search._manual_candidates([unmarked], "1080p") == []


def test_pick_file_single_ignores_missing_year():
    title = Title(tmdb_id=808, media_type="movie", title="Шрек", year=2001)
    files = [
        {"name": "Шрек (Гоблин) 5.1 AC3.ac3", "index": 0, "size": 400},
        {"name": "Шрек.mkv", "index": 1, "size": 1500},
    ]
    assert packs.pick_file(files, title, single=True) == (1, "Шрек.mkv")


def test_pick_file_single_rejects_audio_only():
    title = Title(tmdb_id=808, media_type="movie", title="Шрек", year=2001)
    files = [{"name": "Шрек (Гоблин) 5.1 AC3.ac3", "index": 0, "size": 400}]
    assert packs.pick_file(files, title, single=True) is None


def test_start_manual_audio_only_removes_torrent(db):
    title = Title(tmdb_id=808, media_type="movie", title="Шрек", year=2001)
    db.add(title)
    db.commit()
    db.refresh(title)
    request = MediaRequest(
        title_id=title.id, target="radarr", quality="1080p", status="searching"
    )
    db.add(request)
    db.commit()
    db.refresh(request)

    client = FakeTorrent([{"name": "Шрек (Гоблин) 5.1 AC3.ac3", "index": 0, "size": 400}])

    started = packs.start(
        db,
        request,
        title,
        [packs.candidate_from_release(_release("Шрек (Гоблин) 5.1 AC3"), single=True)],
        client=client,
        single=True,
        kind="manual",
    )

    assert started is False
    assert client.removed == [("abc", True)]
    assert client.started == []
    row = db.query(PackDownload).one()
    assert row.kind == "manual"
    assert row.status == "failed"


def test_auto_search_sends_unknown_release_to_manual_check(db, monkeypatch):
    title = Title(tmdb_id=808, media_type="movie", title="Шрек", year=2001)
    db.add(title)
    db.commit()
    db.refresh(title)
    request = MediaRequest(
        title_id=title.id, target="radarr", quality="1080p", status="searching"
    )
    db.add(request)
    db.commit()
    db.refresh(request)

    client = FakeRadarr()
    calls: list[dict] = []

    def fake_consider(request_id, **kwargs):
        calls.append({"request_id": request_id, **kwargs})
        return True

    monkeypatch.setattr(auto_search, "get_settings", lambda: FakeSettings())
    monkeypatch.setattr(auto_search, "radarr", lambda: client)
    monkeypatch.setattr(auto_search.packs, "consider_request", fake_consider)

    started = auto_search._consider_movie(
        db,
        request,
        title,
        "Шрек (Гоблин) 5.1 AC3",
        [_release("Шрек (Гоблин) 5.1 AC3")],
        FakeSettings(),
    )

    assert started is True
    assert calls and calls[0]["single"] is True
    assert client.searches == []


def test_auto_search_keeps_known_quality_on_radarr(db, monkeypatch):
    title = Title(tmdb_id=808, media_type="movie", title="Шрек", year=2001)
    db.add(title)
    db.commit()
    db.refresh(title)
    request = MediaRequest(
        title_id=title.id, target="radarr", quality="1080p", status="searching"
    )
    db.add(request)
    db.commit()
    db.refresh(request)

    client = FakeRadarr()
    monkeypatch.setattr(auto_search, "get_settings", lambda: FakeSettings())
    monkeypatch.setattr(auto_search, "radarr", lambda: client)
    monkeypatch.setattr(auto_search, "_take_slot", lambda _interval: True)
    # захват идёт в фоне; в тесте ждём его синхронно
    monkeypatch.setattr(auto_search, "INLINE_GRAB", True)

    started = auto_search._consider_movie(
        db,
        request,
        title,
        "Шрек (2001) BDRip 1080p",
        [_release("Шрек (2001) BDRip 1080p")],
        FakeSettings(),
    )

    assert started is True
    assert client.searches == [7]
