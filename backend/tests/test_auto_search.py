from __future__ import annotations

from datetime import timedelta

from app.models import Event, MediaRequest, Title
from app.utils import utcnow

GIB = 1024**3


class FakeSettings:
    is_mock = False
    auto_search_enabled = True
    auto_search_cooldown_hours = 6
    auto_search_min_interval_seconds = 0
    default_user_id = "u1"


class FakeRadarr:
    enabled = True

    def __init__(self, info: dict | None = None, queue: list[dict] | None = None) -> None:
        self.info = info if info is not None else {"id": 7, "hasFile": False}
        self.queue_records = list(queue or [])
        self.searched: list[int] = []
        self.grabbed: list[tuple[str, int]] = []
        self.grab_movies: list[int] = []
        self.monitored: list[tuple[list[int], bool]] = []

    def movie_info(self, _tmdb_id: int) -> dict | None:
        return self.info

    def queue(self) -> list[dict]:
        return self.queue_records

    releases: list[dict] = []

    def search_movie(self, movie_id: int) -> None:
        self.searched.append(movie_id)

    def search_releases(self, movie_id: int) -> list[dict]:
        return list(self.releases)

    def grab_release(self, guid: str, indexer_id: int, movie_id: int = 0) -> None:
        self.grabbed.append((guid, indexer_id))
        self.grab_movies.append(movie_id)

    def set_monitored(self, movie_ids: list[int], monitored: bool = True) -> None:
        self.monitored.append((list(movie_ids), monitored))


class FakeSonarr:
    enabled = True

    def __init__(self, state: str = "requested", queue: list[dict] | None = None) -> None:
        self.state = state
        self.queue_records = list(queue or [])
        self.seasons: list[tuple[int, int]] = []
        self.series: list[int] = []

    def status(self, _series_id: int) -> str:
        return self.state

    def queue(self) -> list[dict]:
        return self.queue_records

    def search_season(self, series_id: int, season: int) -> None:
        self.seasons.append((series_id, season))

    def search_series(self, series_id: int) -> None:
        self.series.append(series_id)


def _seed(db, *, media_type: str = "movie", target: str = "radarr") -> tuple[Title, MediaRequest]:
    title = Title(
        tmdb_id=120,
        media_type=media_type,
        title="Властелин колец: Братство кольца" if media_type == "movie" else "Тело",
        original_title="The Lord of the Rings" if media_type == "movie" else "The Body",
        year=2001 if media_type == "movie" else 2026,
        release_date="2026-11-01",
    )
    db.add(title)
    db.flush()
    request = MediaRequest(
        title_id=title.id,
        target=target,
        quality="1080p",
        status="searching",
        external_id="7" if target == "radarr" else "5",
        created_at=utcnow() - timedelta(days=1),
    )
    db.add(request)
    db.commit()
    return title, request


def test_release_season_parses_variants():
    from app.services.auto_search import release_season

    assert release_season("Show.S02E01-E08.1080p") == 2
    assert release_season("Сериал / СЕЗОН 3 (2024) WEB-DL") == 3
    assert release_season("Show.1080p.WEB-DL") is None


def test_movie_auto_search_triggers_radarr(db, monkeypatch):
    from app.services import auto_search

    _seed(db)
    radarr = FakeRadarr()
    monkeypatch.setattr(auto_search, "get_settings", lambda: FakeSettings())
    monkeypatch.setattr(auto_search, "radarr", lambda: radarr)
    monkeypatch.setattr(auto_search, "INLINE_GRAB", True)

    started = auto_search.consider(
        media_type="movie",
        tmdb_id=120,
        release_title="The.Lord.of.the.Rings.2001.1080p.WEB-DL",
        releases=[
            {
                "title": "The.Lord.of.the.Rings.2001.1080p.WEB-DL",
                "download_url": "http://prowlarr/1",
            }
        ],
    )

    assert started is True
    assert radarr.searched == [7]
    assert db.query(Event).count() == 1


