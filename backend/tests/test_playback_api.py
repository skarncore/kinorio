from __future__ import annotations

from app.mocks import fixtures
from app.routers import playback
from app.services.jellyfin import JellyfinClient, jellyfin


def _library_item() -> dict:
    return next(
        item for item in fixtures.library_items() if str(item["Id"]).startswith("jf-")
    )


def test_playback_plan_for_mock_library(client):
    item = _library_item()
    response = client.get(f"/api/play/{item['Id']}")
    assert response.status_code == 200
    data = response.json()
    assert data["item_id"] == item["Id"]
    assert data["title"] == item["Name"]
    assert data["url"] == f"/api/play/{item['Id']}/stream"
    assert data["position_ms"] == 0
    assert data["played"] is False
    assert data["fallback_url"].startswith("http")
    assert data["fallback_url"].endswith(
        f"/web/index.html#/details?id={item['Id']}"
    )


def test_playback_plan_unknown_item(client):
    assert client.get("/api/play/jf-000000").status_code == 404


def test_playback_plan_rejects_bad_id(client):
    assert client.get("/api/play/..%2Fsecret").status_code in (400, 404)


def test_progress_saves_position_as_ticks(monkeypatch, client):
    calls: list[tuple[str, int | None, bool | None]] = []
    played: list[str] = []

    def fake_update(self, item_id, *, position_ticks=None, played=None):
        calls.append((item_id, position_ticks, played))

    def fake_mark_played(self, item_id):
        played.append(item_id)

    monkeypatch.setattr(JellyfinClient, "update_user_data", fake_update)
    monkeypatch.setattr(JellyfinClient, "mark_played", fake_mark_played)

    response = client.post(
        "/api/play/progress", json={"item_id": "jf-1", "position_ms": 1234}
    )
    assert response.status_code == 200
    assert response.json() == {"ok": True}
    assert calls == [("jf-1", 12_340_000, None)]
    assert played == []

    response = client.post(
        "/api/play/progress",
        json={"item_id": "jf-1", "position_ms": 999_999, "played": True},
    )
    assert response.json() == {"ok": True}
    assert calls == [("jf-1", 12_340_000, None)]
    assert played == ["jf-1"]


def test_progress_updates_watch_history_immediately(monkeypatch, client):
    from app.services import watch

    monkeypatch.setattr(JellyfinClient, "update_user_data", lambda *a, **k: None)
    monkeypatch.setattr(JellyfinClient, "mark_played", lambda *a, **k: None)
    recorded: list[str] = []
    monkeypatch.setattr(
        watch, "record_progress", lambda item_id: recorded.append(item_id) or True
    )

    response = client.post(
        "/api/play/progress", json={"item_id": "jf-1", "position_ms": 955_000}
    )

    assert response.status_code == 200
    assert response.json() == {"ok": True}
    assert recorded == ["jf-1"]


def test_progress_failure_is_not_fatal(monkeypatch, client):
    def broken_update(self, item_id, *, position_ticks=None, played=None):
        raise RuntimeError("jellyfin down")

    monkeypatch.setattr(JellyfinClient, "update_user_data", broken_update)
    monkeypatch.setattr(JellyfinClient, "mark_played", broken_update)
    response = client.post(
        "/api/play/progress", json={"item_id": "jf-1", "position_ms": 10}
    )
    assert response.status_code == 200
    assert response.json() == {"ok": False}


def test_progress_rejects_bad_id(client):
    response = client.post(
        "/api/play/progress", json={"item_id": "../secret", "position_ms": 0}
    )
    assert response.status_code == 400


def test_stream_unavailable_in_mock(client):
    assert client.get("/api/play/jf-1/stream").status_code == 503


def test_plan_series_resolves_episode(monkeypatch, client):
    class FakeJellyfin:
        mock = False

        def item(self, item_id: str):
            return {"Id": item_id, "Name": "Хорошая дочь", "Type": "Series"}

        def series_episode(self, series_id: str):
            return {
                "Id": "ep-0001",
                "Name": "Пилот",
                "Type": "Episode",
                "ParentIndexNumber": 1,
                "IndexNumber": 2,
                "RunTimeTicks": 27_000_000_000,
                "MediaSources": [{"Container": "mkv"}],
                "UserData": {"PlaybackPositionTicks": 1_200_000_000},
            }

        def deep_link(self, item_id: str):
            return f"http://jellyfin/web/index.html#/details?id={item_id}"

    monkeypatch.setattr(playback, "jellyfin", lambda: FakeJellyfin())

    response = client.get("/api/play/series-1")
    assert response.status_code == 200
    data = response.json()
    assert data["item_id"] == "ep-0001"
    assert data["url"] == "/api/play/ep-0001/stream"
    assert data["title"] == "Хорошая дочь · S01E02 Пилот"
    assert data["mime"] == "video/x-matroska"
    assert data["position_ms"] == 120_000
    assert data["duration_ms"] == 2_700_000
    assert data["fallback_url"].endswith("series-1")


