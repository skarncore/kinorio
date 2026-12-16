from __future__ import annotations

from app.models import SeriesFollow, Title


def _title(
    db,
    tmdb_id: int = 555,
    *,
    title: str = "Тестовый сериал",
    year: int = 2024,
    original_title: str | None = None,
) -> None:
    db.add(
        Title(
            tmdb_id=tmdb_id,
            media_type="tv",
            title=title,
            year=year,
            original_title=original_title,
        )
    )
    db.commit()


def _fake_tvdb_backend(
    monkeypatch,
    *,
    external_tvdb_id: int | None = None,
    lookups: dict[str, list[dict]] | None = None,
    episodes: list[dict] | None = None,
    detail_seasons: list[int] | None = None,
):
    """Немок-режим: TMDb без/с TVDB ID и фейковый Sonarr lookup/add."""
    from app.services import series as module

    lookups = lookups or {}
    calls: dict[str, object] = {
        "lookup": [],
        "added": [],
        "search_seasons": [],
        "monitored": [],
        "updated": [],
    }

    class FakeSettings:
        is_mock = False
        sonarr_quality_profile_id = 2
        sonarr_quality_profile_720p_id = 1
        sonarr_quality_profile_4k_id = 4

    class FakeTMDb:
        def external_ids(self, tmdb_id: int, media_type: str = "tv") -> dict:
            return {"tvdb_id": external_tvdb_id}

        def details(self, tmdb_id: int, media_type: str = "tv") -> dict:
            return {"seasons_info": [{"number": 1}]}

    class FakeSonarr:
        def lookup(self, term: str) -> list[dict]:
            calls["lookup"].append(term)
            return lookups.get(term, [])

        def find_by_tvdb(self, tvdb_id: int) -> dict | None:
            return None

        def add_series(self, series, quality_profile_id=None, **kwargs):
            calls["added"].append((series, kwargs))
            return {"id": 41}

        def series_detail(self, series_id: int) -> dict:
            seasons = detail_seasons or [1]
            return {
                "id": series_id,
                "qualityProfileId": 2,
                "seasons": [{"seasonNumber": number} for number in seasons],
            }

        def update_series(self, detail: dict) -> None:
            calls["updated"].append(detail)

        def episodes(self, series_id: int) -> list[dict]:
            if episodes is not None:
                return episodes
            return [
                {"id": 101, "seasonNumber": 1, "episodeNumber": 1},
                {"id": 102, "seasonNumber": 2, "episodeNumber": 1},
            ]

        def monitor_episodes(self, episode_ids: list[int], monitored: bool = True) -> None:
            calls["monitored"].append((episode_ids, monitored))

        def search_episodes(self, episode_ids: list[int]) -> None:
            pass

        def search_season(self, series_id: int, season: int) -> None:
            calls["search_seasons"].append((series_id, season))

    monkeypatch.setattr(module, "get_settings", lambda: FakeSettings())
    monkeypatch.setattr(module, "tmdb", lambda: FakeTMDb())
    monkeypatch.setattr(module, "sonarr", lambda: FakeSonarr())
    return calls


def test_series_request_resolves_tvdb_by_exact_sonarr_lookup(client, db, monkeypatch):
    _title(db, 712, title="Sealook", year=2023)
    calls = _fake_tvdb_backend(
        monkeypatch,
        lookups={
            "tmdb:712": [
                {
                    "tvdbId": 900,
                    "tmdbId": 712,
                    "title": "Sealook",
                    "year": 2023,
                }
            ]
        },
    )
    response = client.post(
        "/api/series/712/request",
        json={"seasons": [1], "quality": "1080p", "follow": True},
    )
    assert response.status_code == 200
    assert calls["lookup"] == ["tmdb:712"]
    assert calls["added"][0][0]["tvdb_id"] == 900
    db.expire_all()
    assert db.query(Title).filter(Title.tmdb_id == 712).one().tvdb_id == 900
    assert (
        db.query(SeriesFollow).filter(SeriesFollow.tmdb_id == 712).one().tvdb_id
        == 900
    )