def test_movie_skips_when_file_or_queue(db, monkeypatch):
    from app.services import auto_search

    _seed(db)
    monkeypatch.setattr(auto_search, "get_settings", lambda: FakeSettings())

    has_file = FakeRadarr(info={"id": 7, "hasFile": True})
    monkeypatch.setattr(auto_search, "radarr", lambda: has_file)
    assert not auto_search.consider(
        media_type="movie",
        tmdb_id=120,
        release_title="Movie.2001.1080p",
        releases=[{"title": "Movie.2001.1080p", "download_url": "u"}],
    )
    assert has_file.searched == []

    in_queue = FakeRadarr(queue=[{"movieId": 7}])
    monkeypatch.setattr(auto_search, "radarr", lambda: in_queue)
    assert not auto_search.consider(
        media_type="movie",
        tmdb_id=120,
        release_title="Movie.2001.1080p",
        releases=[{"title": "Movie.2001.1080p", "download_url": "u"}],
    )
    assert in_queue.searched == []


def test_movie_pack_only_hands_off_to_packs(db, monkeypatch):
    from app.services import auto_search

    _seed(db)
    radarr = FakeRadarr()
    monkeypatch.setattr(auto_search, "get_settings", lambda: FakeSettings())
    monkeypatch.setattr(auto_search, "radarr", lambda: radarr)
    calls: list[dict] = []
    monkeypatch.setattr(
        auto_search.packs,
        "consider_request",
        lambda request_id, **kwargs: calls.append({"id": request_id, **kwargs}) or True,
    )

    started = auto_search.consider(
        media_type="movie",
        tmdb_id=120,
        release_title="The.Lord.of.the.Rings.Trilogy.2001-2003.1080p",
        releases=[
            {
                "title": "The.Lord.of.the.Rings.Trilogy.2001-2003.1080p",
                "download_url": "http://prowlarr/1",
                "size_bytes": 30 * GIB,
                "seeders": 5,
                "indexer": "Tracker B Movies",
            }
        ],
    )

    assert started is True
    assert radarr.searched == []
    assert len(calls) == 1
    assert calls[0]["force"] is True
    assert calls[0]["preferred"]["download_url"] == "http://prowlarr/1"


def test_auto_search_cooldown_blocks_repeat(db, monkeypatch):
    from app.services import auto_search

    _seed(db)
    radarr = FakeRadarr()
    monkeypatch.setattr(auto_search, "get_settings", lambda: FakeSettings())
    monkeypatch.setattr(auto_search, "radarr", lambda: radarr)

    payload = {
        "media_type": "movie",
        "tmdb_id": 120,
        "release_title": "Movie.2001.1080p",
        "releases": [{"title": "Movie.2001.1080p", "download_url": "u"}],
    }
    assert auto_search.consider(**payload) is True
    assert auto_search.consider(**payload) is False
    assert radarr.searched == [7]


def test_series_season_search_from_release_title(db, monkeypatch):
    from app.services import auto_search

    _seed(db, media_type="tv", target="sonarr")
    sonarr = FakeSonarr()
    monkeypatch.setattr(auto_search, "get_settings", lambda: FakeSettings())
    monkeypatch.setattr(auto_search, "sonarr", lambda: sonarr)

    assert auto_search.consider(
        media_type="tv",
        tmdb_id=120,
        release_title="The.Body.S02E01-E08.1080p.WEB-DL",
        releases=[{"title": "The.Body.S02E01-E08.1080p.WEB-DL"}],
    )
    assert sonarr.seasons == [(5, 2)]
    assert sonarr.series == []


def test_series_falls_back_to_series_search(db, monkeypatch):
    from app.services import auto_search

    _seed(db, media_type="tv", target="sonarr")
    sonarr = FakeSonarr()
    monkeypatch.setattr(auto_search, "get_settings", lambda: FakeSettings())
    monkeypatch.setattr(auto_search, "sonarr", lambda: sonarr)

    assert auto_search.consider(
        media_type="tv",
        tmdb_id=120,
        release_title="The.Body.1080p.WEB-DL",
        releases=[{"title": "The.Body.1080p.WEB-DL"}],
    )
    assert sonarr.seasons == []
    assert sonarr.series == [5]


def test_recheck_pending_skips_fresh_cache(db, monkeypatch):
    from app.services import auto_search, release_checks

    _seed(db)
    calls: list[dict] = []

    def fake_cached(media_type: str, tmdb_id: int):
        return None if tmdb_id == 120 else {"state": "ok"}

    monkeypatch.setattr(release_checks, "cached_check", fake_cached)
    monkeypatch.setattr(
        release_checks,
        "check_title",
        lambda **kwargs: calls.append(kwargs),
    )
    monkeypatch.setattr(auto_search, "get_settings", lambda: FakeSettings())

    assert auto_search.recheck_pending(delay=(0.0, 0.0)) == 1
    assert calls and calls[0]["tmdb_id"] == 120