def test_plan_series_without_episodes(monkeypatch, client):
    class FakeJellyfin:
        mock = False

        def item(self, item_id: str):
            return {"Id": item_id, "Name": "Пустой сериал", "Type": "Series"}

        def series_episode(self, series_id: str):
            return None

        def deep_link(self, item_id: str):
            return f"http://jellyfin/web/index.html#/details?id={item_id}"

    monkeypatch.setattr(playback, "jellyfin", lambda: FakeJellyfin())
    assert client.get("/api/play/series-1").status_code == 404


class _AudioPlanJellyfin:
    mock = False

    def __init__(self, codec: str) -> None:
        self.codec = codec

    def item(self, item_id: str):
        return {
            "Id": item_id,
            "Name": "Серия",
            "Type": "Episode",
            "MediaSources": [
                {
                    "Container": "mkv",
                    "MediaStreams": [
                        {"Type": "Video", "Codec": "h264"},
                        {"Type": "Audio", "Codec": self.codec},
                    ],
                }
            ],
            "UserData": {},
        }

    def deep_link(self, item_id: str):
        return f"http://jellyfin/web/index.html#/details?id={item_id}"


def test_plan_pcm_transcodes_ac3_to_hls(monkeypatch, client):
    from urllib.parse import parse_qs, urlparse

    monkeypatch.setattr(
        playback, "jellyfin", lambda: _AudioPlanJellyfin("ac3")
    )
    direct = client.get("/api/play/ep-ac3").json()
    assert direct["url"] == "/api/play/ep-ac3/stream"
    assert direct["mime"] == "video/x-matroska"

    response = client.get("/api/play/ep-ac3?pcm=1")
    assert response.status_code == 200
    data = response.json()
    parsed = urlparse(data["url"])
    assert parsed.path == "/api/play/ep-ac3/hls/master.m3u8"
    query = parse_qs(parsed.query)
    assert query["MediaSourceId"] == ["ep-ac3"]
    assert query["VideoCodec"] == ["copy"]
    assert query["AudioCodec"] == ["aac"]
    assert query["AudioChannels"] == ["2"]
    assert query["PlaySessionId"][0]
    assert data["mime"] == "application/x-mpegURL"
    assert data["play_session_id"] == query["PlaySessionId"][0]


def test_plan_pcm_keeps_direct_stream_for_aac(monkeypatch, client):
    monkeypatch.setattr(
        playback, "jellyfin", lambda: _AudioPlanJellyfin("aac")
    )
    data = client.get("/api/play/ep-aac?pcm=1").json()
    assert data["url"] == "/api/play/ep-aac/stream"
    assert data["mime"] == "video/x-matroska"


def test_plan_quality_transcodes_video_and_audio_to_hls(monkeypatch, client):
    from urllib.parse import parse_qs, urlparse

    monkeypatch.setattr(
        playback, "jellyfin", lambda: _AudioPlanJellyfin("ac3")
    )
    expected = {
        "1080p8": ("8000000", "1920", "1080"),
        "1080p5": ("5000000", "1920", "1080"),
        "720p3": ("3000000", "1280", "720"),
    }
    for quality, (bitrate, width, height) in expected.items():
        response = client.get(f"/api/play/ep-hq?quality={quality}")
        assert response.status_code == 200
        data = response.json()
        parsed = urlparse(data["url"])
        assert parsed.path == "/api/play/ep-hq/hls/master.m3u8"
        query = parse_qs(parsed.query)
        assert query["VideoCodec"] == ["h264"]
        assert query["AudioCodec"] == ["aac"]
        assert query["AudioChannels"] == ["2"]
        assert query["VideoBitrate"] == [bitrate]
        assert query["MaxWidth"] == [width]
        assert query["MaxHeight"] == [height]
        assert query["PlaySessionId"][0]
        assert data["mime"] == "application/x-mpegURL"
        assert data["play_session_id"] == query["PlaySessionId"][0]


