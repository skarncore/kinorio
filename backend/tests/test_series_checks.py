from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.config import get_settings
from app.models import SeriesFollow, User


class FakeSonarr:
    def __init__(self) -> None:
        self.detail = {
            "id": 1,
            "seasons": [{"seasonNumber": 1, "monitored": True}],
        }
        self.updated: list[dict] = []

    def series_detail(self, _series_id: int) -> dict:
        return self.detail

    def episodes(self, _series_id: int) -> list[dict]:
        return [
            {
                "seasonNumber": 1,
                "hasFile": True,
                "monitored": True,
                "airDateUtc": "2020-01-01T00:00:00Z",
            }
        ]

    def update_series(self, series: dict) -> dict:
        self.updated.append(series)
        self.detail = series
        return series


def test_search_missing_triggers_once_per_ttl(db, monkeypatch):
    from app.services import series_checks
    from app.cache import cache, make_key

    class FakeSearchSonarr:
        def __init__(self) -> None:
            self.commands: list[dict] = []

        def queue(self) -> list[dict]:
            return []

        def episodes(self, _series_id: int) -> list[dict]:
            return [{"monitored": True, "hasFile": False}]

        def command(self, payload: dict) -> dict:
            self.commands.append(payload)
            return payload

    user_id = get_settings().default_user_id
    db.add(User(id=user_id, name="Test"))
    db.commit()
    db.add(
        SeriesFollow(
            user_id=user_id,
            tmdb_id=289517,
            sonarr_id=977777,
            title="Dead-End Job",
            follow=True,
            seasons_json=[{"season": 1, "state": "selected"}],
        )
    )
    db.commit()
    cache.invalidate_service("sonarr")

    fake = FakeSearchSonarr()
    monkeypatch.setattr(series_checks, "sonarr", lambda: fake)

    class FakeSettings:
        is_mock = False

    monkeypatch.setattr(series_checks, "get_settings", lambda: FakeSettings())

    assert series_checks.search_missing() == 1
    assert fake.commands[0]["name"] == "MissingEpisodeSearch"
    assert fake.commands[0]["seriesId"] == 977777

    # повтор в пределах TTL не должен дёргать Sonarr
    assert series_checks.search_missing() == 0


def test_auto_unmonitor_complete_season(db, monkeypatch):
    from app.services import series_checks

    user_id = get_settings().default_user_id
    db.add(User(id=user_id, name="Test"))
    db.commit()
    db.add(
        SeriesFollow(
            user_id=user_id,
            tmdb_id=42,
            sonarr_id=1,
            title="Тестовый сериал",
            seasons_json=[{"season": 1, "state": "downloaded"}],
        )
    )
    db.commit()

    class FakeSettings:
        is_mock = False

    monkeypatch.setattr(series_checks, "get_settings", lambda: FakeSettings())
    fake = FakeSonarr()
    monkeypatch.setattr(series_checks, "sonarr", lambda: fake)

    assert series_checks.auto_unmonitor() == 1
    assert fake.detail["seasons"][0]["monitored"] is False


def test_auto_unmonitor_keeps_airing_season(db, monkeypatch):
    from app.services import series_checks

    user_id = get_settings().default_user_id
    db.add(User(id=user_id, name="Test"))
    db.commit()
    db.add(
        SeriesFollow(user_id=user_id, tmdb_id=43, sonarr_id=2, title="Идущий сериал")
    )
    db.commit()

    class Airing(FakeSonarr):
        def episodes(self, _series_id: int) -> list[dict]:
            return [
                {
                    "seasonNumber": 1,
                    "hasFile": True,
                    "monitored": True,
                    "airDateUtc": "2999-01-01T00:00:00Z",
                }
            ]

    class FakeSettings:
        is_mock = False

    monkeypatch.setattr(series_checks, "get_settings", lambda: FakeSettings())
    monkeypatch.setattr(series_checks, "sonarr", lambda: Airing())
    assert series_checks.auto_unmonitor() == 0