def test_apply_cached_uses_ready_preflight_result(db, monkeypatch):
    from app.services import auto_search, release_checks

    _seed(db)
    payload = {
        "state": "ok",
        "title": "Movie.2026.1080p",
        "releases": [{"title": "Movie.2026.1080p", "download_url": "u"}],
    }
    monkeypatch.setattr(release_checks, "cached_check", lambda *a, **k: payload)
    monkeypatch.setattr(auto_search, "get_settings", lambda: FakeSettings())
    calls: list[dict] = []
    monkeypatch.setattr(
        auto_search, "consider", lambda **kwargs: calls.append(kwargs) or True
    )

    assert auto_search.apply_cached() == 1
    assert calls and calls[0]["tmdb_id"] == 120
    assert calls[0]["release_title"] == "Movie.2026.1080p"


def test_apply_cached_ignores_no_release(db, monkeypatch):
    from app.services import auto_search, release_checks

    _seed(db)
    monkeypatch.setattr(
        release_checks,
        "cached_check",
        lambda *a, **k: {"state": "no_release", "title": None},
    )
    monkeypatch.setattr(auto_search, "get_settings", lambda: FakeSettings())
    called: list[dict] = []
    monkeypatch.setattr(auto_search, "consider", lambda **kwargs: called.append(kwargs))

    assert auto_search.apply_cached() == 0
    assert called == []


def test_pick_release_prefers_accepted_russian():
    from app.services.auto_search import pick_release

    releases = [
        {"rejected": True, "downloadAllowed": True, "seeders": 10, "customFormatScore": 100, "qualityWeight": 20},
        {"rejected": False, "downloadAllowed": True, "seeders": 2, "customFormatScore": 100, "qualityWeight": 40},
    ]
    pick = pick_release(releases, fallback_allowed=False)
    assert pick is not None and pick["qualityWeight"] == 40


def test_pick_release_falls_back_to_manual_russian():
    from app.services.auto_search import pick_release

    releases = [
        {"rejected": True, "downloadAllowed": True, "seeders": 5, "customFormatScore": 100, "qualityWeight": 10},
        {"rejected": True, "downloadAllowed": True, "seeders": 50, "customFormatScore": 0, "qualityWeight": 60},
    ]
    pick = pick_release(releases, fallback_allowed=True)
    assert pick is not None and pick["customFormatScore"] == 100
    assert pick_release(releases, fallback_allowed=False) is None


def test_pick_release_takes_russian_title_without_fallback():
    """Русская озвучка вне списка студий не должна ждать fallback."""
    from app.services.auto_search import pick_release

    releases = [
        {
            "rejected": True,
            "downloadAllowed": True,
            "seeders": 5,
            "customFormatScore": 0,
            "qualityWeight": 20,
            "title": "Dolores Claiborne (1995) [BDRip 1080p] [MVO]",
        },
        {
            "rejected": False,
            "downloadAllowed": True,
            "seeders": 50,
            "customFormatScore": 0,
            "qualityWeight": 60,
            "title": "Dolores.Claiborne.1995.1080p.WEB-DL",
        },
    ]
    pick = pick_release(
        releases,
        fallback_allowed=False,
        year=1995,
        names=("Долорес Клэйборн", "Dolores Claiborne"),
    )
    assert pick is not None and pick["qualityWeight"] == 20


def test_pick_release_english_score_only_still_needs_fallback():
    from app.services.auto_search import pick_release

    releases = [
        {
            "rejected": True,
            "downloadAllowed": True,
            "seeders": 10,
            "customFormatScore": 0,
            "qualityWeight": 30,
            "title": "Dolores.Claiborne.1995.1080p.WEB-DL",
        },
    ]
    assert pick_release(releases, fallback_allowed=False, year=1995) is None
    assert pick_release(releases, fallback_allowed=True, year=1995) is not None


def test_pick_release_skips_dead_and_unavailable():
    from app.services.auto_search import pick_release

    releases = [
        {"rejected": False, "downloadAllowed": True, "seeders": 0, "customFormatScore": 100},
        {"rejected": False, "downloadAllowed": False, "seeders": 10, "customFormatScore": 100},
    ]
    assert pick_release(releases, fallback_allowed=True) is None


