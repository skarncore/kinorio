from __future__ import annotations

from app.services import downloads


def test_parse_seconds_variants():
    assert downloads.parse_seconds("00:01:30") == 90
    assert downloads.parse_seconds("1.02:00:00") == 93600
    assert downloads.parse_seconds(None) is None
    assert downloads.parse_seconds("nonsense") is None


def test_human_helpers():
    assert downloads.human_bytes(1536) == "1.5 КБ"
    assert downloads.human_seconds(90) == "1 мин"
    assert downloads.human_seconds(3700) == "1 ч 1 мин"


def test_radarr_item_progress_speed_and_eta():
    item = downloads.radarr_item(
        {
            "title": "Movie.2026.1080p",
            "size": 1000,
            "sizeleft": 250,
            "timeleft": "00:00:25",
            "indexer": "NoNaMe Club (Prowlarr)",
            "downloadClient": "qBittorrent",
            "status": "downloading",
            "movie": {"tmdbId": 42, "title": "Movie"},
        }
    )
    assert item["progress"] == 0.75
    assert item["eta_seconds"] == 25
    assert item["speed"] == 10
    assert item["source"] == "NoNaMe Club (Prowlarr)"
    assert item["done_human"] == "750 Б"
    assert item["tmdb_id"] == 42


def test_downloads_endpoint_returns_list(client):
    response = client.get("/api/downloads")
    assert response.status_code == 200
    assert response.json() == []
    assert response.headers["cache-control"] == "private, max-age=5"


def test_backfill_ignores_concurrent_insert(monkeypatch):
    """Две вкладки одновременно досыпают историю — 500 быть не должно."""
    from sqlalchemy.exc import IntegrityError

    from app.services import downloads

    class Result:
        def all(self):
            return []

    class FakeSession:
        def __init__(self):
            self.rows = []
            self.rolled_back = False

        def scalars(self, _query):
            return Result()

        def add_all(self, rows):
            self.rows = list(rows)

        def commit(self):
            raise IntegrityError("INSERT", {}, Exception("duplicate key"))

        def rollback(self):
            self.rolled_back = True

    class FakeRadarr:
        def imported_history(self):
            return [
                {
                    "id": 1035,
                    "date": "2026-12-25T10:00:00Z",
                    "sourceTitle": "Movie.2026.1080p",
                    "movie": {"tmdbId": 42, "title": "Movie"},
                    "data": {"downloadClient": "qBittorrent", "size": 100},
                }
            ]

    class FakeSonarr:
        def imported_history(self):
            return []

    monkeypatch.setattr(downloads, "radarr", lambda: FakeRadarr())
    monkeypatch.setattr(downloads, "sonarr", lambda: FakeSonarr())

    session = FakeSession()
    downloads.backfill(session)  # type: ignore[arg-type]

    assert len(session.rows) == 1
    assert session.rolled_back is True


def test_download_controls_are_unavailable_in_mock(client):
    assert client.post("/api/downloads/abc/stop").status_code == 503
    assert client.post("/api/downloads/abc/start").status_code == 503


def test_request_plan_for_movie(client):
    payload = client.get("/api/requests/plan?media_type=movie").json()
    assert payload["target"] in ("radarr", "jellyseerr")
    assert payload["quality"]
    assert isinstance(payload["indexers"], list)
    assert [item["id"] for item in payload["qualities"]] == ["1080p", "4k"]
    assert all(item["profile"] for item in payload["qualities"])


def test_history_keeps_completed_downloads():
    from app.db import SessionLocal
    from app.services import downloads as service

    item = {
        "id": "abc",
        "title": "Movie.2026.1080p",
        "media_type": "movie",
        "tmdb_id": 42,
        "progress": 1.0,
        "size": 100,
        "paused": False,
        "source": "NoNaMe Club (Prowlarr)",
        "client": "qBittorrent",
    }
    with SessionLocal() as db:
        service.sync_history(db, [item])
        service.sync_history(db, [])
        rows = service.completed(db)
    assert rows and rows[0]["id"] == "abc"
    assert rows[0]["status"] == "completed"
    assert rows[0]["done_human"] == "100 Б"


