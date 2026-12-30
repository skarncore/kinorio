from __future__ import annotations

from datetime import timedelta

from app.models import MediaRequest, PackDownload, SeriesFollow, Title, User
from app.utils import utcnow

GIB = 1024**3


class FakeSettings:
    is_mock = False
    default_user_id = "u1"


class FakeTorrents:
    """qBittorrent: после add появляется торрент с файлами пака."""

    enabled = True

    def __init__(self, files: list[dict] | None = None) -> None:
        self.files_list = files or []
        self.map: dict[str, dict] = {}
        self.added: list[tuple[str, bool, str | None]] = []
        self.save_paths: list[str | None] = []
        self.priorities: list[tuple[str, list[int]]] = []
        self.started: list[str] = []
        self.removed: list[tuple[str, bool]] = []

    def torrents(self) -> dict[str, dict]:
        return dict(self.map)

    def torrent(self, torrent_hash: str) -> dict | None:
        return self.map.get(torrent_hash)

    def add(
        self,
        url: str,
        *,
        paused: bool = True,
        category: str | None = None,
        save_path: str | None = None,
    ) -> str | None:
        self.added.append((url, paused, category))
        self.save_paths.append(save_path)
        self.map["abc123"] = {
            "hash": "abc123",
            "name": "The.Lord.of.the.Rings.Trilogy.2001-2003.1080p.BluRay",
            "progress": 0.0,
            "state": "pausedDL",
            "content_path": "/downloads/The.Lord.of.the.Rings.Trilogy",
            "save_path": "/downloads",
        }
        return "abc123"

    def files(self, _torrent_hash: str) -> list[dict]:
        return self.files_list

    def set_file_priorities(self, torrent_hash: str, indices: list[int]) -> None:
        self.priorities.append((torrent_hash, indices))

    def start(self, torrent_hash: str) -> None:
        self.started.append(torrent_hash)

    def remove(self, torrent_hash: str, *, delete_files: bool = False) -> None:
        self.removed.append((torrent_hash, delete_files))
        self.map.pop(torrent_hash, None)


class FakeRadarr:
    enabled = True

    def __init__(self, info: dict | None = None, queue: list[dict] | None = None) -> None:
        self.info = info if info is not None else {"id": 7, "hasFile": False}
        self.queue_records = list(queue or [])
        self.items: list[dict] = []
        self.imported: list[list[dict]] = []
        self.profile = {
            "items": [
                {"quality": {"name": "Bluray-1080p", "resolution": 1080}, "allowed": True}
            ]
        }

    def movie_info(self, _tmdb_id: int) -> dict | None:
        return self.info

    def queue(self) -> list[dict]:
        return self.queue_records

    def quality_profile(self, _profile_id: int) -> dict:
        return self.profile

    def manual_import_candidates(self, _folder: str, _movie_id: int) -> list[dict]:
        return self.items

    def manual_import(self, files: list[dict]) -> dict:
        self.imported.append(files)
        return {}


def _movie_title() -> Title:
    return Title(
        tmdb_id=120,
        media_type="movie",
        title="Властелин колец: Братство Кольца",
        original_title="The Lord of the Rings: The Fellowship of the Ring",
        year=2001,
    )


def _pack_options() -> list[dict]:
    return [
        {
            "title": "The.Lord.of.the.Rings.Trilogy.2001-2003.1080p.BluRay",
            "download_url": "http://prowlarr/1",
            "indexer": "Tracker A",
            "size": 30 * GIB,
            "seeders": 5,
        }
    ]


def _pack_rows() -> list[dict]:
    return [
        {
            "title": "The.Lord.of.the.Rings.Trilogy.2001-2003.1080p.BluRay",
            "size": 30 * GIB,
            "seeders": 3,
            "indexer": "Tracker A",
            "downloadUrl": "http://prowlarr/1",
        },
        {
            "title": "The.Lord.of.the.Rings.Trilogy.2001-2003.1080p.BluRay.Tracker B",
            "size": 25 * GIB,
            "seeders": 99,
            "indexer": "Tracker B",
            "downloadUrl": "http://prowlarr/2",
        },
        {
            "title": "The.Lord.of.the.Rings.2001.1080p.BluRay",
            "size": 20 * GIB,
            "seeders": 50,
            "indexer": "Tracker A",
            "downloadUrl": "http://prowlarr/3",
        },
        {
            "title": "The.Lord.of.the.Rings.Trilogy.2001-2003.2160p",
            "size": 90 * GIB,
            "seeders": 9,
            "indexer": "Tracker A",
            "downloadUrl": "http://prowlarr/4",
        },
        {
            "title": "The.Lord.of.the.Rings.Trilogy.Remux.2001-2003.1080p",
            "size": 300 * GIB,
            "seeders": 9,
            "indexer": "Tracker A",
            "downloadUrl": "http://prowlarr/5",
        },
    ]


def test_is_pack_detects_collections():
    from app.services.packs import is_pack

    assert is_pack("The.Lord.of.the.Rings.Trilogy.2001-2003.1080p.BluRay")
    assert is_pack("Harry.Potter.Collection.2001-2011.2160p")
    assert is_pack("Властелин колец: Трилогия")
    assert is_pack("Alien.Quadrilogy.Box.Set")
    assert not is_pack("The.Lord.of.the.Rings.2001.1080p.BluRay")


def test_pick_file_matches_title_and_year():
    from app.services.packs import pick_file

    files = [
        {
            "index": 0,
            "name": "Trilogy/The.Fellowship.of.the.Ring.2001.Extended.1080p.mkv",
            "size": 18 * GIB,
        },
        {
            "index": 1,
            "name": "Trilogy/The.Two.Towers.2002.Extended.1080p.mkv",
            "size": 19 * GIB,
        },
        {
            "index": 2,
            "name": "Trilogy/The.Return.of.the.King.2003.Extended.1080p.mkv",
            "size": 20 * GIB,
        },
        {"index": 3, "name": "Trilogy/sample.mkv", "size": 50 * 1024**2},
        {"index": 4, "name": "Trilogy/poster.jpg", "size": 1024},
    ]

    assert pick_file(files, _movie_title()) == (
        0,
        "Trilogy/The.Fellowship.of.the.Ring.2001.Extended.1080p.mkv",
    )


def test_pick_file_needs_year_and_full_title():
    from app.services.packs import pick_file

    # без года файл не считаем нужным фильмом
    files = [{"index": 0, "name": "The.Fellowship.of.the.Ring.1080p.mkv", "size": GIB}]
    assert pick_file(files, _movie_title()) is None

    # чужой фильм трилогии не подходит
    files = [{"index": 1, "name": "The.Two.Towers.2002.1080p.mkv", "size": GIB}]
    assert pick_file(files, _movie_title()) is None

    # название без общего префикса коллекции — тоже годится
    files = [{"index": 0, "name": "Fellowship.of.the.Ring.2001.mkv", "size": GIB}]
    assert pick_file(files, _movie_title()) == (0, "Fellowship.of.the.Ring.2001.mkv")


def test_pack_file_reject_catches_ts_and_low_bitrate():
    from app.services.packs import _pack_file_reject

    junk = [{"index": 0, "name": "Clayface.2026.TS.mp4", "size": 1_600_000_000}]
    assert "мусорный маркер" in _pack_file_reject(junk, junk[0]["name"], "1080p", 100)

    low = [{"index": 0, "name": "Мой сосед Тоторо.mp4", "size": 1_120_000_000}]
    assert "битрейт" in _pack_file_reject(low, low[0]["name"], "1080p", 86)

    good = [{"index": 0, "name": "My.Neighbor.Totoro.1988.1080p.BDRip.mkv",
             "size": 6_000_000_000}]
    assert _pack_file_reject(good, good[0]["name"], "1080p", 86) is None

    # без длительности битрейт не проверяем
    assert _pack_file_reject(low, low[0]["name"], "1080p", None) is None


def test_series_pack_manual_import_maps_episodes(db, monkeypatch):
    """Сборник сериала: файлы уходят в Sonarr ManualImport по эпизодам."""
    from app.services import packs

    class FakeSonarr:
        def __init__(self) -> None:
            self.files: list[dict] = []

        def manual_import_candidates(self, folder: str, series_id: int):
            return [
                {
                    "path": "/downloads/BB/S01E01.mkv",
                    "series": {"id": 11},
                    "episodes": [{"id": 101}],
                    "quality": {"quality": {"id": 7, "name": "Bluray-1080p"}},
                    "languages": [],
                    "releaseGroup": "LostFilm",
                },
                {
                    "path": "/downloads/BB/other.mkv",
                    "series": {"id": 99},
                    "episodes": [{"id": 1}],
                },
            ]

        def manual_import(self, files: list[dict]) -> dict:
            self.files = files
            return {}

        def series_detail(self, _series_id: int) -> dict:
            return {"originalLanguage": {"id": 1, "name": "English"}}

    class FakeClient:
        def torrent(self, _hash: str):
            return {"content_path": "/downloads/BB", "save_path": "/downloads"}

    title = Title(
        id="t-bb", tmdb_id=1396, media_type="tv", title="Breaking Bad", year=2008
    )
    db.add(title)
    db.commit()
    row = PackDownload(
        title_id=title.id,
        tmdb_id=1396,
        torrent_hash="abc",
        torrent_name="Breaking Bad S01-S05",
        kind="series",
        status="importing",
    )
    db.add(row)
    db.commit()

    son = FakeSonarr()
    packs._import_series(db, row, FakeClient(), son, 11)

    assert len(son.files) == 1
    assert son.files[0]["seriesId"] == 11
    assert son.files[0]["episodeIds"] == [101]
    # язык из имени не распознан — берём оригинальный язык сериала
    assert son.files[0]["languages"] == [{"id": 1, "name": "English"}]