def test_movie_grabs_concrete_release(db, monkeypatch):
    from app.services import auto_search

    _seed(db)
    radarr = FakeRadarr()
    radarr.releases = [
        {
            "guid": "abc",
            "indexerId": 15,
            "rejected": False,
            "downloadAllowed": True,
            "seeders": 5,
            "customFormatScore": 100,
            "qualityWeight": 40,
            "title": "The Lord of the Rings 4K",
        }
    ]
    monkeypatch.setattr(auto_search, "get_settings", lambda: FakeSettings())
    monkeypatch.setattr(auto_search, "radarr", lambda: radarr)
    monkeypatch.setattr(auto_search, "INLINE_GRAB", True)

    started = auto_search.consider(
        media_type="movie",
        tmdb_id=120,
        release_title="The.Lord.of.the.Rings.2001.2160p.WEB-DL",
        releases=[{"title": "The.Lord.of.the.Rings.2001.2160p.WEB-DL"}],
    )

    assert started is True
    assert radarr.grabbed == [("abc", 15)]
    assert radarr.searched == []


class TrackingRadarr(FakeRadarr):
    """Radarr, у которого очередь можно проверить сразу после захвата."""

    def __init__(self, *, tracked: bool) -> None:
        super().__init__()
        self.tracked = tracked
        self.queue_reads = 0

    def queue_fresh(self) -> list[dict]:
        self.queue_reads += 1
        return [{"movieId": 7}] if self.tracked else []


def _release(guid: str) -> dict:
    return {
        "guid": guid,
        "indexerId": 15,
        "rejected": False,
        "downloadAllowed": True,
        "seeders": 5,
        "customFormatScore": 100,
        "qualityWeight": 40,
        "title": f"The Lord of the Rings {guid}",
    }


def test_grab_confirms_download_in_queue(monkeypatch):
    from app.services import auto_search

    monkeypatch.setattr(auto_search, "GRAB_CONFIRM_SECONDS", 0)
    radarr = TrackingRadarr(tracked=True)
    radarr.releases = [_release("abc")]

    result = auto_search._grab_best(radarr, 7, False, "Фильм")

    assert result.ok and result.confirmed and not result.searched
    assert radarr.grabbed == [("abc", 15)]
    assert radarr.searched == []


def test_grab_retries_when_release_not_in_queue(monkeypatch):
    from app.services import auto_search

    monkeypatch.setattr(auto_search, "GRAB_CONFIRM_SECONDS", 0)
    radarr = TrackingRadarr(tracked=False)
    radarr.releases = [_release("abc"), _release("def")]

    result = auto_search._grab_best(radarr, 7, False, "Фильм")

    # qBittorrent отклонил обе раздачи — пробуем следующую, потом широкий поиск
    assert [guid for guid, _ in radarr.grabbed] == ["abc", "def"]
    assert result.ok and result.searched and not result.confirmed
    assert result.attempts == 2


def test_grab_failure_is_visible_in_diagnostics(db, monkeypatch):
    from app.models import IndexerEvent
    from app.services import auto_search

    _seed(db)
    radarr = TrackingRadarr(tracked=False)
    radarr.releases = [_release("abc")]
    monkeypatch.setattr(auto_search, "get_settings", lambda: FakeSettings())
    monkeypatch.setattr(auto_search, "radarr", lambda: radarr)
    monkeypatch.setattr(auto_search, "INLINE_GRAB", True)
    monkeypatch.setattr(auto_search, "GRAB_CONFIRM_SECONDS", 0)

    started = auto_search.consider(
        media_type="movie",
        tmdb_id=120,
        release_title="The.Lord.of.the.Rings.2001.1080p.WEB-DL",
        releases=[{"title": "The.Lord.of.the.Rings.2001.1080p.WEB-DL"}],
    )

    assert started is True
    event = db.query(IndexerEvent).filter_by(reason_code="download_failed").one()
    assert event.stage == "grab"
    assert "409" in (event.message or "")
    request_event = db.query(Event).order_by(Event.created_at.desc()).first()
    assert request_event is not None
    assert request_event.payload_json.get("grab") in ("search", "failed")