def test_series_request_maps_missing_tmdb_season_to_actual_sonarr_season(
    client, db, monkeypatch
):
    """TMDb делит «Sealook» на 2 сезона, TVDB/Sonarr знает только 1-й."""
    _title(db, 329710, title="Sealook", year=2023)
    calls = _fake_tvdb_backend(
        monkeypatch,
        external_tvdb_id=438604,
        detail_seasons=[1],
        episodes=[
            {"id": 101, "seasonNumber": 1, "episodeNumber": 1},
            {"id": 102, "seasonNumber": 1, "episodeNumber": 2},
        ],
    )
    response = client.post(
        "/api/series/329710/request",
        json={"seasons": [2], "quality": "1080p", "follow": True},
    )
    assert response.status_code == 200
    # в подписке фиксируем реальный сезон Sonarr, а не фантомный 2-й
    assert [item["season"] for item in response.json()["seasons"]] == [1]
    assert calls["search_seasons"] == [(41, 1)]
    assert ([101, 102], True) in calls["monitored"]
    updated = calls["updated"][-1]
    assert updated["seasons"] == [{"seasonNumber": 1, "monitored": True}]


def test_series_request_ignores_wrong_tmdb_in_exact_lookup_and_returns_candidates(
    client, db, monkeypatch
):
    _title(db, 329710, title="Sealook", year=2023)
    calls = _fake_tvdb_backend(
        monkeypatch,
        lookups={
            "tmdb:329710": [
                {
                    "tvdbId": 329710,
                    "tmdbId": 96693,
                    "title": "Buddy Go!",
                    "year": 2016,
                }
            ],
            "Sealook 2023": [
                {
                    "tvdbId": 438604,
                    "tmdbId": 219266,
                    "title": "Sealook",
                    "year": 2022,
                },
                {
                    "tvdbId": 310019,
                    "tmdbId": 0,
                    "title": "Happy Hour Saloon",
                    "year": 2013,
                },
                {"tvdbId": 0, "tmdbId": 0, "title": "Без TVDB", "year": 2023},
            ],
        },
    )
    response = client.post(
        "/api/series/329710/request",
        json={"seasons": [1], "quality": "1080p", "follow": True},
    )
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert detail["code"] == "tvdb_confirmation_required"
    assert detail["message"]
    assert detail["candidates"] == [
        {"tvdb_id": 438604, "title": "Sealook", "year": 2022, "tmdb_id": 219266}
    ]
    assert calls["added"] == []


def test_series_request_confirms_candidate_and_reuses_saved_tvdb(client, db, monkeypatch):
    _title(db, 329710, title="Sealook", year=2023)
    lookups = {
        "tmdb:329710": [],
        "Sealook 2023": [
            {
                "tvdbId": 438604,
                "tmdbId": 219266,
                "title": "Sealook",
                "year": 2022,
            }
        ],
    }
    calls = _fake_tvdb_backend(monkeypatch, lookups=lookups)
    response = client.post(
        "/api/series/329710/request",
        json={
            "seasons": [1],
            "quality": "1080p",
            "follow": True,
            "tvdb_id": 438604,
        },
    )
    assert response.status_code == 200
    assert calls["added"][0][0]["tvdb_id"] == 438604
    db.expire_all()
    assert db.query(Title).filter(Title.tmdb_id == 329710).one().tvdb_id == 438604

    # следующий запрос уже не спрашивает lookup — TVDB ID сохранён у тайтла
    calls["lookup"].clear()
    calls["added"].clear()
    again = client.post(
        "/api/series/329710/request",
        json={"seasons": [1], "quality": "1080p", "follow": True},
    )
    assert again.status_code == 200
    assert calls["lookup"] == []
    assert calls["added"][0][0]["tvdb_id"] == 438604


def test_series_request_rejects_unconfirmed_tvdb_foreign_id(client, db, monkeypatch):
    _title(db, 329710, title="Sealook", year=2023)
    calls = _fake_tvdb_backend(
        monkeypatch,
        lookups={
            "tmdb:329710": [],
            "Sealook 2023": [
                {
                    "tvdbId": 438604,
                    "tmdbId": 219266,
                    "title": "Sealook",
                    "year": 2022,
                }
            ],
        },
    )
    response = client.post(
        "/api/series/329710/request",
        json={
            "seasons": [1],
            "quality": "1080p",
            "follow": True,
            "tvdb_id": 999999,
        },
    )
    assert response.status_code == 422
    assert isinstance(response.json()["detail"], str)
    assert calls["added"] == []


