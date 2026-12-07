from __future__ import annotations

from app.cache import cache
from app.services import calendar_checks, release_checks


def test_refresh_is_off_in_mock():
    assert calendar_checks.refresh(delay=(0.0, 0.0)) == 0


def test_check_title_is_cached_for_title_page(client):
    stored = {
        "state": "ok",
        "title": "Dune.Part.Two.2024.1080p.RU",
        "resolution": "1080p",
        "hdr": False,
        "audio_language": "ru",
        "source": "web-dl",
    }
    cache.set(
        release_checks.CACHE_SERVICE,
        release_checks._key("movie", 872585),
        stored,
        3600,
    )

    payload = client.get("/api/titles/872585").json()
    assert payload["release"] is not None
    assert payload["release"]["audio_language"] == "ru"
    assert payload["release"]["resolution"] == "1080p"


def test_missing_check_does_not_call_indexers(client):
    # кэш пуст — карточка должна открыться без проверки релиза
    payload = client.get("/api/titles/872585").json()
    assert payload["release"] is None


def test_refresh_checks_only_next_month(monkeypatch, db):
    from datetime import date, timedelta

    from app.services import calendar_checks

    today = date.today()
    items = [
        {
            "tmdb_id": 1,
            "media_type": "movie",
            "title": "Вышел",
            "year": 2026,
            "release_date": today.isoformat(),
            "in_library": False,
        },
        {
            "tmdb_id": 2,
            "media_type": "movie",
            "title": "Через неделю",
            "year": 2026,
            "release_date": (today + timedelta(days=7)).isoformat(),
            "in_library": False,
        },
        {
            "tmdb_id": 3,
            "media_type": "movie",
            "title": "Через сорок дней",
            "year": 2026,
            "release_date": (today + timedelta(days=40)).isoformat(),
            "in_library": False,
        },
        {
            "tmdb_id": 4,
            "media_type": "movie",
            "title": "Уже в медиатеке",
            "year": 2026,
            "release_date": today.isoformat(),
            "in_library": True,
        },
    ]
    checked: list[int] = []

    class _Settings:
        is_mock = False
        calendar_check_enabled = True

    class _Jellyfin:
        def library(self):
            return {}

    monkeypatch.setattr(calendar_checks, "get_settings", lambda: _Settings())
    monkeypatch.setattr(calendar_checks.library, "calendar", lambda *a, **k: items)
    monkeypatch.setattr(calendar_checks.library, "jellyfin", lambda: _Jellyfin())
    monkeypatch.setattr(calendar_checks.library, "trending_titles", lambda *a, **k: [])

    def fake_check(**kwargs):
        checked.append(kwargs["tmdb_id"])
        return {"state": "ok"}

    monkeypatch.setattr(calendar_checks, "check_title", fake_check)
    monkeypatch.setattr(calendar_checks, "cached_check", lambda *a: None)
    monkeypatch.setattr(
        calendar_checks, "MIN_DELAY_SECONDS", 0.0
    )

    calendar_checks.refresh(delay=(0.0, 0.0))
    assert checked == [1, 2]


def test_calendar_marks_only_titles_found_in_indexers(monkeypatch, db):
    from datetime import date

    from app.services import library

    def upcoming(media_type, **kwargs):
        return [
            {
                "tmdb_id": 42,
                "media_type": "movie",
                "title": "Вышел и найден",
                "year": 2026,
                "poster_path": None,
                "overview": "",
                "release_date": date.today().isoformat(),
                "vote_average": 7.0,
                "vote_count": 100,
            }
        ]

    class FakeTmdb:
        def upcoming(self, *args, **kwargs):
            return upcoming(*args, **kwargs)

        def details(self, tmdb_id, media_type="movie"):
            return {"release_date": date.today().isoformat()}

    class FakeJellyfin:
        def library(self):
            return {}

    monkeypatch.setattr(library, "tmdb", lambda: FakeTmdb())
    monkeypatch.setattr(library, "jellyfin", lambda: FakeJellyfin())
    monkeypatch.setattr(
        library, "cached_call", lambda service, key, ttl, loader: loader()
    )
    monkeypatch.setattr(library, "release_status_for", lambda movie: "released")

    monkeypatch.setattr(library, "cached_check", lambda *a: None)
    assert library.calendar("movie")[0]["can_request"] is False

    monkeypatch.setattr(
        library,
        "cached_check",
        lambda media_type, tmdb_id: {"state": "ok", "title": "Release.1080p.RU"},
    )
    assert library.calendar("movie")[0]["can_request"] is True