def test_consider_force_bypasses_cooldown(db, monkeypatch):
    from app.cache import cache
    from app.services import auto_search

    title, request = _seed(db)
    cache.set("auto-search", auto_search._auto_key(request.id), 1, 3600)
    radarr = FakeRadarr()
    monkeypatch.setattr(auto_search, "get_settings", lambda: FakeSettings())
    monkeypatch.setattr(auto_search, "radarr", lambda: radarr)
    monkeypatch.setattr(auto_search, "INLINE_GRAB", True)
    payload = {
        "media_type": "movie",
        "tmdb_id": title.tmdb_id,
        "release_title": "Some.Release.1080p",
        "releases": [{"title": "Some.Release.1080p"}],
    }

    assert auto_search.consider(**payload) is False
    assert auto_search.consider(**payload, force=True) is True
    assert radarr.searched == [7]


def test_pick_release_ignores_quality_rejections():
    from app.services.auto_search import pick_release

    releases = [
        {
            "rejected": True,
            "downloadAllowed": True,
            "seeders": 10,
            "customFormatScore": 100,
            "qualityWeight": 60,
            "rejections": ["Remux-2160p is not wanted in profile"],
        }
    ]
    assert pick_release(releases, fallback_allowed=True) is None


def test_pick_release_ignores_size_rejections():
    from app.services.auto_search import pick_release

    releases = [
        {
            "rejected": True,
            "downloadAllowed": True,
            "seeders": 10,
            "customFormatScore": 0,
            "qualityWeight": 40,
            "rejections": [
                "78.3 GB is larger than maximum allowed 58.4 GB (for Some Movie)"
            ],
        }
    ]
    assert pick_release(releases, fallback_allowed=True) is None


def test_pick_release_fallback_takes_score_only_rejection():
    from app.services.auto_search import pick_release

    releases = [
        {
            "rejected": True,
            "downloadAllowed": True,
            "seeders": 10,
            "customFormatScore": 0,
            "qualityWeight": 40,
            "rejections": [
                "Custom Formats  have score 0 below Movie's profile minimum 100"
            ],
        }
    ]
    assert pick_release(releases, fallback_allowed=False) is None
    assert pick_release(releases, fallback_allowed=True) is not None


def test_consider_force_bypasses_slot(db, monkeypatch):
    import time

    from app.cache import cache
    from app.services import auto_search

    class SlowSettings(FakeSettings):
        auto_search_min_interval_seconds = 60

    title, _request = _seed(db)
    cache.set("auto-search", auto_search._LAST_SLOT_KEY, int(time.time()), 3600)
    radarr = FakeRadarr()
    monkeypatch.setattr(auto_search, "get_settings", lambda: SlowSettings())
    monkeypatch.setattr(auto_search, "radarr", lambda: radarr)
    monkeypatch.setattr(auto_search, "INLINE_GRAB", True)
    payload = {
        "media_type": "movie",
        "tmdb_id": title.tmdb_id,
        "release_title": "Some.Release.1080p",
        "releases": [{"title": "Some.Release.1080p"}],
    }

    assert auto_search.consider(**payload) is False
    assert auto_search.consider(**payload, force=True) is True


def test_pick_release_accepts_russian_original_without_marker():
    """«Мира»: фильм снят на русском, маркера озвучки в названии нет."""
    from app.services.auto_search import pick_release

    releases = [
        {
            "rejected": True,
            "downloadAllowed": True,
            "seeders": 15,
            "customFormatScore": 0,
            "qualityWeight": 60,
            "rejections": [
                "Custom Formats  have score 0 below Movie's profile minimum 100"
            ],
        }
    ]
    # для иностранного фильма без русского маркера релиз не берём
    assert pick_release(releases, fallback_allowed=False) is None
    pick = pick_release(releases, fallback_allowed=False, require_russian=False)
    assert pick is not None and pick["qualityWeight"] == 60


def test_pick_release_accepts_unknown_movie_for_russian_original():
    """«Битва моторов (Илья Маланин)»: Radarr не сопоставил, но фильм наш."""
    from app.services.auto_search import pick_release

    release = {
        "title": (
            "Битва моторов (Илья Маланин) [2026, Россия, приключения, драма, "
            "WEB-DL 2160p, SDR] Original Rus"
        ),
        "guid": "tracker-6950116",
        "indexerId": 19,
        "rejected": True,
        "rejections": ["Unknown Movie. Unable to match to correct movie using release title."],
        "downloadAllowed": False,
        "seeders": 898,
        "size": 16 * GIB,
        "customFormatScore": 0,
        "qualityWeight": 2101,
        "quality": {"quality": {"resolution": 2160}},
    }
    kwargs = {
        "fallback_allowed": False,
        "min_resolution": 2160,
        "year": 2026,
        "names": ("Битва моторов", "Битва моторов"),
    }
    # иностранный фильм (require_russian=True) Unknown Movie не обходит
    assert pick_release([release], **kwargs) is None
    pick = pick_release([release], require_russian=False, **kwargs)
    assert pick is not None and pick["guid"] == "tracker-6950116"