def test_incomplete_download_disappearing_is_not_completed(monkeypatch):
    """Удалённый на 21% торрент не должен давать «Добавлено в медиатеку»."""
    from app.db import SessionLocal
    from app.services import downloads as service
    from app.services import notify

    sent: list[str] = []
    monkeypatch.setattr(
        notify, "send", lambda *args, **kwargs: sent.append(str(kwargs.get("text")))
    )
    item = {
        "id": "partial",
        "title": "Movie.2026.2160p",
        "media_type": "movie",
        "tmdb_id": 43,
        "progress": 0.21,
        "size": 100,
        "paused": False,
        "client": "qBittorrent",
    }
    with SessionLocal() as db:
        service.sync_history(db, [item])
        service.sync_history(db, [])
        rows = service.completed(db)
    assert rows == []
    assert not [text for text in sent if text and "Добавлено" in text]


def test_removed_download_without_import_is_not_added(monkeypatch):
    """Удалённый торрент без импорта в Radarr не даёт «Добавлено в медиатеку»."""
    from app.db import SessionLocal
    from app.services import downloads as service
    from app.services import notify

    class FakeRadarr:
        def imported_download(self, download_id: str) -> bool:
            return False

    monkeypatch.setattr(service, "radarr", lambda: FakeRadarr())
    sent: list[str] = []
    monkeypatch.setattr(
        notify, "send", lambda *args, **kwargs: sent.append(str(kwargs.get("text")))
    )
    item = {
        "id": "d17a0ddb454256c780b3510352b3171eee7a2435",
        "title": "Ford_v_Ferrari.Remux.UHD.4K.Atmos.RusATMOS",
        "media_type": "movie",
        "tmdb_id": 359724,
        "progress": 1.0,
        "size": 100,
        "paused": False,
        "client": "qBittorrent",
    }
    with SessionLocal() as db:
        service.sync_history(db, [item])
        service.sync_history(db, [])
        rows = service.completed(db)
    assert rows == []
    assert not [text for text in sent if text and "Добавлено" in text]


def test_removed_download_with_import_is_added(monkeypatch):
    """Если Radarr подтвердил импорт, уведомление остаётся."""
    from app.db import SessionLocal
    from app.services import downloads as service
    from app.services import notify

    class FakeRadarr:
        def imported_download(self, download_id: str) -> bool:
            return True

    monkeypatch.setattr(service, "radarr", lambda: FakeRadarr())
    sent: list[str] = []
    monkeypatch.setattr(
        notify, "send", lambda *args, **kwargs: sent.append(str(kwargs.get("text")))
    )
    item = {
        "id": "e9dd13f2ea50e947c21aa0e7e8e73f8c95711f0e",
        "title": "Ford против Ferrari.2019.UHD.BDRip.2160p.mkv",
        "media_type": "movie",
        "tmdb_id": 359724,
        "progress": 1.0,
        "size": 100,
        "paused": False,
        "client": "qBittorrent",
    }
    with SessionLocal() as db:
        service.sync_history(db, [item])
        service.sync_history(db, [])
        rows = service.completed(db)
    assert rows and rows[0]["id"] == item["id"]
    assert [text for text in sent if text and "Добавлено" in text]


def test_upgrade_import_is_reported_as_quality_update(monkeypatch):
    """Radarr заменил файл лучшим качеством — это не «добавлено в медиатеку»."""
    from app.db import SessionLocal
    from app.services import downloads as service
    from app.services import notify

    class FakeRadarr:
        def imported_download(self, download_id: str) -> bool:
            return True

        def download_transition(self, download_id: str):
            return {
                "quality": "Bluray-1080p",
                "previous": "WEBDL-1080p",
                "replaced": True,
            }

    monkeypatch.setattr(service, "radarr", lambda: FakeRadarr())
    sent: list[str] = []
    monkeypatch.setattr(
        notify, "send", lambda *args, **kwargs: sent.append(str(kwargs.get("text")))
    )
    item = {
        "id": "0c914a41cfa6ac6a400e95eb28b802e2cbb7edf2",
        "title": "Resident.Evil.2026.x264.1080p.BluRay-New-Team.mkv",
        "media_type": "movie",
        "tmdb_id": 1423191,
        "progress": 1.0,
        "size": 100,
        "paused": False,
        "client": "qBittorrent",
    }
    with SessionLocal() as db:
        service.sync_history(db, [item])
        service.sync_history(db, [])

    texts = [text for text in sent if text]
    assert texts, "уведомление об апгрейде не отправлено"
    assert "Обновлено качество" in texts[0]
    assert "WEBDL-1080p → Bluray-1080p" in texts[0]
    assert "Добавлено в медиатеку" not in texts[0]