def test_series_request_returns_empty_candidates(client, db, monkeypatch):
    _title(db, 197407, title="Цветняшки", year=2021)
    lookups = {
        "tmdb:197407": [],
        "Цветняшки 2021": [
            {"tvdbId": 455416, "tmdbId": 0, "title": "Colorful", "year": 2021},
            {"tvdbId": 396564, "tmdbId": 127581, "title": "4400", "year": 2021},
        ],
    }
    _fake_tvdb_backend(monkeypatch, lookups=lookups)
    response = client.post(
        "/api/series/197407/request",
        json={"seasons": [1], "quality": "1080p", "follow": True},
    )
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert detail["code"] == "tvdb_confirmation_required"
    assert detail["candidates"] == []


def test_episode_download_returns_tvdb_candidates_and_accepts_confirmation(
    client, db, monkeypatch
):
    _title(db, 329710, title="Sealook", year=2023)
    lookups = {
        "tmdb:329710": [],
        "Sealook 2023": [
            {
                "tvdbId": 438604,
                "tmdbId": 219266,
                "title": "Sealook",
                "year": 2022,
            }
        ],
    }
    calls = _fake_tvdb_backend(monkeypatch, lookups=lookups)
    unconfirmed = client.post("/api/series/329710/episodes/1/1/download")
    assert unconfirmed.status_code == 422
    detail = unconfirmed.json()["detail"]
    assert detail["code"] == "tvdb_confirmation_required"
    assert detail["candidates"][0]["tvdb_id"] == 438604
    assert calls["added"] == []

    confirmed = client.post(
        "/api/series/329710/episodes/1/1/download?tvdb_id=438604"
    )
    assert confirmed.status_code == 200
    assert calls["added"][0][0]["tvdb_id"] == 438604
    assert confirmed.json()["episode"] == {"season": 1, "episode": 1}