def test_pick_release_unknown_movie_requires_match_and_no_other_rejections():
    from app.services.auto_search import pick_release

    base = {
        "guid": "x",
        "indexerId": 1,
        "rejected": True,
        "rejections": ["Unknown Movie. Unable to match to correct movie using release title."],
        "downloadAllowed": False,
        "seeders": 100,
        "size": 16 * GIB,
        "customFormatScore": 0,
        "qualityWeight": 2101,
        "quality": {"quality": {"resolution": 2160}},
    }
    kwargs = {
        "fallback_allowed": False,
        "require_russian": False,
        "min_resolution": 2160,
        "year": 2026,
        "names": ("Битва моторов", "Битва моторов"),
    }
    no_title = {**base, "title": "WEB-DL (2026) [2160p]"}
    wrong_year = {**base, "title": "Битва моторов (2024) [2160p]"}
    other_rejection = {
        **base,
        "title": "Битва моторов (2026) [2160p]",
        "rejections": base["rejections"] + ["Remux-2160p is not wanted in profile"],
    }
    for release in (no_title, wrong_year, other_rejection):
        assert pick_release([release], **kwargs) is None


def test_movie_grabs_unknown_movie_for_russian_original(db, monkeypatch):
    from app.services import auto_search

    title, _request = _seed(db)
    title.original_language = "ru"
    db.add(title)
    db.commit()

    radarr = FakeRadarr()
    radarr.releases = [
        {
            "guid": "tracker-1",
            "indexerId": 19,
            "rejected": True,
            "rejections": [
                "Unknown Movie. Unable to match to correct movie using release title."
            ],
            "downloadAllowed": False,
            "seeders": 100,
            "size": 16 * GIB,
            "customFormatScore": 0,
            "qualityWeight": 1701,
            "quality": {"quality": {"resolution": 1080}},
            "title": (
                "Властелин колец: Братство кольца (Питер Джексон) "
                "[2001, WEB-DL 1080p]"
            ),
        }
    ]
    monkeypatch.setattr(auto_search, "get_settings", lambda: FakeSettings())
    monkeypatch.setattr(auto_search, "radarr", lambda: radarr)
    monkeypatch.setattr(auto_search, "INLINE_GRAB", True)

    started = auto_search.consider(
        media_type="movie",
        tmdb_id=120,
        release_title="Властелин колец Братство кольца 2001 WEB-DL 1080p",
        releases=[
            {
                "title": "Властелин колец Братство кольца 2001 WEB-DL 1080p",
                "audio_language": "ru",
                "seeders": 100,
            }
        ],
    )

    assert started is True
    assert radarr.grabbed == [("tracker-1", 19)]
    assert radarr.grab_movies == [7]


def test_movie_grabs_russian_original_without_marker(db, monkeypatch):
    from app.services import auto_search

    title, _request = _seed(db)
    title.original_language = "ru"
    db.add(title)
    db.commit()

    radarr = FakeRadarr()
    radarr.releases = [
        {
            "guid": "ru-original",
            "indexerId": 15,
            "rejected": False,
            "downloadAllowed": True,
            "seeders": 9,
            "customFormatScore": 0,
            "qualityWeight": 50,
            "title": "Мира.BDRip.1080p",
        }
    ]
    monkeypatch.setattr(auto_search, "get_settings", lambda: FakeSettings())
    monkeypatch.setattr(auto_search, "radarr", lambda: radarr)
    monkeypatch.setattr(auto_search, "INLINE_GRAB", True)

    started = auto_search.consider(
        media_type="movie",
        tmdb_id=120,
        release_title="Мира.2022.BDRip.1080p",
        releases=[{"title": "Мира.BDRip.1080p"}],
    )

    assert started is True
    assert radarr.grabbed == [("ru-original", 15)]