def test_check_title_payload_keeps_release_details(monkeypatch):
    from types import SimpleNamespace

    from app.quality import parse_release_title
    from app.services import release_checks

    raw = (
        "Movie.2024.2160p.UHD.BluRay.REMUX.HDR10+.H.265.10bit."
        "TrueHD.Atmos.7.1.DUB.Rus-EniaHD.mkv"
    )
    info = parse_release_title(raw)
    outcome = SimpleNamespace(
        state="ok",
        release={
            "title": raw,
            "seeders": 12,
            "size": 40 * 10**9,
            "indexer": "Tracker A (Prowlarr)",
            "downloadUrl": "http://prowlarr/1",
        },
        all_releases=[
            {
                "title": raw,
                "seeders": 12,
                "size": 40 * 10**9,
                "indexer": "Tracker A (Prowlarr)",
                "downloadUrl": "http://prowlarr/1",
            }
        ],
        release_info=info.as_dict(),
    )
    monkeypatch.setattr(
        release_checks, "run_preflight", lambda *a, **k: {1: outcome}
    )

    payload = release_checks.check_title(
        media_type="movie", tmdb_id=1, title="Movie", year=2024
    )
    assert payload["indexer"] == "Tracker A (Prowlarr)"
    assert payload["seeders"] == 12
    assert payload["codec"] == "H.265"
    assert payload["bit_depth"] == 10
    assert payload["audio_codec"] == "TrueHD Atmos"
    assert payload["audio_channels"] == "7.1"
    assert payload["audio_kind"] == "Дубляж"
    assert payload["release_group"] == "EniaHD"
    assert payload["size_human"]
    assert payload["download_url"] == "http://prowlarr/1"
    assert payload["releases"][0]["download_url"] == "http://prowlarr/1"
    assert payload["eta_seconds"] and payload["eta_seconds"] > 0
    assert payload["speed_limit_mbps"] >= 0


def test_release_check_state_endpoint(client):
    response = client.get("/api/settings/release-check")
    assert response.status_code == 200
    payload = response.json()
    assert {
        "running",
        "started_at",
        "finished_at",
        "total",
        "done",
        "checked",
        "current",
        "schedule_time",
        "timezone",
    } <= set(payload)
    assert payload["running"] is False


def test_release_check_manual_start_is_accepted_in_mock(client):
    response = client.post("/api/settings/release-check")
    assert response.status_code == 202
    assert "running" in response.json()


def test_release_check_schedule_is_moscow_time(client):
    payload = client.get("/api/settings/release-check").json()
    assert payload["schedule_time"] == "03:30"
    assert payload["timezone"] == "Europe/Moscow"

    updated = client.patch("/api/settings/release-check", json={"time": "5:15"})
    assert updated.status_code == 200
    assert updated.json()["schedule_time"] == "05:15"

    assert client.patch(
        "/api/settings/release-check", json={"time": "25:00"}
    ).status_code == 400
    assert client.patch(
        "/api/settings/release-check", json={"time": "abc"}
    ).status_code == 400