def test_completed_downloads_dedupe_same_release():
    from app.db import SessionLocal
    from app.models import DownloadRecord
    from app.utils import utcnow

    now = utcnow()
    with SessionLocal() as db:
        db.add_all(
            [
                DownloadRecord(
                    id="queue-1",
                    title="Project.Hall.Mary.2026.IMAX.BDRemux.1080p.mkv",
                    media_type="movie",
                    tmdb_id=7,
                    source=None,
                    client="qBittorrent",
                    size=100,
                    progress=1.0,
                    status="completed",
                    first_seen=now,
                    last_seen=now,
                    completed_at=now,
                ),
                DownloadRecord(
                    id="radarr-9",
                    title="Project.Hall.Mary.2026.IMAX.BDRemux.1080p",
                    media_type="movie",
                    tmdb_id=7,
                    source="NoNaMe Club (Prowlarr)",
                    client="qBittorrent",
                    size=100,
                    progress=1.0,
                    status="completed",
                    first_seen=now,
                    last_seen=now,
                    completed_at=now,
                ),
            ]
        )
        db.commit()
        rows = downloads.completed(db)

    assert len(rows) == 1
    assert rows[0]["source"] == "NoNaMe Club (Prowlarr)"


def test_completed_downloads_skip_active_release():
    from app.db import SessionLocal
    from app.models import DownloadRecord
    from app.utils import utcnow

    now = utcnow()
    with SessionLocal() as db:
        db.add(
            DownloadRecord(
                id="radarr-10",
                title="Spider-Man.Brand.New.Day.2026.WEB-DL.1080p",
                media_type="movie",
                tmdb_id=8,
                source="Tracker A (Prowlarr)",
                client="qBittorrent",
                size=50,
                progress=1.0,
                status="completed",
                first_seen=now,
                last_seen=now,
                completed_at=now,
            )
        )
        db.commit()
        active = [
            {
                "id": "hash",
                "title": "Spider-Man.Brand.New.Day.2026.WEB-DL.1080p.mkv",
                "media_type": "movie",
                "tmdb_id": 8,
            }
        ]
        rows = downloads.completed(db, skip=active)

    assert rows == []


def test_pending_lists_requests_without_download(client):
    results = client.get("/api/search", params={"q": "Оппенгеймер"}).json()["results"]
    title_id = results[0]["title_id"]
    created = client.post(
        "/api/requests", json={"title_id": title_id, "target": "radarr"}
    )
    assert created.status_code == 201, created.text

    pending = client.get("/api/downloads/pending").json()
    assert [item["title"] for item in pending] == ["Оппенгеймер"]
    assert pending[0]["target"] == "radarr"
    assert pending[0]["media_type"] == "movie"


def test_request_plan_for_series_has_720p(client):
    payload = client.get("/api/requests/plan?media_type=tv").json()
    assert [item["id"] for item in payload["qualities"]] == ["720p", "1080p", "4k"]
    assert all(item["profile"] for item in payload["qualities"])


def test_qbittorrent_limits_require_configuration(client):
    from app.http import UpstreamError
    from app.services.qbittorrent import QBittorrentClient

    qb = QBittorrentClient()
    assert qb.limits() == {}
    try:
        qb.set_limits(download=15_000_000, upload=7_500_000)
    except UpstreamError:
        pass
    else:
        raise AssertionError("без настроек qBittorrent должен падать")


def test_ru_custom_format_uses_studio_markers(monkeypatch):
    import app.services.arr_profiles as module

    created = {}
    monkeypatch.setattr(module, "_get", lambda _service, _path: [])

    def fake_post(_service, _path, payload):
        created.update(payload)
        return {"id": 7, "name": payload["name"]}

    monkeypatch.setattr(module, "_post", fake_post)
    result = module.ensure_ru_format("sonarr")
    assert result["id"] == 7
    import re

    regex = created["specifications"][0]["fields"][0]["value"]
    for marker in ("LostFilm", "HDRezka", "RHS", "TVShows", "LE-Production", "MVO"):
        assert re.search(regex, f"Show {marker} 1080p"), marker


