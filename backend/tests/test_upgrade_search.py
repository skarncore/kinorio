from __future__ import annotations

from datetime import date

from app.models import MediaRequest, Title

GIB = 1024**3


class FakeSettings:
    is_mock = False
    auto_search_enabled = True


class FakeRadarr:
    enabled = True

    def __init__(self, *, has_file: bool = True, releases=None, queue=None) -> None:
        self.has_file = has_file
        self.releases = list(releases or [])
        self.queue_records = list(queue or [])
        self.searched: list[int] = []
        self.grabbed: list[str] = []
        self.monitored: list[tuple[list[int], bool]] = []
        self.files_checked: list[int] = []

    def movie_info(self, tmdb_id: int) -> dict | None:
        self.files_checked.append(tmdb_id)
        return {"id": tmdb_id + 1000, "hasFile": self.has_file, "monitored": True}

    def queue(self) -> list[dict]:
        return self.queue_records

    def search_releases(self, _movie_id: int) -> list[dict]:
        return list(self.releases)

    def grab_release(self, guid: str, _indexer_id: int, _movie_id: int = 0) -> None:
        self.grabbed.append(guid)

    def search_movie(self, movie_id: int) -> None:
        self.searched.append(movie_id)

    def set_monitored(self, movie_ids: list[int], monitored: bool = True) -> None:
        self.monitored.append((list(movie_ids), monitored))


def _seed(db, tmdb_id: int, *, status: str = "upgrading", quality: str = "4k") -> None:
    title = Title(
        tmdb_id=tmdb_id,
        media_type="movie",
        title=f"Фильм {tmdb_id}",
        original_language="en",
        year=2010,
    )
    db.add(title)
    db.flush()
    db.add(
        MediaRequest(
            title_id=title.id,
            target="radarr",
            quality=quality,
            status=status,
        )
    )
    db.commit()


def _seed_series(db, tmdb_id: int, sonarr_id: int, *, quality: str = "1080p") -> None:
    from app.config import get_settings
    from app.models import SeriesFollow, User

    user_id = get_settings().default_user_id
    if db.get(User, user_id) is None:
        db.add(User(id=user_id, name="Test"))
        db.commit()
    db.add(
        SeriesFollow(
            user_id=user_id,
            tmdb_id=tmdb_id,
            sonarr_id=sonarr_id,
            title=f"Сериал {tmdb_id}",
            quality=quality,
            follow=True,
            seasons_json=[{"season": 1, "state": "selected"}],
        )
    )
    db.commit()


def _release(**overrides) -> dict:
    base = {
        "guid": "rel-4k",
        "indexerId": 1,
        "title": "Фильм 2010 2160p DVO",
        "downloadAllowed": True,
        "seeders": 12,
        "rejected": False,
        "customFormatScore": 100,
        "qualityWeight": 2301,
        "size": 20 * GIB,
        "quality": {"quality": {"resolution": 2160, "name": "Bluray-2160p"}},
    }
    base.update(overrides)
    return base


def _setup(monkeypatch, client: FakeRadarr):
    from app.services import upgrade_search

    monkeypatch.setattr(upgrade_search, "get_settings", lambda: FakeSettings())
    monkeypatch.setattr(upgrade_search, "radarr", lambda: client)
    return upgrade_search


def test_searches_only_upgrading_requests(db, monkeypatch):
    for tmdb_id, status in (
        (101, "upgrading"),
        (102, "upgrading"),
        (103, "available"),
        (104, "searching"),
    ):
        _seed(db, tmdb_id, status=status)
    client = FakeRadarr()
    module = _setup(monkeypatch, client)

    assert module.run(pause=0) == 2
    assert client.files_checked == [101, 102]
    # релизов нет — широкий поиск Radarr не запускаем: выдача уже получена,
    # второй запрос в индексаторы только удвоил бы нагрузку
    assert client.searched == []
    assert client.grabbed == []


def test_grabs_four_k_release_of_the_same_movie(db, monkeypatch):
    _seed(db, 201)
    client = FakeRadarr(releases=[_release()])
    module = _setup(monkeypatch, client)

    assert module.run(pause=0) == 1
    assert client.grabbed == ["rel-4k"]
    assert client.searched == []


def test_skips_movies_already_downloading(db, monkeypatch):
    _seed(db, 301)
    client = FakeRadarr(queue=[{"movieId": 1301}])
    module = _setup(monkeypatch, client)

    assert module.run(pause=0) == 0
    assert client.searched == []
    assert client.grabbed == []


def test_limit_and_daily_cache(db, monkeypatch):
    for index in range(25):
        _seed(db, 400 + index)
    client = FakeRadarr()
    module = _setup(monkeypatch, client)

    assert module.run(pause=0) == module.MAX_PER_PASS
    assert len(client.files_checked) == module.MAX_PER_PASS
    # в тот же день добираем оставшиеся, но уже проверенные не повторяем
    assert module.run(pause=0) == 5
    assert len(client.files_checked) == 25
    # третий проход в тот же день ничего не ищет: кеш на сутки
    assert module.run(pause=0) == 0
    assert len(client.files_checked) == 25


def test_rotation_moves_start_of_pass(db, monkeypatch):
    for index in range(25):
        _seed(db, 500 + index)
    client = FakeRadarr()
    module = _setup(monkeypatch, client)

    first = module._offset(25, module.MAX_PER_PASS, date(2026, 12, 1))
    second = module._offset(25, module.MAX_PER_PASS, date(2026, 12, 2))
    assert first != second
    assert 0 <= first < 25 and 0 <= second < 25
    # когда фильмов меньше лимита, начинаем с первого
    assert module._offset(5, module.MAX_PER_PASS, date(2026, 12, 1)) == 0