def test_notifications_settings_roundtrip(client):
    view = client.get("/api/settings/notifications").json()
    assert view["enabled"] is False
    assert view["token_set"] is False

    saved = client.patch(
        "/api/settings/notifications",
        json={
            "token": "123456:abcdef",
            "chat_ids": "42,43",
            "my_chat_id": "44",
            "enabled": True,
        },
    ).json()
    assert saved["enabled"] is True
    assert saved["admin_chat_ids"] == "42,43"
    assert saved["my_chat_id"] == "44"
    assert saved["token_set"] is True
    assert saved["token_masked"].endswith("cdef")


def test_new_episode_notifications_only_for_fresh_events(db, monkeypatch):
    from sqlalchemy import select

    from app.db import session_scope
    from app.models import Notification
    from app.services import series_checks

    user_id = get_settings().default_user_id
    db.add(User(id=user_id, name="Test"))
    db.commit()
    db.add(
        SeriesFollow(
            user_id=user_id, tmdb_id=77, sonarr_id=5, title="Сериал", follow=True
        )
    )
    db.commit()

    class FakeSettings:
        is_mock = False

    class FakeSonarr:
        events = [
            {
                "id": 10,
                "eventType": "downloadFolderImported",
                "downloadId": "old",
                "episode": {"seasonNumber": 1, "episodeNumber": 1},
            }
        ]

        def history(self, _series_id: int) -> list[dict]:
            return self.events

    fake = FakeSonarr()
    monkeypatch.setattr(series_checks, "get_settings", lambda: FakeSettings())
    monkeypatch.setattr(series_checks, "sonarr", lambda: fake)

    # первый запуск только запоминает хвост истории
    assert series_checks.notify_new_episodes() == 0

    # сезон-пак: две серии одним downloadId → одно уведомление
    fake.events = [
        {
            "id": 12,
            "eventType": "downloadFolderImported",
            "downloadId": "pack",
            "episode": {"seasonNumber": 1, "episodeNumber": 3},
            "data": {"droppedPath": "/downloads/СЕЗОН 1 (2022)/03 - Три.mkv"},
        },
        {
            "id": 11,
            "eventType": "downloadFolderImported",
            "downloadId": "pack",
            "episode": {"seasonNumber": 1, "episodeNumber": 2},
            "data": {"droppedPath": "/downloads/СЕЗОН 1 (2022)/02 - Два.mkv"},
        },
        {
            "id": 13,
            "eventType": "grabbed",
            "downloadId": "pack",
            "episode": {"seasonNumber": 1, "episodeNumber": 2},
        },
    ] + fake.events
    assert series_checks.notify_new_episodes() == 1

    with session_scope() as check:
        rows = check.scalars(select(Notification)).all()
    texts = [str(row.payload_json.get("text") or "") for row in rows]
    assert any("сезон 1, серии 2–3" in text for text in texts)
    assert any("СЕЗОН 1 (2022) · 2 файла" in text for text in texts)
    assert not any("Начинаю скачивать" in text for text in texts)

    # одиночная серия с другим downloadId → отдельное уведомление
    fake.events = [
        {
            "id": 14,
            "eventType": "downloadFolderImported",
            "downloadId": "single",
            "episode": {"seasonNumber": 1, "episodeNumber": 4},
            "data": {"droppedPath": "/downloads/Show.S01E04.1080p.mkv"},
        }
    ] + fake.events
    assert series_checks.notify_new_episodes() == 1

    with session_scope() as check:
        rows = check.scalars(select(Notification)).all()
    texts = [str(row.payload_json.get("text") or "") for row in rows]
    assert any("S01E04" in text for text in texts)
    assert any("Show.S01E04.1080p.mkv" in text for text in texts)


def test_watch_sync_is_noop_in_mock(client):
    from app.services import watch

    assert watch.sync() == 0


def test_notification_recipients_merge_admin_and_personal(client):
    from app.config import get_settings
    from app.services import notify

    client.patch(
        "/api/settings/notifications",
        json={"chat_ids": "42,43", "my_chat_id": "44", "enabled": True},
    )
    user_id = get_settings().default_user_id
    assert notify.recipients(user_id) == ["42", "43", "44"]
    assert notify.recipients("other-user") == ["42", "43"]