def test_duplicate_queue_records_do_not_break_history():
    from app.db import SessionLocal
    from app.services import downloads as service

    item = {
        "id": "same-download",
        "title": "Season pack",
        "media_type": "tv",
        "tmdb_id": 42,
        "progress": 0.1,
        "size": 100.0,
        "sizeleft": 90.0,
        "status": "downloading",
    }
    with SessionLocal() as db:
        service.sync_history(db, [item, dict(item), dict(item)])


def test_season_pack_is_one_item_with_episodes(monkeypatch):
    from app.services import downloads as service

    records = [
        {
            "downloadId": "ABC",
            "seriesId": 2,
            "seasonNumber": 2,
            "episodeId": 39,
            "title": "Season pack",
            "size": 100.0,
            "sizeleft": 50.0,
            "status": "downloading",
        },
        {
            "downloadId": "ABC",
            "seriesId": 2,
            "seasonNumber": 2,
            "episodeId": 40,
            "title": "Season pack",
            "size": 100.0,
            "sizeleft": 50.0,
            "status": "downloading",
        },
    ]
    monkeypatch.setattr(service, "_episode_numbers", lambda _sid: {39: 1, 40: 2})
    items = service.sonarr_items(records)
    assert len(items) == 1
    item = items[0]
    assert item["size"] == 100.0
    assert [episode["episode"] for episode in item["episodes"]] == [1, 2]
    assert item["season"] == 2


def test_ru_studios_roundtrip(client):
    data = client.get("/api/settings/downloads").json()
    assert "LostFilm" in data["ru_studios"]
    assert any(item["id"] == "RHS" for item in data["ru_studio_options"])

    patched = client.patch(
        "/api/settings/downloads",
        json={**data, "ru_studios": ["LostFilm", "Кубик"]},
    ).json()
    assert patched["ru_studios"] == ["LostFilm", "Кубик"]


def test_ru_regex_contains_selected_studio():
    import re

    from app.services.arr_profiles import ru_regex

    assert re.search(ru_regex(["Serbin"]), "Show Сербин 1080p") is None
    assert re.search(ru_regex(["Сербин"]), "Show Сербин 1080p")
    assert re.search(ru_regex([]), "Show MVO 1080p")


def test_goblin_studio_is_optional(client):
    import re

    from app.services.arr_profiles import ru_regex

    data = client.get("/api/settings/downloads").json()
    assert any(item["id"] == "Гоблин" for item in data["ru_studio_options"])
    assert "Гоблин" not in data["ru_studios"]
    assert re.search(ru_regex(["Гоблин"]), "Шрек (Гоблин) 5.1 AC3")
    assert re.search(ru_regex([]), "Шрек (Гоблин) 5.1 AC3") is None
    # базовый маркер AVO срабатывает независимо от студии
    assert re.search(ru_regex([]), "Шрек (Гоблин) 5.1 AC3 AVO")


def test_jellyfin_status_user_roundtrip(client):
    view = client.get("/api/settings/jellyfin/users").json()
    assert "users" in view and "selected" in view

    saved = client.post(
        "/api/settings/jellyfin/user", json={"user_id": "user-42"}
    ).json()
    assert saved["selected"] == "user-42"

    cleared = client.post(
        "/api/settings/jellyfin/user", json={"user_id": ""}
    ).json()
    assert cleared["selected"] == ""


def test_ru_regex_matches_bracketed_dub_marker():
    import re

    from app.services.arr_profiles import ru_regex

    regex = ru_regex([])
    assert re.search(regex, "Movie (2024) WEB-DL 1080p] [D]")
    assert re.search(regex, "Movie (2024) | D | WEB-DL")
    assert not re.search(regex, "Movie (2024) Dolby Vision WEB-DL 1080p")

    # Radarr перед сопоставлением вырезает «|» — проверяем название без них
    assert re.search(regex, "Harry Potter 4K HDR D")
    assert re.search(regex, "Harry Potter 4K HDR Д")
    assert re.search(regex, "Harry Potter 4K HDR D, A")
    assert not re.search(regex, "Harry Potter 4K HDR 3D")
    assert not re.search(regex, "Harry Potter WEB-DL 1080p")
    assert not re.search(regex, "Movie 2024 D-Day")