def test_ignores_requests_without_file(db, monkeypatch):
    _seed(db, 601)
    client = FakeRadarr(has_file=False)
    module = _setup(monkeypatch, client)

    assert module.run(pause=0) == 0
    assert client.searched == []


def test_disabled_auto_search_stops_pass(db, monkeypatch):
    _seed(db, 701)
    client = FakeRadarr()
    module = _setup(monkeypatch, client)

    class Off(FakeSettings):
        auto_search_enabled = False

    monkeypatch.setattr(module, "get_settings", lambda: Off())
    assert module.run(pause=0) == 0
    assert client.files_checked == []


class FakeSonarr:
    enabled = True

    def __init__(self, *, episode_count: int = 3, monitored: bool = False) -> None:
        self.episode_count = episode_count
        self.monitored = monitored
        self.updated: list[dict] = []
        self.monitor_calls: list[tuple[list[int], bool]] = []
        self.searched: list[list[int]] = []
        self.queue_records: list[dict] = []

    def series_detail(self, series_id: int) -> dict:
        return {
            "id": series_id,
            "qualityProfileId": 1,
            "monitored": True,
            "seasons": [{"seasonNumber": 1, "monitored": True}],
        }

    def update_series(self, series: dict) -> dict:
        self.updated.append(dict(series))
        return series

    def queue(self) -> list[dict]:
        return list(self.queue_records)

    def episodes(self, series_id: int) -> list[dict]:
        return [
            {
                "id": 100 + index,
                "seriesId": series_id,
                "seasonNumber": 1,
                "episodeNumber": index + 1,
                "hasFile": True,
                "monitored": self.monitored,
            }
            for index in range(self.episode_count)
        ]

    def monitor_episodes(self, episode_ids: list[int], monitored: bool = True) -> None:
        self.monitor_calls.append((list(episode_ids), monitored))

    def search_episodes(self, episode_ids: list[int]) -> None:
        self.searched.append(list(episode_ids))


def _setup_series(monkeypatch, sonarr_client: FakeSonarr, quality: str = "720p"):
    from app.services import upgrade_search

    class FakeJellyfin:
        def library(self) -> dict:
            return {9001: {"quality": quality}}

    monkeypatch.setattr(upgrade_search, "get_settings", lambda: FakeSettings())
    monkeypatch.setattr(upgrade_search, "jellyfin", lambda: FakeJellyfin())
    return upgrade_search


def test_series_upgrade_monitors_downloaded_episodes_and_searches(db, monkeypatch):
    _seed_series(db, 9001, 7001)
    client = FakeSonarr(monitored=False)
    module = _setup_series(monkeypatch, client)

    assert module._run_series(client=client, pause=0) == 1
    assert client.monitor_calls == [([100, 101, 102], True)]
    assert client.searched == [[100, 101, 102]]


def test_series_upgrade_skips_episodes_already_monitored(db, monkeypatch):
    _seed_series(db, 9001, 7002)
    client = FakeSonarr(monitored=True)
    module = _setup_series(monkeypatch, client)

    assert module._run_series(client=client, pause=0) == 1
    assert client.monitor_calls == []
    assert client.searched == [[100, 101, 102]]


def test_series_upgrade_skips_when_library_already_matches(db, monkeypatch):
    _seed_series(db, 9001, 7003)
    client = FakeSonarr()
    module = _setup_series(monkeypatch, client, quality="1080p")

    assert module._run_series(client=client, pause=0) == 0
    assert client.searched == []


def test_series_upgrade_skips_series_already_in_queue(db, monkeypatch):
    _seed_series(db, 9001, 7004)
    client = FakeSonarr()
    client.queue_records = [{"seriesId": 7004}]
    module = _setup_series(monkeypatch, client)

    assert module._run_series(client=client, pause=0) == 0
    assert client.searched == []


def test_series_upgrade_limit_and_daily_cache(db, monkeypatch):
    for index in range(12):
        _seed_series(db, 9100 + index, 7100 + index)
    module = _setup_series(monkeypatch, FakeSonarr())

    class FakeJellyfin:
        def library(self) -> dict:
            return {9100 + index: {"quality": "720p"} for index in range(12)}

    monkeypatch.setattr(module, "jellyfin", lambda: FakeJellyfin())
    calls: list[int] = []

    def one(client, target):
        calls.append(target["sonarr_id"])
        return module.SEARCHED

    monkeypatch.setattr(module, "_search_series", one)

    assert module._run_series(client=FakeSonarr(), pause=0) == module.MAX_SERIES_PER_PASS
    assert len(calls) == module.MAX_SERIES_PER_PASS
    # в тот же день добираем оставшиеся; кеш на сутки не даёт повторить
    assert module._run_series(client=FakeSonarr(), pause=0) == 2
    assert module._run_series(client=FakeSonarr(), pause=0) == 0
    assert len(calls) == 12


def test_series_upgrade_includes_upgrading_media_request(db, monkeypatch):
    title = Title(tmdb_id=9002, media_type="tv", title="Сериал по заявке")
    db.add(title)
    db.flush()
    db.add(
        MediaRequest(
            title_id=title.id,
            target="sonarr",
            external_id="7005",
            quality="1080p",
            status="upgrading",
        )
    )
    db.commit()
    module = _setup_series(monkeypatch, FakeSonarr(), quality="720p")

    class FakeJellyfin:
        def library(self) -> dict:
            return {9002: {"quality": "720p"}}

    monkeypatch.setattr(module, "jellyfin", lambda: FakeJellyfin())
    targets = module._series_targets()
    assert [item["sonarr_id"] for item in targets] == [7005]
    assert targets[0]["library_quality"] == "720p"