def test_consider_series_uses_pack_when_sonarr_has_nothing(db, monkeypatch):
    from app.services import packs

    class FakeSonarr:
        enabled = True

        def find_by_tmdb(self, _tmdb: int):
            return 11

        def episodes(self, _series_id: int):
            return [{"monitored": True, "hasFile": False}]

        def queue(self):
            return []

    class FakeClient:
        enabled = True

    calls: list[str] = []

    def fake_start(db_, request_, title_, options, *, client=None):
        calls.append(title_.title)
        return True

    monkeypatch.setattr(packs, "sonarr", lambda: FakeSonarr())
    monkeypatch.setattr(
        packs, "series_candidates", lambda *a, **k: [{"title": "BB S01-S05"}]
    )
    monkeypatch.setattr(packs, "start_series", fake_start)

    title = Title(
        id="t-bb2", tmdb_id=1396, media_type="tv", title="Breaking Bad", year=2008
    )
    db.add(title)
    db.commit()
    request = MediaRequest(
        title_id=title.id, target="sonarr", quality="1080p", status="searching"
    )
    db.add(request)
    db.commit()

    assert packs._consider_series(db, title, client=FakeClient(), request=request) is True
    assert calls == ["Breaking Bad"]


def test_start_series_skips_recently_cancelled_pack(db):
    """Удалённый вручную дубль не должен возвращаться на следующем опросе."""
    from app.services import packs

    title = Title(
        id="t-bb3", tmdb_id=1396, media_type="tv", title="Breaking Bad", year=2008
    )
    db.add(title)
    db.commit()
    db.add(
        PackDownload(
            title_id=title.id,
            tmdb_id=1396,
            torrent_hash="8f165de6",
            torrent_name="Во все тяжкие / Breaking Bad [S01-05] (2008-2013) [1080p]",
            kind="series",
            status="cancelled",
        )
    )
    db.commit()

    client = FakeTorrents(files=[{"index": 0, "name": "S01E01.mkv", "size": 1 * GIB}])
    options = [
        {
            "title": "Во все тяжкие / Breaking Bad [S01-05] (2008-2013) [1080p]",
            "download_url": "http://proxy-a/1",
            "size": 50 * GIB,
            "seeders": 48,
            "indexer": "Proxy A",
        },
        {
            "title": "Breaking Bad (2008) S01-S05 [1080p]",
            "download_url": "http://proxy-a/2",
            "size": 31 * GIB,
            "seeders": 32,
            "indexer": "Proxy A",
        },
    ]

    assert packs.start_series(db, None, title, options, client=client) is True
    assert [item[0] for item in client.added] == ["http://proxy-a/2"]


def test_start_series_direct_saves_to_library_folder(db):
    """Сериал без Sonarr качается сразу в папку медиатеки."""
    from app.services import packs

    title = Title(id="t-cv", tmdb_id=197407, media_type="tv", title="Цветняшки", year=2021)
    db.add(title)
    db.commit()
    client = FakeTorrents(files=[{"index": 0, "name": "S01E01.mkv", "size": 1 * GIB}])
    options = [
        {
            "title": "Цветняшки (2021) S01-S01 [1080p]",
            "download_url": "http://proxy-a/cv",
            "size": 10 * GIB,
            "seeders": 12,
            "indexer": "Proxy A",
        }
    ]

    assert (
        packs.start_series(
            db,
            None,
            title,
            options,
            client=client,
            direct_path="/media/TV/Цветняшки (2021)",
        )
        is True
    )
    row = db.query(PackDownload).one()
    assert row.kind == "series_direct"
    assert row.file_path == "/media/TV/Цветняшки (2021)"
    assert client.save_paths == ["/media/TV/Цветняшки (2021)"]
    assert client.started == ["abc123"]


def test_direct_series_completion_keeps_files_and_refreshes_jellyfin(db, monkeypatch):
    from app.services import packs

    title = Title(id="t-cv2", tmdb_id=197407, media_type="tv", title="Цветняшки", year=2021)
    db.add(title)
    db.commit()
    row = PackDownload(
        title_id=title.id,
        tmdb_id=197407,
        torrent_hash="abc123",
        torrent_name="Цветняшки (2021) S01-S01 [1080p]",
        kind="series_direct",
        file_path="/media/TV/Цветняшки (2021)",
        status="downloading",
    )
    db.add(row)
    db.commit()
    client = FakeTorrents()
    client.map["abc123"] = {"hash": "abc123", "progress": 1.0, "state": "uploading"}
    refreshed: list[bool] = []
    sent: list[tuple[str, str, dict]] = []

    class FakeJellyfin:
        def refresh_library(self) -> None:
            refreshed.append(True)

    monkeypatch.setattr(packs, "jellyfin", lambda: FakeJellyfin())
    monkeypatch.setattr(
        packs.notify,
        "send",
        lambda *a, **kw: sent.append((kw["kind"], kw["text"], kw["payload"])),
    )

    assert packs._advance_series_direct(db, row, client) == 1
    db.refresh(row)
    assert row.status == "imported"
    assert client.removed == [("abc123", False)]
    assert refreshed == [True]
    assert sent[0][0] == "download_done"
    assert sent[0][2]["media_type"] == "tv"