def test_telegram_photo_falls_back_to_text(client, monkeypatch):
    from app.services import notify

    client.patch(
        "/api/settings/notifications",
        json={"token": "123456:abcdef", "chat_ids": "42", "enabled": True},
    )
    calls: list[str] = []

    def fake_call(_token, method, _payload):
        calls.append(method)
        return method == "sendMessage"

    monkeypatch.setattr(notify, "_telegram_call", fake_call)
    assert notify._telegram_send("текст", ["42"], photo="https://example.com/a.jpg")
    assert calls == ["sendPhoto", "sendMessage"]


def test_send_attaches_poster_from_tmdb_id(db, monkeypatch):
    from sqlalchemy import select

    from app.db import session_scope
    from app.models import Notification
    from app.services import notify

    user_id = get_settings().default_user_id
    db.add(User(id=user_id, name="Test"))
    db.commit()

    monkeypatch.setattr(
        notify, "_poster", lambda tmdb_id, media_type="movie": "https://image/x.jpg"
    )
    captured: dict = {}

    def fake_send(text, chat_ids=None, photo=None):
        captured.update(text=text, photo=photo)
        return True

    monkeypatch.setattr(notify, "_telegram_send", fake_send)
    notify.send(
        db,
        user_id=user_id,
        kind="download_done",
        text="✅ Добавлено в медиатеку",
        payload={"tmdb_id": 42, "media_type": "movie"},
    )

    assert captured["photo"] == "https://image/x.jpg"
    with session_scope() as check:
        row = check.scalars(select(Notification)).all()[-1]
    assert row.payload_json["poster"] == "https://image/x.jpg"


def test_poster_is_none_in_mock(client):
    from app.services import notify

    assert notify._poster(1, "movie") is None


def test_test_notification_uses_poster_when_available(client, monkeypatch):
    from app.services import notify

    client.patch(
        "/api/settings/notifications",
        json={"token": "123456:abcdef", "chat_ids": "42", "enabled": True},
    )
    monkeypatch.setattr(notify, "test_poster", lambda: "https://image/x.jpg")
    captured: dict = {}

    def fake_send(text, chat_ids=None, photo=None):
        captured.update(photo=photo)
        return True

    monkeypatch.setattr(notify, "_telegram_send", fake_send)
    payload = client.post("/api/settings/notifications/test").json()
    assert payload == {"ok": True, "photo": True}
    assert captured["photo"] == "https://image/x.jpg"


def test_episode_label_single_and_pack():
    from app.services.series_checks import episode_label

    assert episode_label([(2, 3)]) == "S02E03"
    assert episode_label([(2, 8), (2, 6), (2, 7)]) == "сезон 2, серии 6–8"
    assert episode_label([(2, 3), (2, 5)]) == "сезон 2, серии 3, 5"
    assert episode_label([(1, 8), (2, 1)]) == "сезоны 1–2"
    assert episode_label([]) == ""


def test_group_imports_merges_season_pack():
    from app.services.series_checks import group_imports

    events = [
        {"id": 1, "eventType": "downloadFolderImported", "downloadId": "pack"},
        {"id": 2, "eventType": "downloadFolderImported", "downloadId": "pack"},
        {"id": 3, "eventType": "grabbed", "downloadId": "pack"},
        {"id": 4, "eventType": "downloadFolderImported", "downloadId": "single"},
    ]

    groups = group_imports(events)

    assert [len(group) for group in groups] == [2, 1]
    assert all(
        event["eventType"] == "downloadFolderImported"
        for group in groups
        for event in group
    )