def test_ru_regex_matches_dub_markers():
    import re

    from app.services.arr_profiles import ru_regex

    regex = ru_regex([])
    # Dub/DVO/AVO/MVO засчитываются только рядом с русским языком
    assert re.search(regex, "Movie 2024 WEB-DL 1080p | Dub | RUS")
    assert re.search(regex, "Movie 2024 WEB-DL 1080p | DVO | Рус")
    assert not re.search(regex, "Movie 2024 WEB-DL 1080p | Dub | ENG")
    # Proxy A: другие языки помечены УКР/АНГЛ, значит ДБ/ПМ/МО — русские
    assert re.search(regex, "Movie 2024 WEB-DL 1080p | ДБ")
    assert re.search(regex, "Movie 2024 WEB-DL 1080p | ПМ")
    assert re.search(regex, "Movie 2024 WEB-DL 1080p | МО")
    # субтитры не считаются дорожкой
    assert not re.search(regex, "Movie 2024 WEB-DL 1080p | Sub Rus")
    assert not re.search(regex, "Movie 2024 WEB-DL 1080p")


def test_ru_regex_matches_nya_kira_dub():
    import re

    from app.services.arr_profiles import ru_regex

    regex = ru_regex([])
    # Nyaa: русские дубли от Kira выходят как «… Kira [SEV]»
    assert re.search(regex, "Howl's Moving Castle [2004] 1080p BDRip x265 DTS-HD MA 5.1 Kira [SEV]")
    assert re.search(regex, "My Neighbor Totoro [1988] 1080p BDRip x265 DTS-HD MA 2.0 Kira [SEV]")
    # имя персонажа без [SEV] — не маркер озвучки
    assert not re.search(regex, "Death Note Kira 1080p")


def test_ru_regex_matches_latin_license_marker():
    import re

    from app.services.arr_profiles import ru_regex

    regex = ru_regex([])
    assert re.search(regex, "Star.Wars.The.Last.Jedi.2017.Lic.BDRip.1080p.ExKinoRay")
    # итальянский релиз без русского маркера не должен проходить
    assert not re.search(
        regex,
        "Ponyo sulla scogliera (2008) [BluRay.1080p.x264.FLAC.ITA.JPN.AC3.ENG]",
    )


def test_ru_regex_single_voice_is_selectable():
    import re

    from app.services.arr_profiles import ru_regex

    # без типа AVO одноголосая не входит
    assert not re.search(ru_regex([], []), "Avatar (2009) BDRip 1080p | Одноголосый")
    # включили тип — ловим все формы
    single = ru_regex([], ["avo"])
    assert re.search(single, "Avatar (2009) BDRip 1080p | Одноголосый")
    assert re.search(single, "Avatar (2009) [одноголосая озвучка]")
    assert re.search(single, "Avatar (2009) | одноголосые")


def test_ru_regex_matches_dubbed_word():
    import re

    from app.services.arr_profiles import ru_regex

    regex = ru_regex([])
    # Tracker A пишет русский дубляж словом «Дублированный», а не «Дубляж»
    assert re.search(
        regex,
        "Мальчик и птица [Movie] [2023] [WEB-DL 1080p] [Дублированный, (JAP+SUB)]",
    )
    # «Профессиональный (JAP, ENG+SUB)» — японская и английская дорожки, не русская
    assert not re.search(
        regex, "My Neighbor Totoro [1080p] [Профессиональный (JAP, ENG+SUB)]"
    )


def test_parse_episode_variants():
    from app.services.downloads import parse_episode

    series, name, season, episode = parse_episode(
        "The.Lord.of.the.Rings.The.Rings.of.Power.S02E08.1080p"
    )
    assert series == "thelordoftheringstheringsofpower"
    assert name == "The Lord of the Rings The Rings of Power"
    assert (season, episode) == (2, 8)

    # сезон-пак: серии нет
    _, _, season, episode = parse_episode("Show.Name.S02.1080p")
    assert (season, episode) == (2, None)
    assert parse_episode("Просто фильм 2026") is None


def test_parse_episode_russian_release_names():
    from app.services.downloads import parse_episode

    # пакет русской раздачи
    assert parse_episode("СЕЗОН 1 (2022)") == ("", "СЕЗОН 1 (2022)", 1, None)
    # релиз назван по серии: «08 - Сплавленный»
    assert parse_episode("08 - Сплавленный") == ("", "08 - Сплавленный", None, 8)
    assert parse_episode("1917 2019 1080p") is None