def test_series_request_creates_follow(client, db):
    _title(db)
    response = client.post(
        "/api/series/555/request",
        json={"seasons": [1, 2], "quality": "1080p", "follow": True},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["tmdb_id"] == 555
    assert payload["quality"] == "1080p"
    assert payload["follow"] is True
    assert [item["season"] for item in payload["seasons"]] == [1, 2]

    follows = client.get("/api/series/follows").json()
    assert [item["tmdb_id"] for item in follows] == [555]


def test_series_follow_toggle_and_season_delete(client, db):
    _title(db)
    client.post(
        "/api/series/555/request",
        json={"seasons": [1, 2], "quality": "1080p", "follow": True},
    )

    toggled = client.post("/api/series/555/follow", json={"follow": False})
    assert toggled.status_code == 200
    assert toggled.json()["follow"] is False

    deleted = client.post("/api/series/555/seasons/2/delete")
    assert deleted.status_code == 200
    assert deleted.json()["deleted_files"] == 0

    view = client.get("/api/series/555/seasons").json()
    states = {item["season"]: item["state"] for item in view["seasons"]}
    assert states[1] == "selected"
    assert states[2] == "deleted"


def test_series_unknown_follow_returns_404(client):
    assert client.post("/api/series/999/follow", json={"follow": False}).status_code == 404
    assert client.get("/api/series/999/seasons").status_code == 404


def test_series_new_only_has_no_selected_seasons(client, db):
    _title(db)
    response = client.post(
        "/api/series/555/request",
        json={"seasons": [], "quality": "1080p", "follow": True, "new_only": True},
    )
    assert response.status_code == 200
    assert response.json()["seasons"] == []


def test_series_request_with_specific_episodes(client, db):
    _title(db)
    response = client.post(
        "/api/series/555/request",
        json={
            "seasons": [2],
            "episodes": [{"season": 2, "episode": 3}, {"season": 2, "episode": 5}],
            "quality": "1080p",
            "follow": True,
        },
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["seasons"][0]["season"] == 2
    assert payload["seasons"][0]["episodes"] == [3, 5]

    view = client.get("/api/series/555/seasons").json()
    assert view["seasons"][0]["selected_episodes"] == [3, 5]


def test_season_episodes_include_library_and_watch_state(client, monkeypatch):
    from app.routers import search

    class FakeJellyfin:
        def series_episodes(self, _tmdb_id: int) -> dict:
            return {
                "1:1": {
                    "in_library": True,
                    "watched": True,
                    "progress": 1.0,
                },
                "1:2": {
                    "in_library": True,
                    "watched": False,
                    "progress": 0.4,
                },
            }

    monkeypatch.setattr(search, "jellyfin", lambda: FakeJellyfin())
    data = client.get("/api/titles/95396/season/1").json()
    first, second = data[0], data[1]
    assert first["in_library"] is True and first["watched"] is True
    assert second["progress"] == 0.4
    assert data[-1]["in_library"] is False and data[-1]["progress"] is None


def test_download_single_episode_in_mock(client, db):
    _title(db)
    response = client.post("/api/series/555/episodes/2/4/download")
    assert response.status_code == 200
    payload = response.json()
    assert payload["episode"] == {"season": 2, "episode": 4}
    assert payload["seasons"][0]["season"] == 2
    assert payload["seasons"][0]["episodes"] == [4]


def test_request_adds_seasons_without_losing_previous(client, db):
    _title(db)
    first = client.post(
        "/api/series/555/request",
        json={"seasons": [1], "quality": "1080p", "follow": True},
    ).json()
    assert [item["season"] for item in first["seasons"]] == [1]

    second = client.post(
        "/api/series/555/request",
        json={"seasons": [3], "quality": "1080p", "follow": True},
    ).json()
    assert [item["season"] for item in second["seasons"]] == [1, 3]


def test_new_only_keeps_already_selected_seasons(client, db):
    _title(db)
    client.post(
        "/api/series/555/request",
        json={"seasons": [2], "quality": "1080p", "follow": True},
    )
    payload = client.post(
        "/api/series/555/request",
        json={"seasons": [], "quality": "1080p", "follow": True, "new_only": True},
    ).json()
    assert [item["season"] for item in payload["seasons"]] == [2]


def test_season_monitor_toggle(client, db):
    _title(db)
    client.post(
        "/api/series/555/request",
        json={"seasons": [1], "quality": "1080p", "follow": True},
    )
    enabled = client.post(
        "/api/series/555/seasons/2/monitor", json={"monitored": True}
    ).json()
    assert [item["season"] for item in enabled["seasons"]] == [1, 2]
    assert enabled["state"] in ("requested", "searching")

    disabled = client.post(
        "/api/series/555/seasons/1/monitor", json={"monitored": False}
    ).json()
    states = {item["season"]: item["state"] for item in disabled["seasons"]}
    assert states[1] == "deleted"
    assert states[2] == "selected"


def test_follow_reports_library_quality_and_upgrade(client, db, monkeypatch):
    from app.services import series as service

    class FakeJellyfin:
        def library(self) -> dict:
            return {555: {"quality": "720p"}}

    monkeypatch.setattr(service, "jellyfin", lambda: FakeJellyfin())
    _title(db)
    payload = client.post(
        "/api/series/555/request",
        json={"seasons": [1], "quality": "1080p", "follow": True},
    ).json()
    assert payload["library_quality"] == "720p"
    assert payload["upgrade"] is True

    follows = client.get("/api/series/follows").json()
    assert follows[0]["library_quality"] == "720p"
    assert follows[0]["upgrade"] is True

    view = client.get("/api/series/555/seasons").json()
    assert view["library_quality"] == "720p"
    assert view["upgrade"] is True


def test_follow_matching_library_has_no_upgrade(client, db, monkeypatch):
    from app.services import series as service

    class FakeJellyfin:
        def library(self) -> dict:
            return {555: {"quality": "1080p"}}

    monkeypatch.setattr(service, "jellyfin", lambda: FakeJellyfin())
    _title(db)
    payload = client.post(
        "/api/series/555/request",
        json={"seasons": [1], "quality": "1080p", "follow": True},
    ).json()
    assert payload["library_quality"] == "1080p"
    assert payload["upgrade"] is False


def test_follow_without_library_entry_has_no_upgrade(client, db, monkeypatch):
    from app.services import series as service

    class FakeJellyfin:
        def library(self) -> dict:
            return {}

    monkeypatch.setattr(service, "jellyfin", lambda: FakeJellyfin())
    _title(db)
    payload = client.post(
        "/api/series/555/request",
        json={"seasons": [1], "quality": "1080p", "follow": True},
    ).json()
    assert payload["library_quality"] is None
    assert payload["upgrade"] is False


def test_cancelled_series_can_be_requested_again_with_new_quality(client, db):
    _title(db)
    client.post(
        "/api/series/555/request",
        json={"seasons": [1], "quality": "720p", "follow": True},
    )
    from app.config import get_settings
    from app.models import SeriesFollow

    row = db.query(SeriesFollow).filter(SeriesFollow.tmdb_id == 555).one()
    row.sonarr_id = 32
    db.commit()
    cancelled = client.post("/api/requests/series-32/cancel")
    assert cancelled.status_code == 200
    assert client.get("/api/series/555/seasons").status_code == 404

    again = client.post(
        "/api/series/555/request",
        json={"seasons": [1], "quality": "1080p", "follow": True},
    )
    assert again.status_code == 200
    assert again.json()["quality"] == "1080p"


def test_legacy_cancelled_orphan_follow_is_hidden(client, db):
    from app.config import get_settings
    from app.models import SeriesFollow

    db.add(
        SeriesFollow(
            user_id=get_settings().default_user_id,
            tmdb_id=556,
            sonarr_id=None,
            title="Отменённый сериал",
            quality="720p",
            follow=False,
        )
    )
    db.commit()
    follows = client.get("/api/series/follows").json()
    assert not any(item["tmdb_id"] == 556 for item in follows)


def test_series_quality_endpoint_updates_follow(client, db):
    _title(db)
    client.post(
        "/api/series/555/request",
        json={"seasons": [1], "quality": "720p", "follow": True},
    )
    response = client.post("/api/series/555/quality", json={"quality": "1080p"})
    assert response.status_code == 200
    assert response.json()["quality"] == "1080p"
    assert client.get("/api/series/follows").json()[0]["quality"] == "1080p"
    assert client.post("/api/series/555/quality", json={"quality": "8k"}).status_code == 400
    assert client.post("/api/series/999/quality", json={"quality": "1080p"}).status_code == 404


def test_series_quality_upgrade_updates_sonarr_profile_and_searches(client, db, monkeypatch):
    from app.config import get_settings
    from app.models import SeriesFollow
    from app.services import series as module

    _title(db)
    client.post(
        "/api/series/555/request",
        json={"seasons": [1], "quality": "720p", "follow": True},
    )
    row = db.query(SeriesFollow).filter(SeriesFollow.tmdb_id == 555).one()
    row.sonarr_id = 40
    db.commit()
    db.expire_all()

    calls: dict[str, object] = {}

    class FakeSonarr:
        def series_detail(self, series_id: int) -> dict:
            calls["detail"] = series_id
            return {"id": series_id, "qualityProfileId": 1}

        def update_series(self, detail: dict) -> None:
            calls["profile"] = detail["qualityProfileId"]

        def search_series(self, series_id: int) -> None:
            calls["search"] = series_id

    class FakeSettings:
        is_mock = False
        sonarr_quality_profile_id = 2
        sonarr_quality_profile_720p_id = 1
        sonarr_quality_profile_4k_id = 4

    monkeypatch.setattr(module, "get_settings", lambda: FakeSettings())
    monkeypatch.setattr(module, "sonarr", lambda: FakeSonarr())

    result = module.set_quality(
        db,
        user_id=get_settings().default_user_id,
        tmdb_id=555,
        quality="1080p",
    )
    assert result is not None and result["quality"] == "1080p"
    assert calls["detail"] == 40
    assert calls["profile"] == module.profile_id("1080p")
    assert calls["search"] == 40

    # понижение качества меняет профиль, но не запускает лишний поиск
    calls.pop("search", None)
    module.set_quality(
        db, user_id=get_settings().default_user_id, tmdb_id=555, quality="720p"
    )
    assert calls.get("search") is None