def test_group_imports_merges_pack_without_download_id():
    """Импорт папкой идёт без downloadId: пак склеиваем по сезону и времени."""
    from app.services.series_checks import group_imports

    start = datetime(2026, 11, 21, 0, 58, 31, tzinfo=timezone.utc)
    events = [
        {
            "id": 20 + number,
            "eventType": "downloadFolderImported",
            "downloadId": "",
            # Sonarr импортировал пак по файлу примерно раз в 37 секунд
            "date": (start + timedelta(seconds=37 * (number - 1))).isoformat(),
            "episode": {"seasonNumber": 1, "episodeNumber": number},
        }
        for number in range(1, 7)
    ]

    groups = group_imports(events, season_of=lambda event: 1)

    assert len(groups) == 1
    assert len(groups[0]) == 6


def test_group_imports_keeps_weekly_episodes_apart():
    """Серии по подписке выходят с разрывом в неделю — по уведомлению на каждую."""
    from app.services.series_checks import group_imports

    events = [
        {
            "id": 30,
            "eventType": "downloadFolderImported",
            "downloadId": "",
            "date": "2026-11-14T12:00:00Z",
            "episode": {"seasonNumber": 1, "episodeNumber": 1},
        },
        {
            "id": 31,
            "eventType": "downloadFolderImported",
            "downloadId": "",
            "date": "2026-11-21T12:00:00Z",
            "episode": {"seasonNumber": 1, "episodeNumber": 2},
        },
    ]

    groups = group_imports(events, season_of=lambda event: 1)

    assert [len(group) for group in groups] == [1, 1]


def test_poster_uses_public_tmdb_cdn_url(monkeypatch):
    from types import SimpleNamespace

    from app.services import notify, tmdb as tmdb_module

    monkeypatch.setattr(
        notify,
        "get_settings",
        lambda: SimpleNamespace(
            is_mock=False, tmdb_image_base="https://image.tmdb.org/t/p"
        ),
    )

    class FakeTmdb:
        def details(self, *_args, **_kwargs):
            return {"poster_path": "/abc.jpg"}

    monkeypatch.setattr(tmdb_module, "tmdb", lambda: FakeTmdb())

    url = notify._poster(120, "movie")

    assert url == "https://image.tmdb.org/t/p/w500/abc.jpg"


def test_import_files_line_for_single_and_pack():
    from app.services.series_checks import files_label, import_files_line

    assert files_label(1) == "1 файл"
    assert files_label(2) == "2 файла"
    assert files_label(5) == "5 файлов"
    assert files_label(11) == "11 файлов"
    assert files_label(21) == "21 файл"

    assert import_files_line([]) is None
    assert (
        import_files_line([{"data": {"droppedPath": "/downloads/Show.S01E04.mkv"}}])
        == "Show.S01E04.mkv"
    )
    pack = [
        {"data": {"droppedPath": f"/downloads/СЕЗОН 1 (2022)/0{i} - X.mkv"}}
        for i in range(1, 4)
    ]
    assert import_files_line(pack) == "СЕЗОН 1 (2022) · 3 файла"


def test_request_series_notifies_without_follow(db, monkeypatch):
    from datetime import timedelta, timezone

    from sqlalchemy import select

    from app.db import session_scope
    from app.models import MediaRequest, Notification, Title
    from app.services import series_checks
    from app.utils import utcnow

    title = Title(tmdb_id=291507, media_type="tv", title="Тело", year=2026)
    db.add(title)
    db.flush()
    db.add(
        MediaRequest(
            title_id=title.id,
            target="sonarr",
            quality="1080p",
            status="searching",
            external_id="1",
            created_at=utcnow() - timedelta(days=5),
        )
    )
    db.commit()

    stamp = utcnow().replace(tzinfo=timezone.utc).isoformat().replace("+00:00", "Z")

    class FakeSettings:
        is_mock = False
        default_user_id = "u1"

    class FakeSonarr:
        def history(self, _series_id: int) -> list[dict]:
            return [
                {
                    "id": 21,
                    "eventType": "downloadFolderImported",
                    "downloadId": "pack",
                    "date": stamp,
                    "episode": {"seasonNumber": 1, "episodeNumber": 2},
                    "data": {"droppedPath": "/downloads/СЕЗОН 1/02 - Два.mkv"},
                },
                {
                    "id": 20,
                    "eventType": "downloadFolderImported",
                    "downloadId": "pack",
                    "date": stamp,
                    "episode": {"seasonNumber": 1, "episodeNumber": 1},
                    "data": {"droppedPath": "/downloads/СЕЗОН 1/01 - Один.mkv"},
                },
            ]

    monkeypatch.setattr(series_checks, "get_settings", lambda: FakeSettings())
    monkeypatch.setattr(series_checks, "sonarr", lambda: FakeSonarr())

    # без подписки, только заявка: импорт после создания заявки уведомляем
    assert series_checks.notify_new_episodes() == 1

    with session_scope() as check:
        rows = check.scalars(select(Notification)).all()
    texts = [str(row.payload_json.get("text") or "") for row in rows]
    assert any("Тело" in text and "сезон 1, серии 1–2" in text for text in texts)

    # повторно не шлём
    assert series_checks.notify_new_episodes() == 0