def test_plan_quality_rejects_unknown_value(monkeypatch, client):
    monkeypatch.setattr(
        playback, "jellyfin", lambda: _AudioPlanJellyfin("ac3")
    )
    response = client.get("/api/play/ep-hq?quality=4k")
    assert response.status_code == 400


def test_stop_stops_hls_encoding(monkeypatch, client):
    stopped: list[str] = []

    def fake_stop(self, play_session_id: str) -> bool:
        stopped.append(play_session_id)
        return True

    monkeypatch.setattr(JellyfinClient, "stop_encoding", fake_stop)

    session_id = "a" * 32
    response = client.post(
        "/api/play/stop",
        json={"item_id": "ep-hq", "play_session_id": session_id},
    )

    assert response.status_code == 200
    assert response.json() == {"ok": True}
    assert stopped == [session_id]


def test_stop_rejects_bad_session(client):
    response = client.post(
        "/api/play/stop",
        json={"item_id": "ep-hq", "play_session_id": "../secret"},
    )
    assert response.status_code == 400


def test_stop_failure_is_not_fatal(monkeypatch, client):
    def broken_stop(self, play_session_id: str) -> bool:
        raise RuntimeError("jellyfin down")

    monkeypatch.setattr(JellyfinClient, "stop_encoding", broken_stop)

    response = client.post(
        "/api/play/stop",
        json={"item_id": "ep-hq", "play_session_id": "b" * 32},
    )

    assert response.status_code == 200
    assert response.json() == {"ok": False}


def test_hls_proxy_strips_api_key(monkeypatch, client):
    seen: dict = {}

    class FakeHttp:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def build_request(self, method, url, headers=None, params=None):
            seen["url"] = url
            seen["headers"] = dict(headers or {})
            seen["params"] = list(params or [])
            return {}

        async def send(self, request, stream: bool = True):
            return _FakeUpstream()

        async def aclose(self) -> None:
            pass

    class FakeJellyfin:
        mock = False

        def hls_target(self, item_id: str, rest: str):
            return (
                f"http://jellyfin.local/Videos/{item_id}/{rest}",
                {"Authorization": "x"},
            )

    monkeypatch.setattr(playback, "jellyfin", lambda: FakeJellyfin())
    monkeypatch.setattr(playback.httpx, "AsyncClient", FakeHttp)

    response = client.get(
        "/api/play/jf-1/hls/master.m3u8?PlaySessionId=abc&api_key=secret"
    )
    assert response.status_code == 206
    assert response.content == b"0123456789"
    assert seen["url"].endswith("/Videos/jf-1/master.m3u8")
    assert seen["params"] == [("PlaySessionId", "abc")]
    assert seen["headers"]["Authorization"] == "x"
    assert "api_key" not in seen["params"]


def test_hls_proxy_rejects_bad_paths(client):
    assert (
        client.get("/api/play/jf-1/hls/..%2Fsecret.ts").status_code
        in (400, 404)
    )
    assert client.get("/api/play/jf-1/hls/evil.exe").status_code == 400


class _FakeUpstream:
    status_code = 206
    headers = {
        "content-type": "video/x-matroska",
        "content-range": "bytes 0-9/100",
        "accept-ranges": "bytes",
        "x-internal": "не пробрасываем",
    }

    async def aiter_bytes(self, size: int):
        yield b"0123456789"

    async def aclose(self) -> None:
        pass


class _FakeClient:
    last_headers: dict[str, str] = {}

    def __init__(self, *args, **kwargs) -> None:
        pass

    def build_request(self, method: str, url: str, headers=None):
        _FakeClient.last_headers = dict(headers or {})
        return {"method": method, "url": url}

    async def send(self, request, stream: bool = True):
        return _FakeUpstream()

    async def aclose(self) -> None:
        pass


def test_stream_proxies_range_and_headers(monkeypatch, client):
    class FakeJellyfin:
        mock = False

        def stream_target(self, item_id: str):
            return (
                "http://jellyfin.local/Videos/x/stream",
                {"Authorization": "x"},
            )

    monkeypatch.setattr(playback, "jellyfin", lambda: FakeJellyfin())
    monkeypatch.setattr(playback.httpx, "AsyncClient", _FakeClient)

    response = client.get(
        "/api/play/jf-1/stream", headers={"Range": "bytes=0-9"}
    )
    assert response.status_code == 206
    assert response.content == b"0123456789"
    assert response.headers["content-range"] == "bytes 0-9/100"
    assert "x-internal" not in response.headers
    assert _FakeClient.last_headers["Range"] == "bytes=0-9"