def test_movie_enables_monitoring_when_off(db, monkeypatch):
    """Снятый с мониторинга фильм Radarr не ищет — включаем обратно."""
    from app.services import auto_search

    _seed(db)
    radarr = FakeRadarr(info={"id": 7, "hasFile": False, "monitored": False})
    monkeypatch.setattr(auto_search, "get_settings", lambda: FakeSettings())
    monkeypatch.setattr(auto_search, "radarr", lambda: radarr)
    monkeypatch.setattr(auto_search, "INLINE_GRAB", True)

    auto_search.consider(
        media_type="movie",
        tmdb_id=120,
        release_title="Movie.2026.1080p",
        releases=[{"title": "Movie.2026.1080p"}],
    )

    assert radarr.monitored == [([7], True)]


def test_movie_falls_back_to_radarr_when_manual_check_finds_nothing(db, monkeypatch):
    """Ручной путь не нашёл файл — не блокируем штатный поиск Radarr."""
    from app.services import auto_search

    _seed(db)
    radarr = FakeRadarr()
    radarr.releases = [
        {
            "guid": "radarr-release",
            "indexerId": 15,
            "rejected": False,
            "downloadAllowed": True,
            "seeders": 7,
            "customFormatScore": 100,
            "qualityWeight": 40,
            "title": "American Sniper BDRip 1080p",
        }
    ]
    releases = [{"title": "Снайпер (2014) [Дублированный]", "audio_language": "ru"}]
    monkeypatch.setattr(auto_search, "get_settings", lambda: FakeSettings())
    monkeypatch.setattr(auto_search, "radarr", lambda: radarr)
    monkeypatch.setattr(auto_search, "INLINE_GRAB", True)
    monkeypatch.setattr(auto_search, "_manual_candidates", lambda *_: [{"title": "x"}])
    monkeypatch.setattr(auto_search.packs, "consider_request", lambda *a, **k: False)

    started = auto_search.consider(
        media_type="movie",
        tmdb_id=120,
        release_title="Снайпер (2014) [Дублированный]",
        releases=releases,
    )

    assert started is True
    assert radarr.grabbed == [("radarr-release", 15)]


def test_manual_path_skipped_when_radarr_has_ready_release(db, monkeypatch):
    """Radarr возьмёт сам — ручной путь не перехватывает заявку."""
    from app.services import auto_search

    _seed(db)
    radarr = FakeRadarr()
    radarr.releases = [
        {
            "guid": "radarr-ready",
            "indexerId": 18,
            "rejected": False,
            "downloadAllowed": True,
            "seeders": 20,
            "customFormatScore": 100,
            "qualityWeight": 60,
            "title": "How to Train Your Dragon 2 BDRip 1080p",
        }
    ]
    releases = [
        {
            "title": "Как приручить дракона 2 (2014) [Дублированный]",
            "audio_language": "ru",
            "seeders": 30,
        }
    ]
    calls: list[dict] = []
    monkeypatch.setattr(auto_search, "get_settings", lambda: FakeSettings())
    monkeypatch.setattr(auto_search, "radarr", lambda: radarr)
    monkeypatch.setattr(auto_search, "INLINE_GRAB", True)
    monkeypatch.setattr(auto_search.packs, "consider_request", lambda *a, **k: calls.append(k) or True)

    started = auto_search.consider(
        media_type="movie",
        tmdb_id=120,
        release_title="Как приручить дракона 2 (2014) [Дублированный]",
        releases=releases,
    )

    assert calls == []                       # ручной путь не запускался
    assert radarr.grabbed == [("radarr-ready", 18)]


def test_manual_path_runs_without_ready_release(db, monkeypatch):
    """Нет нормального релиза — ручной путь нужен (Unknown-качество)."""
    from app.services import auto_search

    _seed(db)
    radarr = FakeRadarr()
    monkeypatch.setattr(auto_search, "get_settings", lambda: FakeSettings())
    monkeypatch.setattr(auto_search, "radarr", lambda: radarr)
    monkeypatch.setattr(auto_search, "INLINE_GRAB", True)
    monkeypatch.setattr(auto_search, "_manual_candidates", lambda *_: [{"title": "x"}])
    calls: list[dict] = []
    monkeypatch.setattr(
        auto_search.packs,
        "consider_request",
        lambda *a, **k: calls.append(k) or True,
    )

    started = auto_search.consider(
        media_type="movie",
        tmdb_id=120,
        release_title="Фильм (2026) [Дублированный]",
        releases=[{"title": "Фильм (2026) [Дублированный]", "audio_language": "ru", "seeders": 9}],
    )

    assert started is True
    assert calls