def test_manual_release_download_route_starts_direct_for_series_without_sonarr(
    client, db, monkeypatch
):
    """Ручной выбор релиза для «Цветняшек» без TVDB не требует Sonarr."""
    from app.config import get_settings
    from app.services import packs, release_checks
    from app.services import sonarr as sonarr_module

    monkeypatch.setattr(get_settings(), "sonarr_root_folder", "/media/TV")
    title = Title(id="t-cv3", tmdb_id=197407, media_type="tv", title="Цветняшки", year=2021)
    db.add(title)
    db.commit()
    payload = {
        "title": "Цветняшки (2021) S01-S01 [1080p]",
        "indexer": "Tracker A (proxy)",
        "size_bytes": 10 * GIB,
        "seeders": 50,
        "download_url": "http://prowlarr/cv",
        "releases": [
            {
                "title": "Цветняшки (2021) S01-S01 [1080p]",
                "indexer": "Tracker A (proxy)",
                "size_bytes": 10 * GIB,
                "seeders": 50,
                "download_url": "http://prowlarr/cv",
            }
        ],
    }
    monkeypatch.setattr(release_checks, "cached_check", lambda *a, **k: payload)

    class FakeSonarr:
        enabled = False

    monkeypatch.setattr(sonarr_module, "sonarr", lambda: FakeSonarr())
    started: list[dict] = []

    def fake_start(db_session, request, title_obj, options, *, client=None, direct_path=None):
        started.append(
            {
                "tmdb_id": title_obj.tmdb_id,
                "options": options,
                "direct_path": direct_path,
            }
        )
        return True

    monkeypatch.setattr(packs, "start_series", fake_start)
    response = client.post(
        "/api/titles/197407/release/download?media_type=tv",
        json={"title": "Цветняшки (2021) S01-S01 [1080p]", "indexer": "Tracker A (proxy)"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["direct"] is True
    assert started[0]["direct_path"] == "/media/TV/Цветняшки (2021)"
    assert started[0]["options"][0]["download_url"] == "http://prowlarr/cv"


def test_manual_release_download_route_uses_sonarr_when_present(client, db, monkeypatch):
    from app.services import packs, release_checks
    from app.services import sonarr as sonarr_module

    title = Title(id="t-sl", tmdb_id=219266, media_type="tv", title="Sealook", year=2022)
    db.add(title)
    db.commit()
    payload = {
        "title": "Sealook (2022) S01-S01 [1080p] [Подобные]",
        "indexer": "Tracker B (proxy)",
        "size_bytes": 3 * GIB,
        "seeders": 9,
        "download_url": "http://prowlarr/sl",
        "releases": [],
    }
    monkeypatch.setattr(release_checks, "cached_check", lambda *a, **k: payload)

    class FakeSonarr:
        enabled = True

        def find_by_tmdb(self, tmdb_id):
            return 28

        def find_by_tvdb(self, tvdb_id):
            return None

    monkeypatch.setattr(sonarr_module, "sonarr", lambda: FakeSonarr())
    started: list[dict] = []

    def fake_start(db_session, request, title_obj, options, *, client=None, direct_path=None):
        started.append({"direct_path": direct_path, "options": options})
        return True

    monkeypatch.setattr(packs, "start_series", fake_start)
    response = client.post(
        "/api/titles/219266/release/download?media_type=tv",
        json={"title": "Sealook (2022) S01-S01 [1080p] [Подобные]", "indexer": "Tracker B (proxy)"},
    )
    assert response.status_code == 200
    assert response.json()["direct"] is False
    assert started[0]["direct_path"] is None


def test_wait_torrent_uses_hash_not_name():
    """5.x: имя внутри .torrent не совпадает с названием раздачи."""
    from app.services import packs

    class Client:
        def torrents(self):
            return {"deadbeef": {"hash": "deadbeef", "name": "Breaking Bad_ [tahiy]"}}

    torrent = packs._wait_torrent(
        Client(),
        set(),
        "Breaking Bad (2008) S01-S62 [1080p] [Профессиональный многоголосый]",
        torrent_hash="DEADBEEF",
    )

    assert torrent is not None
    assert torrent["hash"] == "deadbeef"


def test_series_candidates_skips_foreign_release(monkeypatch):
    """Поиск по «12 12 12» цеплял чужой релиз «Табакошка / Yani Neko»."""
    from app.services import packs
    from app.services import prowlarr as prowlarr_module

    class FakeProwlarr:
        def releases(self, *_args, **_kwargs):
            return [
                {
                    "title": "Табакошка | Yani Neko | Chainsmoker Cat [TV] [1-12 из 12] [2026] "
                    "[комедия] [WEBRip] [1080p] [Дублированный]",
                    "size": 8 * GIB,
                    "seeders": 10,
                    "indexer": "Tracker A",
                    "downloadUrl": "http://prowlarr/foreign",
                },
                {
                    "title": "12 12 12 [S01E01-02 of 08] (2026) WEB-DL 1080p | HDrezka Studio "
                    "[Дублированный]",
                    "size": 10 * GIB,
                    "seeders": 5,
                    "indexer": "Tracker B TV",
                    "downloadUrl": "http://prowlarr/right",
                },
            ]

    monkeypatch.setattr(prowlarr_module, "prowlarr", lambda: FakeProwlarr())
    title = Title(
        id="t-121212",
        tmdb_id=254630,
        media_type="tv",
        title="12 12 12",
        original_title="12 12 12",
        year=2026,
    )

    found = packs.series_candidates(title, quality="1080p")

    assert [item["download_url"] for item in found] == ["http://prowlarr/right"]


def test_release_matches_title_uses_original_title():
    """Русское имя в базе, латинское в релизе — совпадение по original_title."""
    from app.services import packs

    title = Title(
        id="t-got", tmdb_id=1399, media_type="tv", title="Игра престолов",
        original_title="Game of Thrones", year=2011,
    )

    assert packs._release_matches_title("Game of Thrones (2011) S08E01-E06 [1080p]", title)
    assert packs._release_matches_title("Игра престолов / Game of Thrones [S08] (2019)", title)
    assert not packs._release_matches_title("Табакошка | Yani Neko [1-12 из 12]", title)


def test_release_matches_title_allows_shortened_subtitle():
    """Релиз RoP обрезает подзаголовок, но это тот же сериал."""
    from app.services import packs

    title = Title(
        id="t-rop", tmdb_id=84773, media_type="tv",
        title="Властелин колец: Кольца Власти",
        original_title="The Lord of the Rings: The Rings of Power", year=2022,
    )

    assert packs._release_matches_title(
        "The Lord of the Rings (2022) S01-S02 [1080p] [Дублированный]", title
    )
    assert not packs._release_matches_title("The Hobbit (2012) [1080p] [Дублированный]", title)


def test_release_matches_title_rejects_longer_series_title():
    """«Гордость» не должна цеплять «Гордость и предубеждение»."""
    from app.services import packs

    title = Title(
        id="t-pride", tmdb_id=317336, media_type="tv",
        title="Гордость", original_title="Гордость", year=2026,
    )
    wrong = (
        "Гордость и предубеждение / Pride and Prejudice / S1E1-6 of 6 (Эйрос Лин) "
        "[2026, драма, мелодрама, WEB-DL 1080p] "
        "[Dub|Videofilm Int., HDrezka + MVO|HDrezka, RHS, LostFilm, TVShows]"
    )
    right = (
        "Гордость / Сезон: 1 / Серии: 1-8 из 8 (Сергей Арутюнян) "
        "[2026, Комедия, мелодрама, WEBRip 1080p]"
    )

    assert not packs._release_matches_title(wrong, title)
    assert packs._release_matches_title(right, title)


def test_release_seasons_parses_ranges():
    from app.services import packs

    assert packs._release_seasons("Breaking Bad (2008) S01-S05 [1080p]") == {1, 2, 3, 4, 5}
    assert packs._release_seasons("The Lord of the Rings (2022) S01-S02 [1080p]") == {1, 2}
    assert packs._release_seasons("12 12 12 / Сезон: 1 / Серии: 1-2 из 8") == {1}
    assert packs._release_seasons("Во все тяжкие / Breaking Bad [S01-05] (2008-2013)") == {
        1, 2, 3, 4, 5,
    }
    assert packs._release_seasons("Cyberpunk: Edgerunners (2022) S01E01-E10 [1080p]") == {1}
    assert packs._release_seasons(
        "Киберпанк: Бегущие по краю | Cyberpunk: Edgerunners [ONA] [1-10 из 10] [2022]"
    ) == {1}
    assert packs._release_seasons(
        "Игра престолов / Game of Thrones / Сезоны 1-8(8) 1-73 из 73 серий"
    ) == {1, 2, 3, 4, 5, 6, 7, 8}
    assert packs._release_seasons("Небесный замок Лапута (1986) [1080p]") is None


def test_series_candidates_skips_complete_seasons(monkeypatch):
    """S01-S02 не качаем, если на диске есть оба сезона, а не хватает S03."""
    from app.services import packs
    from app.services import prowlarr as prowlarr_module

    class FakeProwlarr:
        def releases(self, *_args, **_kwargs):
            return [
                {
                    "title": "The Lord of the Rings (2022) S01-S02 [1080p] [Дублированный]",
                    "size": 55 * GIB,
                    "seeders": 49,
                    "indexer": "Proxy A",
                    "downloadUrl": "http://prowlarr/old",
                },
                {
                    "title": "The Lord of the Rings: The Rings of Power (2022) S03 [1080p] "
                    "[Дублированный]",
                    "size": 20 * GIB,
                    "seeders": 10,
                    "indexer": "Proxy A",
                    "downloadUrl": "http://prowlarr/new",
                },
            ]

    monkeypatch.setattr(prowlarr_module, "prowlarr", lambda: FakeProwlarr())
    title = Title(
        id="t-rop2", tmdb_id=84773, media_type="tv",
        title="Властелин колец: Кольца Власти",
        original_title="The Lord of the Rings: The Rings of Power", year=2022,
    )

    found = packs.series_candidates(title, quality="1080p", missing_seasons={3})

    assert [item["download_url"] for item in found] == ["http://prowlarr/new"]


def test_release_episodes_parses_ranges():
    from app.services import packs

    assert packs._release_episodes("12 12 12 [S01E01-02 of 08] (2026)") == {(1, 1), (1, 2)}
    assert packs._release_episodes("Cyberpunk (2022) S01E01-E10 [1080p]") == {
        (1, number) for number in range(1, 11)
    }
    assert packs._release_episodes("12 12 12 / Сезон: 1 / Серии: 1-2 из 8") == {(1, 1), (1, 2)}
    assert packs._release_episodes("Breaking Bad (2008) S01-S05 [1080p]") is None


def test_series_candidates_skips_pack_of_downloaded_episodes(monkeypatch):
    """Пак S01E01-02 не нужен, если на диске они есть, а не хватает S01E03."""
    from app.services import packs
    from app.services import prowlarr as prowlarr_module

    class FakeProwlarr:
        def releases(self, *_args, **_kwargs):
            return [
                {
                    "title": "12 12 12 [S01E01-02 of 08] (2026) WEB-DL 1080p [Дублированный]",
                    "size": 2 * GIB,
                    "seeders": 62,
                    "indexer": "Tracker B TV",
                    "downloadUrl": "http://prowlarr/dup",
                },
                {
                    "title": "12 12 12 [S01E03 of 08] (2026) WEB-DL 1080p [Дублированный]",
                    "size": 1 * GIB,
                    "seeders": 5,
                    "indexer": "Tracker B TV",
                    "downloadUrl": "http://prowlarr/fresh",
                },
            ]

    monkeypatch.setattr(prowlarr_module, "prowlarr", lambda: FakeProwlarr())
    title = Title(
        id="t-121212b", tmdb_id=254630, media_type="tv",
        title="12 12 12", original_title="12 12 12", year=2026,
    )

    found = packs.series_candidates(
        title, quality="1080p", missing_seasons={1}, missing_episodes={1: {3}}
    )

    assert [item["download_url"] for item in found] == ["http://prowlarr/fresh"]


def test_quality_matches_rejects_cam_and_xvid():
    from app.services.packs import _quality_matches

    good = "My Neighbor Totoro (1988) [BDRip 1080p] [Дублированный]"
    assert _quality_matches(good, "1080p") is True

    assert _quality_matches("Ebenezer.2026.TS", "1080p") is False
    assert _quality_matches("Some.Movie.2026.HDCAM", "1080p") is False
    assert _quality_matches("Moj.sosed.Totoro.1988.XviD.BDRip", "1080p") is False
    assert _quality_matches("Some.Movie.2026.480p.BDRip", "1080p") is False
    assert _quality_matches("Some.Movie.2026.720p.BDRip", "1080p") is False
    assert _quality_matches("Some.Movie.2026.720p.BDRip", "720p") is True


def test_series_candidates_prefers_explicit_1080p_over_unlabelled(monkeypatch):
    """«Sweetpea S02E01-E06 [MVO]» без тега разрешения оказался SDTV .avi."""
    from app.services import packs
    from app.services import prowlarr as prowlarr_module

    class FakeProwlarr:
        def releases(self, *_args, **_kwargs):
            return [
                {
                    "title": "Sweetpea S02E01-E06 [MVO]",
                    "size": 4 * GIB,
                    "seeders": 169,
                    "indexer": "Tracker A",
                    "downloadUrl": "http://prowlarr/sdtv",
                },
                {
                    "title": "Дорогуша / Sweetpea / S2E1-6 of 6 [2026] [WEB-DL 1080p] [MVO]",
                    "size": 18 * GIB,
                    "seeders": 34,
                    "indexer": "Tracker B",
                    "downloadUrl": "http://prowlarr/hd",
                },
            ]

    monkeypatch.setattr(prowlarr_module, "prowlarr", lambda: FakeProwlarr())
    title = Title(
        id="t-sweetpea", tmdb_id=218347, media_type="tv",
        title="Дорогуша", original_title="Sweetpea", year=2024,
    )

    found = packs.series_candidates(title, quality="1080p", missing_seasons={2})

    assert found[0]["download_url"] == "http://prowlarr/hd"


def test_series_import_does_not_replace_1080p_with_sdtv(db):
    """Сериальный пак не должен заменять уже импортированные 1080p на SDTV."""
    from app.services import packs

    title = Title(id="t-sweetpea2", tmdb_id=218347, media_type="tv", title="Sweetpea", year=2024)
    db.add(title)
    db.commit()
    row = PackDownload(
        title_id=title.id,
        tmdb_id=218347,
        torrent_hash="sw",
        torrent_name="Sweetpea S02E01-E06 [MVO]",
        kind="series",
        status="importing",
    )
    db.add(row)
    db.commit()

    class FakeSonarr:
        def __init__(self) -> None:
            self.files: list[dict] = []
            self.removed: list[str] = []

        def manual_import_candidates(self, folder: str, _series_id: int):
            return [
                {
                    "path": f"{folder}/Sweetpea - S02E01 - Pilot SDTV.avi",
                    "series": {"id": 17},
                    "episodes": [{"id": 525}],
                    "quality": {"quality": {"name": "SDTV"}},
                    "languages": [{"name": "Russian"}],
                }
            ]

        def episodes(self, _series_id: int, *, include_files: bool = False):
            return [
                {
                    "id": 525,
                    "hasFile": True,
                    "episodeFile": {"quality": {"quality": {"name": "WEBDL-1080p"}}},
                }
            ]

        def quality_profile(self, _profile_id: int):
            return {
                "items": [
                    {"quality": {"name": "SDTV"}, "allowed": False},
                    {"quality": {"name": "WEBDL-1080p"}, "allowed": True},
                ]
            }

        def series_detail(self, _series_id: int):
            return {"id": 17, "qualityProfileId": 9}

        def manual_import(self, files: list[dict]) -> dict:
            self.files = files
            return {}

    class FakeClient:
        def torrent(self, _hash: str):
            return {"content_path": "/downloads/Sweetpea", "save_path": "/downloads"}

        def remove(self, torrent_hash: str, delete_files: bool = False) -> None:
            pass

    son = FakeSonarr()
    packs._import_series(db, row, FakeClient(), son, 17)

    assert son.files == []
    assert row.status == "failed"
    assert "SDTV" in (row.error or "")


def test_candidates_prefers_configured_priority_and_filters_size_quality(monkeypatch):
    from app.services import packs

    rows = [(row, "") for row in _pack_rows()]
    monkeypatch.setattr(packs.torznab, "movie_releases", lambda **_: rows)

    found = packs.candidates(_movie_title(), quality="1080p")

    assert [item["download_url"] for item in found] == [
        "http://prowlarr/1",
        "http://prowlarr/2",
    ]
    assert found[0]["indexer"] == "Tracker A"
    assert found[0]["size"] == 30 * GIB


def test_start_keeps_only_needed_file(db):
    from app.services import packs

    title = _movie_title()
    db.add(title)
    db.flush()
    request = MediaRequest(title_id=title.id, target="radarr", quality="1080p", status="searching")
    db.add(request)
    db.commit()

    client = FakeTorrents(
        files=[
            {"index": 0, "name": "Fellowship.of.the.Ring.2001.mkv", "size": 18 * GIB},
            {"index": 1, "name": "The.Two.Towers.2002.mkv", "size": 19 * GIB},
        ]
    )

    assert packs.start(db, request, title, _pack_options(), client=client) is True

    assert client.added == [("http://prowlarr/1", True, packs.PACK_CATEGORY)]
    assert client.priorities == [("abc123", [0])]
    assert client.started == ["abc123"]
    assert client.removed == []

    row = db.query(PackDownload).one()
    assert row.status == "downloading"
    assert row.torrent_hash == "abc123"
    assert row.file_path == "Fellowship.of.the.Ring.2001.mkv"
    assert row.indexer == "Tracker A"


def test_start_drops_pack_without_target_file(db):
    from app.services import packs

    title = _movie_title()
    db.add(title)
    db.flush()
    request = MediaRequest(title_id=title.id, target="radarr", quality="1080p", status="searching")
    db.add(request)
    db.commit()

    client = FakeTorrents(files=[{"index": 0, "name": "The.Two.Towers.2002.mkv", "size": 19 * GIB}])

    assert packs.start(db, request, title, _pack_options(), client=client) is False

    assert client.removed == [("abc123", True)]
    assert client.started == []
    row = db.query(PackDownload).one()
    assert row.status == "failed"


def _seed_request(db) -> tuple[Title, MediaRequest]:
    db.add(User(id="u1", name="Test"))
    title = _movie_title()
    db.add(title)
    db.flush()
    request = MediaRequest(
        title_id=title.id,
        target="radarr",
        quality="1080p",
        status="searching",
        created_at=utcnow() - timedelta(minutes=5),
    )
    db.add(request)
    db.commit()
    return title, request


def test_consider_due_removes_orphan_pack_torrents(monkeypatch):
    from app.services import packs

    client = FakeTorrents()
    client.map["orphan"] = {"hash": "orphan", "category": packs.PACK_CATEGORY}
    monkeypatch.setattr(packs, "get_settings", lambda: FakeSettings())
    monkeypatch.setattr(packs, "qbittorrent", lambda: client)
    monkeypatch.setattr(packs, "radarr", lambda: FakeRadarr())

    assert packs.consider_due() == 0
    assert client.removed == [("orphan", True)]


def test_consider_due_skips_when_radarr_already_downloading(db, monkeypatch):
    from app.services import packs

    _seed_request(db)
    searched: list[int] = []
    monkeypatch.setattr(packs, "get_settings", lambda: FakeSettings())
    monkeypatch.setattr(packs, "qbittorrent", lambda: FakeTorrents())
    monkeypatch.setattr(packs, "radarr", lambda: FakeRadarr(queue=[{"movieId": 7}]))
    monkeypatch.setattr(packs, "candidates", lambda *args, **kwargs: searched.append(1) or [])

    assert packs.consider_due() == 0
    assert searched == []


def test_consider_due_skips_when_file_already_in_library(db, monkeypatch):
    from app.services import packs

    _seed_request(db)
    monkeypatch.setattr(packs, "get_settings", lambda: FakeSettings())
    monkeypatch.setattr(packs, "qbittorrent", lambda: FakeTorrents())
    monkeypatch.setattr(packs, "radarr", lambda: FakeRadarr(info={"id": 7, "hasFile": True}))
    monkeypatch.setattr(
        packs, "candidates", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError)
    )

    assert packs.consider_due() == 0


def test_consider_due_marks_empty_search(db, monkeypatch):
    from app.services import packs

    _seed_request(db)
    monkeypatch.setattr(packs, "get_settings", lambda: FakeSettings())
    monkeypatch.setattr(packs, "qbittorrent", lambda: FakeTorrents())
    monkeypatch.setattr(packs, "radarr", lambda: FakeRadarr())
    monkeypatch.setattr(packs, "candidates", lambda *args, **kwargs: [])

    assert packs.consider_due() == 0
    row = db.query(PackDownload).one()
    assert row.status == "empty"


def test_consider_due_starts_pack_download(db, monkeypatch):
    from app.services import packs

    _seed_request(db)
    client = FakeTorrents(
        files=[{"index": 0, "name": "Fellowship.of.the.Ring.2001.mkv", "size": 18 * GIB}]
    )
    monkeypatch.setattr(packs, "get_settings", lambda: FakeSettings())
    monkeypatch.setattr(packs, "qbittorrent", lambda: client)
    monkeypatch.setattr(packs, "radarr", lambda: FakeRadarr())
    monkeypatch.setattr(packs, "candidates", lambda *args, **kwargs: _pack_options())

    assert packs.consider_due() == 1

    row = db.query(PackDownload).one()
    assert row.status == "downloading"
    assert row.torrent_hash == "abc123"
    assert row.file_path == "Fellowship.of.the.Ring.2001.mkv"


def test_poll_downloads_then_imports_to_radarr(db, monkeypatch):
    from app.services import packs

    _title, request = _seed_request(db)
    db.add(
        PackDownload(
            request_id=request.id,
            title_id=request.title_id,
            tmdb_id=120,
            torrent_hash="abc123",
            torrent_name="The.Lord.of.the.Rings.Trilogy.1080p",
            file_index=0,
            file_path="Fellowship.of.the.Ring.2001.mkv",
            status="downloading",
        )
    )
    db.commit()

    client = FakeTorrents(files=[{"index": 0, "name": "Fellowship.of.the.Ring.2001.mkv"}])
    client.map["abc123"] = {
        "hash": "abc123",
        "name": "The.Lord.of.the.Rings.Trilogy.1080p",
        "progress": 1.0,
        "state": "uploading",
        "content_path": "/downloads/The.Lord.of.the.Rings.Trilogy",
        "save_path": "/downloads",
    }
    arr = FakeRadarr(info={"id": 7, "hasFile": False})
    arr.items = [
        {
            "path": ("/downloads/The.Lord.of.the.Rings.Trilogy/Fellowship.of.the.Ring.2001.mkv"),
            "quality": {"quality": {"id": 7}},
            "languages": [{"id": 2}],
            "releaseGroup": "GROUP",
        }
    ]
    notices: list[tuple[str, str]] = []
    monkeypatch.setattr(packs, "get_settings", lambda: FakeSettings())
    monkeypatch.setattr(packs, "qbittorrent", lambda: client)
    monkeypatch.setattr(packs, "radarr", lambda: arr)
    monkeypatch.setattr(
        packs.notify, "send", lambda *a, **kw: notices.append((kw["kind"], kw["text"]))
    )

    assert packs.poll() == 1
    assert arr.imported == [
        [
            {
                "path": (
                    "/downloads/The.Lord.of.the.Rings.Trilogy/Fellowship.of.the.Ring.2001.mkv"
                ),
                "movieId": 7,
                "quality": {"quality": {"id": 7}},
                "languages": [{"id": 2}],
                "releaseGroup": "GROUP",
            }
        ]
    ]
    assert db.query(PackDownload).one().status == "importing"
    assert notices == []

    # Radarr импортировал файл — загрузка закрывается, торрент убираем
    arr.info = {"id": 7, "hasFile": True}
    assert packs.poll() == 1

    db.expire_all()
    assert db.query(PackDownload).one().status == "imported"
    assert client.removed == [("abc123", True)]
    assert notices == [
        (
            "download_done",
            "✅ Добавлено в медиатеку: Властелин колец: Братство Кольца\n"
            "Fellowship.of.the.Ring.2001.mkv",
        )
    ]


def test_pack_import_replaces_guessed_720p_by_size(db, monkeypatch):
    """Раздача без тегов: Radarr поставил 720p, но 8.9 ГБ под 720p не бывает."""
    from app.services import packs

    _title, request = _seed_request(db)
    db.add(
        PackDownload(
            request_id=request.id,
            title_id=request.title_id,
            tmdb_id=120,
            torrent_hash="abc123",
            torrent_name="Howl's.Moving.Castle.2004",
            file_path="Howl's.Moving.Castle.2004.mkv",
            status="downloading",
        )
    )
    db.commit()

    client = FakeTorrents()
    client.map["abc123"] = {
        "hash": "abc123",
        "progress": 1.0,
        "state": "uploading",
        "content_path": "/downloads/Howl's.Moving.Castle.2004",
        "save_path": "/downloads",
    }
    arr = FakeRadarr(
        info={
            "id": 251,
            "hasFile": False,
            "runtime": 119,
            "qualityProfileId": 12,
        }
    )
    arr.profile = {
        "items": [
            {"quality": {"name": "WEBDL-1080p", "resolution": 1080}, "allowed": True},
            {"quality": {"name": "Bluray-1080p", "resolution": 1080}, "allowed": True},
        ]
    }
    arr.items = [
        {
            "path": "/downloads/Howl's.Moving.Castle.2004/Howl.mkv",
            "quality": {"quality": {"id": 5, "name": "WEBDL-720p"}},
            "size": 9_535_939_973,
            "languages": [],
            "releaseGroup": "CP",
        }
    ]
    monkeypatch.setattr(packs, "get_settings", lambda: FakeSettings())
    monkeypatch.setattr(packs, "qbittorrent", lambda: client)
    monkeypatch.setattr(packs, "radarr", lambda: arr)
    monkeypatch.setattr(packs.notify, "send", lambda *a, **kw: None)

    assert packs.poll() == 1
    assert arr.imported[0][0]["quality"]["quality"]["name"] == "Bluray-1080p"


def test_pack_import_uses_movie_original_language_when_unknown(db, monkeypatch):
    """Без movieId в GET язык из карточки фильма подставляем сами."""
    from app.services import packs

    _title, request = _seed_request(db)
    db.add(
        PackDownload(
            request_id=request.id,
            title_id=request.title_id,
            tmdb_id=120,
            torrent_hash="abc123",
            torrent_name="The.Lord.of.the.Rings.Trilogy.1080p",
            file_path="Fellowship.of.the.Ring.2001.mkv",
            status="downloading",
        )
    )
    db.commit()

    client = FakeTorrents()
    client.map["abc123"] = {
        "hash": "abc123",
        "progress": 1.0,
        "state": "uploading",
        "content_path": "/downloads/The.Lord.of.the.Rings.Trilogy",
        "save_path": "/downloads",
    }
    arr = FakeRadarr(
        info={
            "id": 7,
            "hasFile": False,
            "originalLanguage": {"id": 1, "name": "English"},
        }
    )
    arr.items = [
        {
            "path": "/downloads/The.Lord.of.the.Rings.Trilogy/Fellowship.mkv",
            "quality": {"quality": {"id": 7}},
            "languages": [{"id": 0, "name": "Unknown"}],
            "releaseGroup": "GROUP",
        }
    ]
    monkeypatch.setattr(packs, "get_settings", lambda: FakeSettings())
    monkeypatch.setattr(packs, "qbittorrent", lambda: client)
    monkeypatch.setattr(packs, "radarr", lambda: arr)
    monkeypatch.setattr(packs.notify, "send", lambda *a, **kw: None)

    assert packs.poll() == 1
    assert arr.imported[0][0]["languages"] == [{"id": 1, "name": "English"}]


def test_pack_import_keeps_parsed_languages(db, monkeypatch):
    from app.services import packs

    chosen = {
        "languages": [{"id": 2, "name": "Russian"}],
        "releaseGroup": "DLRip",
    }
    info = {"originalLanguage": {"id": 1, "name": "English"}}
    assert packs._import_languages(chosen, info) == [{"id": 2, "name": "Russian"}]
    assert packs._import_languages({"languages": []}, info) == [
        {"id": 1, "name": "English"}
    ]
    assert packs._import_languages({"languages": []}, None) == []


def test_poll_stops_pack_when_request_cancelled(db, monkeypatch):
    from app.services import packs

    _title, request = _seed_request(db)
    request.status = "cancelled"
    db.add(
        PackDownload(
            request_id=request.id,
            title_id=request.title_id,
            tmdb_id=120,
            torrent_hash="abc123",
            torrent_name="The.Lord.of.the.Rings.Trilogy.1080p",
            status="downloading",
        )
    )
    db.commit()

    client = FakeTorrents()
    client.map["abc123"] = {
        "hash": "abc123",
        "progress": 0.2,
        "state": "downloading",
        "content_path": "/downloads/The.Lord.of.the.Rings.Trilogy",
        "save_path": "/downloads",
    }
    monkeypatch.setattr(packs, "get_settings", lambda: FakeSettings())
    monkeypatch.setattr(packs, "qbittorrent", lambda: client)
    monkeypatch.setattr(packs, "radarr", lambda: FakeRadarr())
    monkeypatch.setattr(packs.notify, "send", lambda *a, **kw: None)

    assert packs.poll() == 1

    db.expire_all()
    row = db.query(PackDownload).one()
    assert row.status == "cancelled"
    assert client.removed == [("abc123", True)]


def test_poll_fails_when_torrent_disappeared(db, monkeypatch):
    from app.services import packs

    _title, request = _seed_request(db)
    db.add(
        PackDownload(
            request_id=request.id,
            title_id=request.title_id,
            tmdb_id=120,
            torrent_hash="gone",
            torrent_name="The.Lord.of.the.Rings.Trilogy.1080p",
            status="downloading",
        )
    )
    db.commit()

    monkeypatch.setattr(packs, "get_settings", lambda: FakeSettings())
    monkeypatch.setattr(packs, "qbittorrent", lambda: FakeTorrents())
    monkeypatch.setattr(packs, "radarr", lambda: FakeRadarr())
    monkeypatch.setattr(packs.notify, "send", lambda *a, **kw: None)

    assert packs.poll() == 1

    db.expire_all()
    row = db.query(PackDownload).one()
    assert row.status == "failed"
    assert "пропал" in row.error


def test_active_items_show_pack_progress(db, monkeypatch):
    from app.services import packs

    _title, request = _seed_request(db)
    db.add(
        PackDownload(
            request_id=request.id,
            title_id=request.title_id,
            tmdb_id=120,
            torrent_hash="abc123",
            torrent_name="The.Lord.of.the.Rings.Trilogy.1080p",
            indexer="Tracker A",
            status="downloading",
        )
    )
    db.commit()

    client = FakeTorrents()
    client.map["abc123"] = {
        "hash": "abc123",
        "name": "The.Lord.of.the.Rings.Trilogy.1080p",
        "size": 30 * GIB,
        "completed": 12 * GIB,
        "progress": 0.4,
        "dlspeed": 10 * 1024 * 1024,
        "eta": 1800,
        "state": "downloading",
    }
    monkeypatch.setattr(packs, "qbittorrent", lambda: client)

    items = packs.active_items(db)

    assert len(items) == 1
    item = items[0]
    assert item["title"] == "Властелин колец: Братство Кольца"
    assert item["tmdb_id"] == 120
    assert item["id"] == "abc123"
    assert item["progress"] == 0.4
    assert item["size"] == 30 * GIB
    assert item["sizeleft"] == 18 * GIB
    assert item["paused"] is False
    assert item["source"] == "Tracker A"
    assert item["client"] == "qBittorrent · пак"
    assert item["speed"] == 10 * 1024 * 1024
    assert item["eta_seconds"] == 1800
    assert item["status"] == "downloading"


def test_active_items_mark_paused(db, monkeypatch):
    from app.services import packs

    _title, request = _seed_request(db)
    db.add(
        PackDownload(
            request_id=request.id,
            title_id=request.title_id,
            tmdb_id=120,
            torrent_hash="abc123",
            status="downloading",
        )
    )
    db.commit()

    client = FakeTorrents()
    client.map["abc123"] = {
        "hash": "abc123",
        "size": 10 * GIB,
        "completed": 1 * GIB,
        "progress": 0.1,
        "state": "stoppedDL",
    }
    monkeypatch.setattr(packs, "qbittorrent", lambda: client)

    item = packs.active_items(db)[0]
    assert item["paused"] is True


def test_candidate_from_release_filters_packs():
    from app.services import packs

    good = {
        "title": "The.Lord.of.the.Rings.Trilogy.2001-2003.1080p",
        "download_url": "http://prowlarr/1",
        "size_bytes": 30 * GIB,
        "seeders": 5,
        "indexer": "Tracker B Movies",
    }
    candidate = packs.candidate_from_release(good, quality="1080p")
    assert candidate is not None
    assert candidate["download_url"] == "http://prowlarr/1"
    assert candidate["size"] == 30 * GIB

    assert (
        packs.candidate_from_release(
            {**good, "title": "The.Lord.of.the.Rings.2001.1080p"}, quality="1080p"
        )
        is None
    )
    assert packs.candidate_from_release({**good, "download_url": ""}, quality="1080p") is None
    assert (
        packs.candidate_from_release({**good, "size_bytes": 300 * GIB}, quality="1080p")
        is None
    )
    assert packs.candidate_from_release({**good, "seeders": 0}, quality="1080p") is None
    assert (
        packs.candidate_from_release(
            {**good, "title": "The.Lord.of.the.Rings.Trilogy.2001-2003.2160p"},
            quality="1080p",
        )
        is None
    )


def test_consider_request_preferred_force_starts_pack(db, monkeypatch):
    from app.services import packs

    _title, request = _seed_request(db)
    db.add(
        PackDownload(
            request_id=request.id,
            title_id=request.title_id,
            tmdb_id=120,
            torrent_hash="",
            status="empty",
            error="паков не найдено",
        )
    )
    db.commit()

    client = FakeTorrents(
        files=[{"index": 0, "name": "Fellowship.of.the.Ring.2001.mkv", "size": 18 * GIB}]
    )
    arr = FakeRadarr()
    monkeypatch.setattr(packs, "get_settings", lambda: FakeSettings())
    monkeypatch.setattr(packs, "qbittorrent", lambda: client)
    monkeypatch.setattr(packs, "radarr", lambda: arr)

    preferred = {
        "title": "The.Lord.of.the.Rings.Trilogy.2001-2003.1080p",
        "download_url": "http://prowlarr/1",
        "size": 30 * GIB,
        "seeders": 5,
        "indexer": "Tracker B Movies",
    }

    # без force свежая метка empty не даёт повторить
    assert packs.consider_request(request.id, preferred=preferred) is False
    assert client.added == []

    assert packs.consider_request(request.id, preferred=preferred, force=True) is True
    assert client.added == [("http://prowlarr/1", True, packs.PACK_CATEGORY)]
    assert client.started == ["abc123"]


def test_series_candidates_searches_by_original_title(monkeypatch):
    """Русское название индексаторы не находят: «Поднятие уровня в одиночку»
    давало 0, «Solo Leveling» — релизы. Год не передаём: сборник второго
    сезона выходит не в год премьеры."""
    from app.services import packs
    from app.services import prowlarr as prowlarr_module

    calls: list[tuple[str, int | None]] = []

    class FakeProwlarr:
        def releases(self, title, year, media_type="movie", **_kwargs):
            calls.append((title, year))
            if title != "Solo Leveling":
                return []
            return [
                {
                    "title": "Solo Leveling [TV] [1-12 из 12] [1080p] [Дублированный]",
                    "size": 20 * GIB,
                    "seeders": 7,
                    "indexer": "Tracker A",
                    "downloadUrl": "http://prowlarr/solo",
                }
            ]

    monkeypatch.setattr(prowlarr_module, "prowlarr", lambda: FakeProwlarr())
    title = Title(
        id="t-solo",
        tmdb_id=127532,
        media_type="tv",
        title="Solo Leveling: Поднятие уровня в одиночку",
        original_title="Solo Leveling",
        year=2024,
    )

    found = packs.series_candidates(title, quality="1080p")

    assert [item["download_url"] for item in found] == ["http://prowlarr/solo"]
    assert ("Solo Leveling", None) in calls


def test_release_seasons_reads_tv_marker():
    """«(ТВ-2)» — второй сезон, а не «первый по счёту»."""
    from app.services import packs

    name = (
        "Поднятие уровня в одиночку: Восстаньте из тени (ТВ-2) | Solo Leveling "
        "[TV] [1-13 из 13] [2025] [WEB-DL] [1080p] [Дублированный]"
    )
    assert packs._release_seasons(name) == {2}
    assert packs._release_episodes(name) == {(2, number) for number in range(1, 14)}
    assert packs._looks_like_series(name)

    season_one = (
        "Поднятие уровня в одиночку (ТВ-1) / Solo Leveling [TV] [12 из 12] [2024] "
        "[BDRip 1080p] [Дублированный]"
    )
    assert packs._release_seasons(season_one) == {1}


def test_series_candidates_skips_movies_and_ova(monkeypatch):
    """«Призрак в доспехах» есть и фильмом 1995, и OVA — их брать нельзя."""
    from app.services import packs
    from app.services import prowlarr as prowlarr_module

    class FakeProwlarr:
        def releases(self, title, year, media_type="movie", **_kwargs):
            if title != "The Ghost in the Shell":
                return []
            base = {
                "size": 17 * GIB,
                "seeders": 10,
                "indexer": "Tracker A",
            }
            return [
                {**base, "title": "Призрак в доспехах / Ghost in the Shell [Movie][1995] [Дублированный]", "downloadUrl": "movie"},
                {**base, "title": "Призрак в доспехах: У истоков [OVA+Special] [1-5 из 5] [Дублированный]", "downloadUrl": "ova"},
                {**base, "title": "The Ghost in the Shell [TV] [1-10 из 10] [Дублированный]", "downloadUrl": "series"},
            ]

    monkeypatch.setattr(prowlarr_module, "prowlarr", lambda: FakeProwlarr())
    title = Title(
        id="t-gits",
        tmdb_id=255358,
        media_type="tv",
        title="Призрак в доспехах",
        original_title="The Ghost in the Shell",
        year=2026,
    )

    found = packs.series_candidates(title, quality="1080p")

    assert [item["download_url"] for item in found] == ["series"]


def test_series_import_maps_files_when_sonarr_cannot_match(db):
    """Sonarr не узнал сериал по русскому имени — серию берём из имени файла."""
    from app.services import packs

    title = Title(id="t-solo", tmdb_id=127532, media_type="tv", title="Solo Leveling", year=2024)
    db.add(title)
    db.commit()
    row = PackDownload(
        title_id=title.id,
        tmdb_id=127532,
        torrent_hash="solo",
        torrent_name=(
            "Поднятие уровня в одиночку: Восстаньте из тени (ТВ-2) | Solo Leveling "
            "[TV] [1-13 из 13] [2025] [WEB-DL] [1080p] [Дублированный]"
        ),
        kind="series",
        status="importing",
    )
    db.add(row)
    db.commit()

    folder = "/downloads/Solo Leveling S2"

    class FakeSonarr:
        def __init__(self) -> None:
            self.files: list[dict] = []

        def manual_import_candidates(self, _folder: str, _series_id: int):
            return [
                {
                    "path": f"{_folder}/Solo Leveling 2 - 01 [WEB-DL 1080p].mkv",
                    "series": None,
                    "episodes": [],
                    "quality": {"quality": {"id": 3, "name": "WEBDL-1080p"}},
                    "languages": [{"id": 0, "name": "Unknown"}],
                    "releaseGroup": "DUB",
                }
            ]

        def episodes(self, _series_id: int):
            return [
                {"id": 100 + number, "seasonNumber": 2, "episodeNumber": number, "hasFile": False}
                for number in range(1, 4)
            ]

        def series_detail(self, _series_id: int):
            return {"originalLanguage": {"id": 8, "name": "Japanese"}}

        def manual_import(self, files: list[dict]) -> dict:
            self.files = files
            return {}

    class FakeClient:
        def torrent(self, _hash: str):
            return {"content_path": folder, "save_path": "/downloads"}

        def files(self, _hash: str):
            return [
                {"name": "Solo Leveling 2 - 01 [WEB-DL 1080p].mkv", "size": 1},
                {"name": "Solo Leveling 2 - 02 [WEB-DL 1080p].mkv", "size": 1},
            ]

    son = FakeSonarr()
    packs._import_series(db, row, FakeClient(), son, 12)

    assert [item["episodeIds"] for item in son.files] == [[101], [102]]
    assert all(item["seasonNumber"] if "seasonNumber" in item else True for item in son.files)
    assert son.files[0]["seriesId"] == 12
    assert son.files[0]["quality"] == {"quality": {"id": 3, "name": "WEBDL-1080p"}}
    assert son.files[0]["languages"] == [{"id": 8, "name": "Japanese"}]


def test_series_candidates_skips_older_release_with_same_title(monkeypatch):
    """«Призрак в доспехах» 2002-го — другой сериал, хотя название то же."""
    from app.services import packs
    from app.services import prowlarr as prowlarr_module

    class FakeProwlarr:
        def releases(self, title, year, media_type="movie", **_kwargs):
            if title != "The Ghost in the Shell":
                return []
            base = {"size": 15 * GIB, "seeders": 10, "indexer": "Tracker A"}
            return [
                {
                    **base,
                    "title": "Призрак в доспехах: Синдром одиночки (первый сезон) [1-26 из 26] "
                    "[2002] [Дублированный]",
                    "downloadUrl": "old",
                },
                {
                    **base,
                    "title": "The Ghost in the Shell [TV] [1-10 из 10] [2026] [Дублированный]",
                    "downloadUrl": "new",
                },
            ]

    monkeypatch.setattr(prowlarr_module, "prowlarr", lambda: FakeProwlarr())
    title = Title(
        id="t-gits-2",
        tmdb_id=255358,
        media_type="tv",
        title="Призрак в доспехах",
        original_title="The Ghost in the Shell",
        year=2026,
    )

    assert [item["download_url"] for item in packs.series_candidates(title, quality="1080p")] == [
        "new"
    ]


def test_series_import_failure_keeps_files_for_manual_import(db, monkeypatch):
    """Неудачный импорт сериала не должен удалять скачанное."""
    from app.services import packs

    title = Title(id="t-keep", tmdb_id=127532, media_type="tv", title="Solo Leveling", year=2024)
    db.add(title)
    db.commit()
    row = PackDownload(
        title_id=title.id,
        tmdb_id=127532,
        torrent_hash="keep",
        torrent_name="Solo Leveling S02",
        kind="series",
        status="importing",
    )
    db.add(row)
    db.commit()

    class FakeClient:
        removed: list[tuple[str, bool]] = []

        def remove(self, torrent_hash: str, *, delete_files: bool = False) -> None:
            self.removed.append((torrent_hash, delete_files))

    client = FakeClient()
    sent: list[tuple[str, str]] = []
    monkeypatch.setattr(
        packs.notify, "send", lambda *a, **kw: sent.append((kw["kind"], kw["text"]))
    )

    packs._fail(db, row, "Sonarr не увидел файлы", client=client, keep_files=True)

    db.refresh(row)
    assert row.status == "manual"
    assert client.removed == []
    assert sent == [
        ("download_error", "⚠️ Скачано, но не импортировано: Solo Leveling — нужен ручной импорт")
    ]


def test_manual_pack_torrent_is_not_cleaned_as_orphan(db, monkeypatch):
    """Раздачу со статусом manual orphan-cleanup не удаляет."""
    from app.services import packs

    title = Title(id="t-manual", tmdb_id=127532, media_type="tv", title="Solo Leveling", year=2024)
    db.add(title)
    db.commit()
    db.add(
        PackDownload(
            title_id=title.id,
            tmdb_id=127532,
            torrent_hash="manualhash",
            torrent_name="Solo Leveling S02",
            kind="series",
            status="manual",
        )
    )
    db.commit()

    client = FakeTorrents()
    client.map["manualhash"] = {"hash": "manualhash", "category": packs.PACK_CATEGORY}
    client.map["orphan2"] = {"hash": "orphan2", "category": packs.PACK_CATEGORY}

    packs._cleanup_orphans(db, client)

    assert client.removed == [("orphan2", True)]


def test_series_pack_imports_romaji_files_with_explicit_episodes(db):
    """Ghost in the Shell: файлы Koukaku.Kidoutai.S01E01 без сериала в имени.

    Sonarr отдаёт их с rejection «Unknown Series», поэтому app сам собирает
    список с явными seriesId/episodeIds и не полагается на парсер.
    """
    from app.services import packs

    title = Title(
        id="t-gits-pack",
        tmdb_id=255358,
        media_type="tv",
        title="Призрак в доспехах",
        original_title="THE GHOST IN THE SHELL",
        year=2026,
    )
    db.add(title)
    db.commit()
    row = PackDownload(
        title_id=title.id,
        tmdb_id=255358,
        torrent_hash="gits",
        torrent_name="[NOOBDLxFortunaTV] Koukaku Kidoutai S01E01-E10 [1080p] [DUB]",
        kind="series",
        status="importing",
    )
    db.add(row)
    db.commit()

    folder = "/media/.downloads/[NOOBDLxFortunaTV]Koukaku"
    names = [
        f"Koukaku.Kidoutai.S01E{number:02d}.1080p.WEB-DL.x264.mkv"
        for number in range(1, 11)
    ]

    class FakeSonarr:
        def __init__(self) -> None:
            self.files: list[dict] = []

        def manual_import_candidates(self, _folder: str, _series_id: int):
            # ровно как в жизни: парсер не узнал сериал
            return [
                {
                    "path": f"{_folder}/{name}",
                    "series": None,
                    "episodes": [],
                    "quality": {"quality": {"id": 3, "name": "WEBDL-1080p"}},
                    "languages": [{"id": 0, "name": "Unknown"}],
                    "releaseGroup": "NOOBDLx",
                    "rejections": [{"reason": "Unknown Series"}],
                }
                for name in names
            ]

        def episodes(self, _series_id: int):
            return [
                {
                    "id": 200 + number,
                    "seasonNumber": 1,
                    "episodeNumber": number,
                    "hasFile": False,
                }
                for number in range(1, 11)
            ]

        def series_detail(self, _series_id: int):
            return {"originalLanguage": {"id": 8, "name": "Japanese"}}

        def manual_import(self, files: list[dict]) -> dict:
            self.files = files
            return {}

    class FakeClient:
        def torrent(self, _hash: str):
            return {"content_path": folder, "save_path": "/media/.downloads"}

        def files(self, _hash: str):
            return [{"name": name, "size": 800 * 1024 * 1024} for name in names]

    son = FakeSonarr()
    packs._import_series(db, row, FakeClient(), son, 4)

    assert len(son.files) == 10
    assert [item["episodeIds"] for item in son.files] == [[200 + number] for number in range(1, 11)]
    assert all(item["seriesId"] == 4 for item in son.files)
    assert son.files[0]["path"].endswith(names[0])


def test_series_pack_uses_paths_reported_by_sonarr(db):
    """Если qBittorrent отдаёт имя с подпапкой, путь берём у Sonarr.

    Иначе склейка folder + name давала «File doesn't exist»: папка пака
    попадала в путь дважды.
    """
    from app.services import packs

    title = Title(
        id="t-gits-path",
        tmdb_id=255358,
        media_type="tv",
        title="Призрак в доспехах",
        original_title="THE GHOST IN THE SHELL",
        year=2026,
    )
    db.add(title)
    db.commit()
    row = PackDownload(
        title_id=title.id,
        tmdb_id=255358,
        torrent_hash="gits2",
        torrent_name="[NOOBDLxFortunaTV] Koukaku Kidoutai S01E01-E02 [1080p]",
        kind="series",
        status="importing",
    )
    db.add(row)
    db.commit()

    folder = "/media/.downloads/[NOOBDLxFortunaTV] Koukaku"
    real_dir = "/media/.downloads/[NOOBDLxFortunaTV] Koukaku/Season 01"
    files = [
        "Koukaku.Kidoutai.S01E01.1080p.WEB-DL.x264.mkv",
        "Koukaku.Kidoutai.S01E02.1080p.WEB-DL.x264.mkv",
    ]

    class FakeSonarr:
        def __init__(self) -> None:
            self.files: list[dict] = []

        def manual_import_candidates(self, _folder: str, _series_id: int):
            return [
                {
                    "path": f"{real_dir}/{name}",
                    "series": None,
                    "episodes": [],
                    "quality": {"quality": {"id": 3, "name": "WEBDL-1080p"}},
                    "languages": [{"id": 0, "name": "Unknown"}],
                }
                for name in files
            ]

        def episodes(self, _series_id: int):
            return [
                {"id": 300 + number, "seasonNumber": 1, "episodeNumber": number, "hasFile": False}
                for number in (1, 2)
            ]

        def series_detail(self, _series_id: int):
            return {"originalLanguage": {"id": 8, "name": "Japanese"}}

        def manual_import(self, files_in: list[dict]) -> dict:
            self.files = files_in
            return {}

    class FakeClient:
        def torrent(self, _hash: str):
            return {"content_path": folder, "save_path": "/media/.downloads"}

        def files(self, _hash: str):
            # qBittorrent отдаёт имена с подпапкой относительно save_path
            return [{"name": f"[NOOBDLxFortunaTV] Koukaku/Season 01/{name}"} for name in files]

    son = FakeSonarr()
    packs._import_series(db, row, FakeClient(), son, 4)

    assert [item["path"] for item in son.files] == [f"{real_dir}/{name}" for name in files]
    assert [item["episodeIds"] for item in son.files] == [[301], [302]]


def test_series_pack_imports_numbered_files_without_season_marker(db):
    """«Ну, погоди!E1-16»: сезон не указан, а «2xRus» — не номер серии."""
    from app.services import packs

    title = Title(id="t-well-just", tmdb_id=6138, media_type="tv", title="Ну, погоди!", year=1969)
    db.add(title)
    db.commit()
    row = PackDownload(
        title_id=title.id,
        tmdb_id=6138,
        torrent_hash="nu-pogodi",
        torrent_name=(
            "Ну, погоди!E1-16[Remastering] (Вячеслав Котеночкин, Юрий Бутырин, "
            "Владимир Тарасов, Федор Иванов) [1969-1986 г., мультфильм, комедия, "
            "семейный, BDRip 720p]"
        ),
        kind="series",
        status="importing",
    )
    db.add(row)
    db.commit()

    folder = "/media/.downloads/Nu.pogodi.720p.BluRay.HDCLUB"
    files = [
        f"Nu.pogodi.{number:02d}.720p.BluRay.2xRus.HDCLUB.mkv" for number in (1, 2, 3)
    ]

    class FakeSonarr:
        def __init__(self) -> None:
            self.files: list[dict] = []

        def manual_import_candidates(self, _folder: str, _series_id: int):
            return [
                {
                    "path": f"{folder}/{name}",
                    "series": None,
                    "episodes": [],
                    "quality": {"quality": {"id": 3, "name": "WEBDL-720p"}},
                    "languages": [{"id": 0, "name": "Unknown"}],
                    "rejections": [{"reason": "Unknown Series"}],
                }
                for name in files
            ]

        def episodes(self, _series_id: int):
            # как в жизни: спецвыпуски в сезоне 0 + один обычный сезон
            return [
                {"id": 500, "seasonNumber": 0, "episodeNumber": 1, "hasFile": False},
                *[
                    {
                        "id": 600 + number,
                        "seasonNumber": 1,
                        "episodeNumber": number,
                        "hasFile": False,
                    }
                    for number in range(1, 4)
                ],
            ]

        def series_detail(self, _series_id: int):
            return {"originalLanguage": {"id": 1, "name": "Russian"}}

        def manual_import(self, files_in: list[dict]) -> dict:
            self.files = files_in
            return {}

    class FakeClient:
        def torrent(self, _hash: str):
            return {"content_path": folder, "save_path": "/media/.downloads"}

        def files(self, _hash: str):
            return [
                {"name": f"Nu.pogodi.720p.BluRay.HDCLUB/{name}", "size": 400 * 1024 * 1024}
                for name in files
            ]

    son = FakeSonarr()
    packs._import_series(db, row, FakeClient(), son, 31)

    assert [item["episodeIds"] for item in son.files] == [[601], [602], [603]]
    assert [item["path"] for item in son.files] == [f"{folder}/{name}" for name in files]


def test_series_pack_maps_segment_titles_to_multiple_episodes(db):
    """«22 - The Declaration... - Kitty Hawked - 24 Karat Kat» = три серии S02.

    Sonarr по числу в названии серии привязывал файл к S01E24, остальные
    файлы не узнавал. Сопоставляем сегменты с названиями серий из Sonarr.
    """
    from app.services import packs

    title = Title(
        id="t-jerry",
        tmdb_id=676,
        media_type="tv",
        title="Том и Джерри: Сказки",
        year=2006,
    )
    db.add(title)
    db.commit()
    row = PackDownload(
        title_id=title.id,
        tmdb_id=676,
        torrent_hash="jerry",
        torrent_name="Tom and Jerry Tales S01-S02 [1080p] [DVO]",
        kind="series",
        status="importing",
    )
    db.add(row)
    db.commit()

    folder = "/media/.downloads/Tom and Jerry Tales (2006-2008)"
    names = [
        "01 - Tiger Cat - Feeding Time - Polar Peril.mkv",
        "13 - Piranha Be Loved (By You) - Spook House Mouse - Abracadumb.mkv",
        "22 - The Declaration of Independunce - Kitty Hawked - 24 Karat Kat.mkv",
    ]
    titles = {
        (1, 1): "Tiger Cat",
        (1, 2): "Feeding Time",
        (1, 3): "Polar Peril",
        (1, 24): "Northern Light Fish Fight",
        (1, 37): "Piranha Be Loved By You",
        (1, 38): "Spook House Mouse",
        (1, 39): "Abracadumb",
        (2, 25): "The Declaration of Independunce",
        (2, 26): "Kitty Hawked",
        (2, 27): "24 Karat Kat",
    }

    class FakeSonarr:
        def __init__(self) -> None:
            self.files: list[dict] = []

        def manual_import_candidates(self, _folder: str, _series_id: int):
            # Sonarr узнал только один файл, и то неверно — по «24 Karat Kat».
            return [
                {
                    "path": f"{folder}/{name}",
                    "series": {"id": 11} if name.startswith("22 ") else None,
                    "episodes": [{"id": 1024}] if name.startswith("22 ") else [],
                    "quality": {"quality": {"id": 3, "name": "HDTV-1080p"}},
                    "languages": [{"id": 0, "name": "Unknown"}],
                }
                for name in names
            ]

        def episodes(self, _series_id: int):
            return [
                {
                    "id": season * 1000 + number,
                    "seasonNumber": season,
                    "episodeNumber": number,
                    "title": title_text,
                    "hasFile": False,
                }
                for (season, number), title_text in titles.items()
            ]

        def series_detail(self, _series_id: int) -> dict:
            return {"originalLanguage": {"id": 1, "name": "English"}}

        def manual_import(self, files: list[dict]) -> dict:
            self.files = files
            return {"id": 777}

    class FakeClient:
        def torrent(self, _hash: str):
            return {"content_path": folder, "save_path": "/media/.downloads"}

        def files(self, _hash: str):
            return [{"name": name, "size": 300 * 1024 * 1024} for name in names]

    son = FakeSonarr()
    packs._import_series(db, row, FakeClient(), son, 11)

    by_path = {item["path"]: item for item in son.files}
    assert len(by_path) == 3
    assert by_path[f"{folder}/{names[0]}"]["episodeIds"] == [1001, 1002, 1003]
    assert by_path[f"{folder}/{names[1]}"]["episodeIds"] == [1037, 1038, 1039]
    assert by_path[f"{folder}/{names[2]}"]["episodeIds"] == [2025, 2026, 2027]
    assert row.file_index == 777


def test_series_pack_waits_for_manual_import_command(db, monkeypatch):
    """Пак не закрывается, пока команда ManualImport ещё выполняется."""
    from app.services import packs

    title = Title(id="t-cmd", tmdb_id=676, media_type="tv", title="Show", year=2006)
    db.add(title)
    db.commit()
    row = PackDownload(
        title_id=title.id,
        tmdb_id=676,
        torrent_hash="cmd",
        torrent_name="Show S01",
        kind="series",
        status="importing",
        file_index=900,
    )
    db.add(row)
    db.commit()

    class FakeSonarr:
        enabled = True

        def __init__(self) -> None:
            self.state = "started"

        def find_by_tmdb(self, _tmdb: int):
            return 11

        def command_status(self, _command_id: int):
            return {
                "status": self.state,
                "result": "successful" if self.state == "completed" else None,
            }

        def episodes(self, _series_id: int):
            return [{"id": 1, "hasFile": self.state == "completed"}]

    class FakeClient:
        removed: list[tuple[str, bool]] = []

        def remove(self, torrent_hash: str, *, delete_files: bool = False) -> None:
            self.removed.append((torrent_hash, delete_files))

    done: list[int | None] = []

    def fake_done(db_, row_, client_):
        done.append(row_.file_index)
        row_.status = "imported"
        db_.commit()
        return 1

    son = FakeSonarr()
    client = FakeClient()
    monkeypatch.setattr(packs, "sonarr", lambda: son)
    monkeypatch.setattr(packs, "_done_series", fake_done)

    assert packs._advance_series(db, row, client) == 0
    assert done == []
    assert row.status == "importing"

    son.state = "completed"
    assert packs._advance_series(db, row, client) == 1
    assert done == [900]


def test_series_candidates_matches_season_subtitle_from_tmdb(monkeypatch):
    """«Ландыши»: раздачи называются «Ландыши. Вторая весна S02E01-E08»."""
    from app.services import packs
    from app.services import prowlarr as prowlarr_module
    from app.services import tmdb as tmdb_module

    class FakeProwlarr:
        def releases(self, *_args, **_kwargs):
            return [
                {
                    "title": "Ландыши. Вторая весна S02E01-E08 [2025, Россия, "
                    "мелодрама, комедия, музыка, WEBRip 1080p]",
                    "size": 11 * GIB,
                    "seeders": 287,
                    "indexer": "Indexer A",
                    "downloadUrl": "http://prowlarr/landyshi-s2",
                },
                {
                    "title": "Ландыши. Такая нежная любовь S01E01-E07 "
                    "[2024, драма, комедия, музыка, WEBRip 1080p]",
                    "size": 10 * GIB,
                    "seeders": 120,
                    "indexer": "Indexer A",
                    "downloadUrl": "http://prowlarr/landyshi-s1",
                },
                {
                    "title": "Ландыши и другие S02E01-E08 [WEBRip 1080p]",
                    "size": 9 * GIB,
                    "seeders": 999,
                    "indexer": "Tracker",
                    "downloadUrl": "http://prowlarr/foreign",
                },
            ]

    class FakeTmdb:
        def english_title(self, *_args, **_kwargs):
            return None

        def details(self, _tmdb_id: int, _media_type: str = "movie"):
            return {
                "seasons_info": [
                    {"number": 1, "name": "Такая нежная любовь"},
                    {"number": 2, "name": "Вторая весна"},
                ]
            }

    monkeypatch.setattr(prowlarr_module, "prowlarr", lambda: FakeProwlarr())
    monkeypatch.setattr(tmdb_module, "tmdb", lambda: FakeTmdb())
    title = Title(
        id="t-landyshi",
        tmdb_id=256467,
        media_type="tv",
        title="Ландыши",
        original_title="Ландыши",
        original_language="ru",
        year=2025,
    )

    found = packs.series_candidates(
        title,
        quality="1080p",
        missing_seasons={1, 2},
        missing_episodes={1: set(range(1, 8)), 2: set(range(1, 9))},
    )

    assert [item["download_url"] for item in found] == [
        "http://prowlarr/landyshi-s2",
        "http://prowlarr/landyshi-s1",
    ]


def test_series_candidates_uses_english_title_for_anime(monkeypatch):
    """У аниме original_title японский: ищем ещё и английское название TMDb.

    «Solo Leveling» в TMDb: title — русский, original_title — «俺だけ…».
    Запросы на русском и японском давали 0 релизов.
    """
    from app.services import packs
    from app.services import prowlarr as prowlarr_module
    from app.services import tmdb as tmdb_module

    queries: list[str] = []

    class FakeProwlarr:
        def releases(self, title, year, media_type="movie", **_kwargs):
            queries.append(title)
            if title != "Solo Leveling":
                return []
            return [
                {
                    "title": "Solo Leveling S01 [BDRip 1080p] [Дублированный]",
                    "size": 20 * GIB,
                    "seeders": 7,
                    "indexer": "Tracker A",
                    "downloadUrl": "http://prowlarr/solo-en",
                }
            ]

    class FakeTmdb:
        def english_title(self, _tmdb_id: int, _media_type: str = "movie"):
            return "Solo Leveling"

    monkeypatch.setattr(prowlarr_module, "prowlarr", lambda: FakeProwlarr())
    monkeypatch.setattr(tmdb_module, "tmdb", lambda: FakeTmdb())
    title = Title(
        id="t-solo-en",
        tmdb_id=127532,
        media_type="tv",
        title="Solo Leveling: Поднятие уровня в одиночку",
        original_title="俺だけレベルアップな件",
        year=2024,
    )

    found = packs.series_candidates(title, quality="1080p")

    assert [item["download_url"] for item in found] == ["http://prowlarr/solo-en"]
    assert "Solo Leveling" in queries
    # запросы без букв индексаторам бесполезны
    assert "俺だけレベルアップな件" not in queries


def test_wait_torrent_does_not_adopt_foreign_torrent():
    """qBittorrent не сообщил хеш — чужой торрент «усыновлять» нельзя."""
    from app.services import packs

    class Fake:
        def torrents(self):
            return {"rush": {"hash": "rush", "name": "Rush.2013.BDRip.1080p.mkv"}}

    assert (
        packs._wait_torrent(Fake(), set(), "Altered Carbon S02 [2160p]", timeout=0.05)
        is None
    )


def test_start_series_marks_blocked_on_tracker_limit(db, monkeypatch):
    """Трекер вернул HTML вместо .torrent — пауза индексатора и статус blocked."""
    from app.services import packs

    title = Title(id="t-limit", tmdb_id=123456, media_type="tv", title="Сериал", year=2026)
    db.add(title)
    db.commit()
    client = FakeTorrents()
    notices: list[tuple[str, str]] = []
    monkeypatch.setattr(
        packs.notify, "send", lambda *a, **kw: notices.append((kw["kind"], kw["text"]))
    )
    monkeypatch.setattr(
        packs,
        "_fetch_torrent",
        lambda option: (
            None,
            "Вы использовали доступное Вам количество торрент-файлов в сутки",
        ),
    )

    started = packs.start_series(
        db,
        None,
        title,
        [
            {
                "title": "Altered Carbon S02 [2160p]",
                "download_url": "http://proxy/download/1",
                "indexer": "Proxy A",
                "seeders": 10,
                "size": 30 * GIB,
            }
        ],
        client=client,
    )

    assert started is False
    assert client.added == []
    row = db.query(PackDownload).one()
    assert row.status == "blocked"
    assert "Proxy A" in (row.error or "")
    assert "торрент-файлов в сутки" in (row.error or "")
    assert packs._indexer_block("Proxy A")
    assert notices and notices[0][0] == "download_error"


def test_blocked_indexer_is_skipped(db, monkeypatch):
    """После лимита идём по другому индексатору, а не повторяем тот же."""
    from app.services import packs

    title = Title(id="t-skip", tmdb_id=123457, media_type="tv", title="Сериал 2", year=2026)
    db.add(title)
    db.commit()
    client = FakeTorrents(
        files=[{"index": 0, "name": "Altered.Carbon.S02E01.mkv", "size": 2 * GIB}]
    )
    monkeypatch.setattr(packs, "_fetch_torrent", lambda option: (None, None))
    packs._block_indexer("Proxy A", "лимит")

    started = packs.start_series(
        db,
        None,
        title,
        [
            {
                "title": "Altered Carbon S02 [2160p]",
                "download_url": "http://proxy-a",
                "indexer": "Proxy A",
                "seeders": 20,
                "size": 30 * GIB,
            },
            {
                "title": "Altered.Carbon.S02.2160p.WEB-DL",
                "download_url": "http://proxy-b",
                "indexer": "Proxy B",
                "seeders": 5,
                "size": 25 * GIB,
            },
        ],
        client=client,
    )

    assert started is True
    assert client.added and client.added[0][0] == "http://proxy-b"


def test_consider_due_limits_and_rotates_titles(db, monkeypatch):
    """За проход смотрим N тайтлов, следующий проход — следующие по кругу."""
    from app.services import packs

    packs._consider_cursor = 0
    monkeypatch.setattr(packs, "MAX_CONSIDER_PER_PASS", 2)
    monkeypatch.setattr(packs, "get_settings", lambda: FakeSettings())
    monkeypatch.setattr(packs, "qbittorrent", lambda: FakeTorrents())
    monkeypatch.setattr(packs, "radarr", lambda: FakeRadarr())

    if db.get(User, "u1") is None:
        db.add(User(id="u1", name="Test"))
        db.commit()
    for index in range(4):
        db.add(
            Title(
                id=f"t-rot-{index}",
                tmdb_id=9000 + index,
                media_type="tv",
                title=f"Сериал {index}",
                year=2020,
            )
        )
        db.add(
            SeriesFollow(
                user_id="u1",
                tmdb_id=9000 + index,
                sonarr_id=100 + index,
                title=f"Сериал {index}",
                year=2020,
                quality="1080p",
                follow=True,
            )
        )
    db.commit()

    seen: list[int] = []
    monkeypatch.setattr(
        packs,
        "_consider_series",
        lambda _db, title, **_kwargs: seen.append(int(title.tmdb_id)) or False,
    )

    packs.consider_due()
    first = set(seen)
    packs.consider_due()
    second = set(seen) - first

    assert len(first) == 2
    assert len(second) == 2
    assert first.isdisjoint(second)