def test_refresh_starts_with_home_then_calendar(monkeypatch):
    from datetime import date

    from app.services import calendar_checks

    today = date.today().isoformat()

    class _Settings:
        is_mock = False
        calendar_check_enabled = True

    class _Jellyfin:
        def library(self):
            return {}

    def calendar(*args, **kwargs):
        return [
            {
                "tmdb_id": 2,
                "media_type": "movie",
                "title": "Из календаря",
                "year": 2026,
                "release_date": today,
                "in_library": False,
            }
        ]

    def trending(media_type, limit=20):
        if media_type != "movie":
            return []
        return [
            {
                "tmdb_id": 1,
                "media_type": "movie",
                "title": "С главной",
                "year": 2026,
                "release_date": today,
            }
        ]

    order: list[int] = []
    monkeypatch.setattr(calendar_checks, "get_settings", lambda: _Settings())
    monkeypatch.setattr(calendar_checks, "cached_check", lambda *a: None)
    monkeypatch.setattr(calendar_checks.library, "jellyfin", lambda: _Jellyfin())
    monkeypatch.setattr(calendar_checks.library, "calendar", calendar)
    monkeypatch.setattr(calendar_checks.library, "trending_titles", trending)
    monkeypatch.setattr(
        calendar_checks,
        "check_title",
        lambda **kwargs: order.append(kwargs["tmdb_id"]) or {"state": "ok"},
    )

    calendar_checks.refresh(delay=(0.0, 0.0))
    assert order == [1, 2]


def test_refresh_resumes_from_saved_cursor(monkeypatch):
    from datetime import date

    from app.services import calendar_checks

    today = date.today().isoformat()
    items = [
        {"tmdb_id": 1, "media_type": "movie", "title": "Первый", "year": 2026,
         "release_date": today, "in_library": False},
        {"tmdb_id": 2, "media_type": "movie", "title": "Второй", "year": 2026,
         "release_date": today, "in_library": False},
        {"tmdb_id": 3, "media_type": "movie", "title": "Третий", "year": 2026,
         "release_date": today, "in_library": False},
    ]

    class _Settings:
        is_mock = False
        calendar_check_enabled = True

    checked: list[int] = []
    monkeypatch.setattr(calendar_checks, "get_settings", lambda: _Settings())
    monkeypatch.setattr(calendar_checks, "cached_check", lambda *a: None)
    monkeypatch.setattr(
        calendar_checks,
        "check_title",
        lambda **kwargs: checked.append(kwargs["tmdb_id"]) or {"state": "ok"},
    )
    calendar_checks._save_state(
        running=True,
        started_at="2026-11-12T03:30:00+00:00",
        finished_at=None,
        total=3,
        done=1,
        checked=1,
        current=None,
        items=items,
        cursor=1,
    )

    calendar_checks.refresh(resume=True, delay=(0.0, 0.0))

    assert checked == [2, 3]
    state = calendar_checks.state()
    assert state["running"] is False
    assert state["finished_at"]
    assert state["done"] == 3


def test_unavailable_check_is_cached_briefly(monkeypatch):
    from app.preflight import PreflightResult
    from app.services import release_checks

    captured: dict = {}
    monkeypatch.setattr(
        release_checks,
        "run_preflight",
        lambda *args, **kwargs: {42: PreflightResult("unavailable")},
    )
    monkeypatch.setattr(
        release_checks.cache,
        "set",
        lambda service, key, value, ttl: captured.update(ttl=ttl),
    )

    release_checks.check_title(media_type="movie", tmdb_id=42, title="X", year=2026)

    assert captured["ttl"] <= 600


def test_check_title_triggers_auto_search(monkeypatch):
    from types import SimpleNamespace

    from app.services import auto_search, release_checks

    outcome = SimpleNamespace(
        state="ok",
        release={"title": "Movie.2026.1080p", "seeders": 3, "size": 10**9, "indexer": "Tracker A"},
        release_info={},
        all_releases=[],
    )
    monkeypatch.setattr(
        release_checks, "run_preflight", lambda *args, **kwargs: {1: outcome}
    )
    calls: list[dict] = []
    monkeypatch.setattr(
        auto_search, "consider", lambda **kwargs: calls.append(kwargs) or False
    )

    release_checks.check_title(media_type="movie", tmdb_id=1, title="Movie", year=2026)

    assert calls and calls[0]["tmdb_id"] == 1
    assert calls[0]["release_title"] == "Movie.2026.1080p"