def _rel(**kwargs):
    base = {
        "rejected": False,
        "downloadAllowed": True,
        "seeders": 10,
        "customFormatScore": 100,
        "qualityWeight": 60,
        "size": 8 * 2**30,
        "quality": {"quality": {"name": "Bluray-1080p", "resolution": 1080}},
    }
    base.update(kwargs)
    return base


def test_pick_release_drops_lying_2160p_size():
    """«BDRip 2160p» на 1.5 ГБ — это 480p, трекер врёт в названии."""
    from app.services.auto_search import pick_release

    fake = _rel(
        size=int(1.5 * 2**30),
        quality={"quality": {"name": "Bluray-2160p", "resolution": 2160}},
    )
    real = _rel(
        size=40 * 2**30,
        quality={"quality": {"name": "Bluray-2160p", "resolution": 2160}},
    )
    pick = pick_release([fake, real], fallback_allowed=False, min_resolution=2160)
    assert pick is real


def test_pick_release_skips_sd_for_1080p_request():
    from app.services.auto_search import pick_release

    sd = _rel(quality={"quality": {"name": "Bluray-480p", "resolution": 480}})
    pick = pick_release([sd], fallback_allowed=False, min_resolution=1080)
    assert pick is None


def test_quality_min_resolution():
    from app.services.auto_search import quality_min_resolution

    assert quality_min_resolution("4k") == 2160
    assert quality_min_resolution("1080p") == 1080
    assert quality_min_resolution(None) == 1080


def test_grab_falls_back_to_next_release_on_duplicate():
    """qBittorrent отвечает 409 на дубликат — берём следующий релиз."""
    from app.services import auto_search

    class Client:
        enabled = True

        def __init__(self) -> None:
            self.grabbed: list[str] = []

        def search_releases(self, _movie_id: int) -> list[dict]:
            return [
                {
                    "guid": "dup",
                    "indexerId": 18,
                    "rejected": False,
                    "downloadAllowed": True,
                    "seeders": 50,
                    "customFormatScore": 100,
                    "qualityWeight": 60,
                    "title": "Фильм 1080p (дубликат)",
                },
                {
                    "guid": "ok",
                    "indexerId": 19,
                    "rejected": False,
                    "downloadAllowed": True,
                    "seeders": 5,
                    "customFormatScore": 100,
                    "qualityWeight": 60,
                    "title": "Фильм 1080p",
                },
            ]

        def grab_release(
            self, guid: str, _indexer_id: int, _movie_id: int = 0
        ) -> None:
            if guid == "dup":
                raise RuntimeError("409 conflict")
            self.grabbed.append(guid)

        def search_movie(self, _movie_id: int) -> None:  # pragma: no cover
            raise AssertionError("широкий поиск не нужен")

    client = Client()
    auto_search._grab_best(client, 7, False, "Фильм")
    assert client.grabbed == ["ok"]


def test_pick_release_skips_release_with_other_year():
    from app.services.auto_search import pick_release

    wrong = {
        "title": "The Fall (2006) [1080p] [DVO]",
        "rejected": False,
        "downloadAllowed": True,
        "seeders": 50,
        "customFormatScore": 100,
        "qualityWeight": 40,
    }
    right = {
        "title": "The Fall (2008) [1080p] [DVO]",
        "rejected": False,
        "downloadAllowed": True,
        "seeders": 5,
        "customFormatScore": 100,
        "qualityWeight": 40,
    }
    pick = pick_release(
        [wrong, right],
        fallback_allowed=True,
        year=2008,
        names=("Запределье", "The Fall"),
    )
    assert pick is not None and pick["title"] == right["title"]
    # только чужой год — брать нечего, даже в fallback
    assert (
        pick_release(
            [wrong],
            fallback_allowed=True,
            year=2008,
            names=("Запределье", "The Fall"),
        )
        is None
    )
    # без года фильма правило не применяется
    assert pick_release([wrong], fallback_allowed=True) is not None


def test_pick_release_keeps_year_inside_title():
    from app.services.auto_search import pick_release

    release = {
        "title": "Blade Runner 2049 (2017) [1080p] [DVO]",
        "rejected": False,
        "downloadAllowed": True,
        "seeders": 10,
        "customFormatScore": 100,
        "qualityWeight": 40,
    }
    pick = pick_release(
        [release],
        fallback_allowed=True,
        year=2017,
        names=("Бегущий по лезвию 2049", "Blade Runner 2049"),
    )
    assert pick is not None