def test_notification_label_from_episode_id(db, monkeypatch):
    """История Sonarr отдаёт только episodeId — номер серии дочитываем отдельно."""
    from sqlalchemy import select

    from app.db import session_scope
    from app.models import Notification
    from app.services import series_checks

    user_id = get_settings().default_user_id
    db.add(User(id=user_id, name="Test"))
    db.commit()
    db.add(
        SeriesFollow(
            user_id=user_id, tmdb_id=78, sonarr_id=6, title="Тело", follow=True
        )
    )
    db.commit()

    class FakeSettings:
        is_mock = False

    class FakeSonarr:
        events = [{"id": 1, "eventType": "grabbed", "episodeId": 100}]
        calls: list[int] = []

        def history(self, _series_id: int) -> list[dict]:
            return self.events

        def episode(self, episode_id: int) -> dict:
            self.calls.append(episode_id)
            return {"seasonNumber": 1, "episodeNumber": episode_id - 100}

    fake = FakeSonarr()
    monkeypatch.setattr(series_checks, "get_settings", lambda: FakeSettings())
    monkeypatch.setattr(series_checks, "sonarr", lambda: fake)

    # первый запуск только запоминает хвост подписки
    assert series_checks.notify_new_episodes() == 0

    fake.events = [
        {
            "id": 2 + number,
            "eventType": "downloadFolderImported",
            "downloadId": "pack",
            "episodeId": 100 + number,
            "data": {"droppedPath": f"/downloads/СЕЗОН 1 (2022)/{number:02d}.mkv"},
        }
        for number in range(1, 9)
    ] + fake.events
    assert series_checks.notify_new_episodes() == 1

    with session_scope() as check:
        rows = check.scalars(select(Notification)).all()
    texts = [str(row.payload_json.get("text") or "") for row in rows]
    assert any("сезон 1, серии 1–8" in text for text in texts)
    assert any("СЕЗОН 1 (2022) · 8 файлов" in text for text in texts)
    # каждая серия запрошена ровно один раз
    assert sorted(fake.calls) == list(range(101, 109))


def test_complete_ignores_specials():
    from app.services.sonarr import is_complete, season_progress

    item = {
        "seasons": [
            {
                "seasonNumber": 0,
                "statistics": {"episodeFileCount": 0, "totalEpisodeCount": 3},
            },
            {
                "seasonNumber": 1,
                "statistics": {"episodeFileCount": 6, "totalEpisodeCount": 6},
            },
        ],
        "statistics": {"percentOfEpisodes": 66.7},
    }
    assert season_progress(item) == (6, 6)
    assert is_complete(item) is True


def test_complete_waits_for_missing_regular_episode():
    from app.services.sonarr import is_complete

    item = {
        "seasons": [
            {
                "seasonNumber": 1,
                "statistics": {"episodeFileCount": 5, "totalEpisodeCount": 6},
            }
        ],
        "statistics": {"percentOfEpisodes": 83.3},
    }
    assert is_complete(item) is False


def test_complete_falls_back_to_percent_without_seasons():
    from app.services.sonarr import is_complete

    assert is_complete({"statistics": {"percentOfEpisodes": 100}}) is True
    assert is_complete({"statistics": {"percentOfEpisodes": 50}}) is False