class _EpisodeJellyfin:
    def item(self, item_id: str) -> dict:
        return {
            "Id": item_id,
            "Type": "Episode",
            "SeriesId": "s1",
            "ParentIndexNumber": 2,
            "IndexNumber": 3,
            "Name": "Серия",
            "MediaSources": [{"Container": "mkv"}],
            "UserData": {},
        }

    def deep_link(self, _item_id: str) -> str:
        return "http://jellyfin/web/index.html#/details?id=ep"

    def series_episodes_sorted(self, _series_id: str) -> list[dict]:
        return [
            {
                "Id": "ep-1",
                "ParentIndexNumber": 1,
                "IndexNumber": 1,
                "Name": "Первая",
                "MediaSources": [{"Container": "mkv"}],
                "UserData": {"Played": True},
            },
            {
                "Id": "ep-2",
                "ParentIndexNumber": 1,
                "IndexNumber": 2,
                "Name": "Нет файла",
                "MediaSources": [],
                "UserData": {},
            },
            {
                "Id": "ep-3",
                "ParentIndexNumber": 2,
                "IndexNumber": 3,
                "Name": "Третья",
                "MediaSources": [{"Container": "mkv"}],
                "UserData": {"PlaybackPositionTicks": 50, "RunTimeTicks": 100},
            },
        ]


def test_playback_plan_reports_season_and_episode(monkeypatch):
    monkeypatch.setattr(playback, "jellyfin", lambda: _EpisodeJellyfin())

    data = playback.plan("ep-3")

    assert (data.season, data.episode) == (2, 3)


def test_playback_seasons_groups_episodes(monkeypatch):
    monkeypatch.setattr(playback, "jellyfin", lambda: _EpisodeJellyfin())

    data = playback.seasons("ep-3")

    assert data["series_id"] == "s1"
    assert [season["season"] for season in data["seasons"]] == [1, 2]
    assert [episode["number"] for episode in data["seasons"][0]["episodes"]] == [1]
    assert data["seasons"][0]["episodes"][0]["watched"] is True
    assert data["seasons"][1]["episodes"][0]["progress"] == 0.5


def test_playback_seasons_reads_runtime_from_item(monkeypatch):
    """RunTimeTicks приходит на элементе, а не внутри UserData."""
    from app.services.jellyfin import TICKS

    class FakeJellyfin:
        def item(self, item_id: str):
            return {"Id": item_id, "Type": "Series"}

        def series_episodes_sorted(self, _series_id: str) -> list[dict]:
            return [
                {
                    "Id": "ep-near",
                    "ParentIndexNumber": 1,
                    "IndexNumber": 1,
                    "Name": "Почти досмотрена",
                    "RunTimeTicks": 1000 * TICKS,
                    "MediaSources": [{"Container": "mkv"}],
                    "UserData": {"PlaybackPositionTicks": 985 * TICKS},
                },
                {
                    "Id": "ep-half",
                    "ParentIndexNumber": 1,
                    "IndexNumber": 2,
                    "Name": "Половина",
                    "RunTimeTicks": 1000 * TICKS,
                    "MediaSources": [{"Container": "mkv"}],
                    "UserData": {"PlaybackPositionTicks": 500 * TICKS},
                },
            ]

    monkeypatch.setattr(playback, "jellyfin", lambda: FakeJellyfin())

    episodes = playback.seasons("ep-near")["seasons"][0]["episodes"]
    assert episodes[0]["watched"] is True
    assert episodes[0]["progress"] == 1.0
    assert episodes[1]["watched"] is False
    assert episodes[1]["progress"] == 0.5


def test_playback_seasons_defaults_missing_season_to_first(monkeypatch):
    class FlatSeasonJellyfin(_EpisodeJellyfin):
        def series_episodes_sorted(self, _series_id: str) -> list[dict]:
            return [
                {
                    "Id": "ep-1",
                    "ParentIndexNumber": None,
                    "IndexNumber": 1,
                    "Name": "Первая",
                    "MediaSources": [{"Container": "mp4"}],
                    "UserData": {},
                },
                {
                    "Id": "ep-2",
                    "ParentIndexNumber": None,
                    "IndexNumber": 2,
                    "Name": "Вторая",
                    "MediaSources": [{"Container": "mp4"}],
                    "UserData": {},
                },
            ]

    monkeypatch.setattr(playback, "jellyfin", lambda: FlatSeasonJellyfin())

    data = playback.seasons("ep-1")

    assert [season["season"] for season in data["seasons"]] == [1]
    assert [episode["number"] for episode in data["seasons"][0]["episodes"]] == [1, 2]