def test_group_completed_merges_season_pack():
    from app.services import downloads

    def item(record_id: str, title: str, media_type: str, size: float) -> dict:
        return {
            "id": record_id,
            "title": title,
            "media_type": media_type,
            "tmdb_id": None,
            "size": size,
            "size_human": downloads.human_bytes(size),
            "completed_at": "2026-11-12T10:00:00",
            "source": "NoNaMe",
            "client": "qBittorrent",
            "status": "completed",
        }

    grouped = downloads.group_completed(
        None,
        [
            item("a", "Show.Name.S02E08.1080p", "tv", 100),
            item("b", "Show.Name.S02E07.1080p", "tv", 200),
            item("c", "Show.Name.S02.1080p", "tv", 300),
            item("m", "Movie.2026.1080p", "movie", 50),
        ],
    )

    assert len(grouped) == 2
    pack = grouped[0]
    assert pack["title"] == "Show Name"
    assert pack["season"] == 2
    # серии по порядку, пакет — последним
    assert [entry["episode"] for entry in pack["episodes"]] == [7, 8, 0]
    assert pack["size"] == 600
    assert pack["size_human"] == downloads.human_bytes(600)
    assert all(entry["size_human"] for entry in pack["episodes"])
    # у каждой серии свои данные для отдельной строки в раскрытии
    assert all(entry["progress"] == 1.0 for entry in pack["episodes"])
    assert all(entry["status"] == "completed" for entry in pack["episodes"])
    assert all(entry["source"] == "NoNaMe" for entry in pack["episodes"])
    assert all(entry["done_human"] == entry["size_human"] for entry in pack["episodes"])
    assert grouped[1]["title"] == "Movie.2026.1080p"


def test_group_completed_keeps_movies_apart():
    from app.services import downloads

    movies = [
        {
            "id": "1",
            "title": "Movie.2026.1080p",
            "media_type": "movie",
            "tmdb_id": 1,
            "size": 10,
            "completed_at": "2026-11-12T10:00:00",
        }
    ]
    assert downloads.group_completed(None, movies) == movies


def test_group_completed_takes_season_from_pack():
    from app.services import downloads

    def item(record_id: str, title: str, size: float, tmdb_id: int | None) -> dict:
        return {
            "id": record_id,
            "title": title,
            "media_type": "tv",
            "tmdb_id": tmdb_id,
            "size": size,
            "size_human": downloads.human_bytes(size),
            "completed_at": "2026-11-13T20:00:00",
            "source": None,
            "client": "qBittorrent",
            "status": "completed",
        }

    class FakeDb:
        def scalar(self, *args, **kwargs):
            return None

    grouped = downloads.group_completed(
        FakeDb(),
        [
            item("p", "СЕЗОН 1 (2022)", 1000, 84773),
            item("e1", "01 - Тень прошлого", 100, 84773),
            item("e2", "02 - По течению", 100, 84773),
        ],
    )

    # серии без номера сезона попали в сезон пакета
    assert len(grouped) == 1
    pack = grouped[0]
    assert pack["season"] == 1
    assert [entry["episode"] for entry in pack["episodes"]] == [1, 2, 0]
    assert pack["size"] == 1200


def test_ru_regex_ignores_english_dub():
    """Английское «Dub» без русского маркера — не русская озвучка."""
    import re

    from app.services.arr_profiles import ru_regex

    regex = ru_regex([])

    # Nyaa/аниме: «[Dub - Japanese, English, Arabic]» — это не наш дубляж
    assert not re.search(
        regex,
        "[TekkenQ8] Kiki's Delivery Service (1989) [BD 1080p] "
        "[Dub - Japanese , English , Arabic] [Multiple Subtitle , Arabic]",
    )
    # «DUB» рядом с RUSSIAN по-прежнему считается
    assert re.search(regex, "Шрек 2001 DUB, Sub HEVC BDRip 1080p - RUSSIAN")
    # «RUS DUB» и «Дубляж» тоже
    assert re.search(regex, "Movie 2024 RUS DUB 1080p")
    assert re.search(regex, "Movie 2024 Дубляж 1080p")
