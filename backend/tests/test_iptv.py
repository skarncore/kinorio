from __future__ import annotations


def test_iptv_channels_in_mock(client):
    response = client.get("/api/iptv/channels")
    assert response.status_code == 200
    channels = response.json()
    assert len(channels) == 7
    first = next(item for item in channels if item["name"] == "Первый канал")
    assert first["source"] == "provider"
    assert first["now"] is not None
    assert first["group"] == "Федеральные"
    assert sum(1 for item in channels if item["group"] == "Федеральные") >= 3
    geo = [item for item in channels if item["group"] == "Гео-блок"]
    assert len(geo) == 1
    assert geo[0]["source"] == "catalog"
    assert first["url"].startswith("https://")
    assert first["now"]["start"].endswith("+03:00")


def test_iptv_guide_for_today(client):
    response = client.get("/api/iptv/guide")
    assert response.status_code == 200
    guide = response.json()
    assert guide["timezone"] == "Europe/Moscow"
    assert guide["channels"]
    programs = [
        program
        for channel in guide["channels"]
        for program in channel["programs"]
    ]
    assert programs
    assert programs[0]["title"]


def test_iptv_settings_can_be_saved(client):
    response = client.patch(
        "/api/iptv/settings",
        json={
            "playlist_url": "http://example.invalid/list.m3u",
            "epg_url": "http://example.invalid/epg.xml",
        },
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["playlist_url"] == "http://example.invalid/list.m3u"
    assert payload["epg_url"] == "http://example.invalid/epg.xml"
    assert payload["configured"] is True


def test_playlist_parses_comma_inside_quotes():
    from app.services.iptv import parse_playlist

    text = (
        '#EXTM3U\n'
        '#EXTINF:-1 tvg-id="sts" http-user-agent="Mozilla/5.0 (X11; Linux), like Gecko" '
        'group-title="Family",STS Love\n'
        "https://example.invalid/sts.m3u8\n"
    )
    channels = parse_playlist(text)
    assert channels[0].name == "STS Love"
    assert channels[0].id == "sts"
    assert channels[0].group == "Family"


def test_proxy_blocks_loopback(client):
    response = client.get("/api/iptv/logo", params={"url": "http://127.0.0.1:8096/logo.png"})
    assert response.status_code == 400


def test_iptv_check_state_endpoint(client):
    response = client.get("/api/iptv/check")
    assert response.status_code == 200
    payload = response.json()
    assert {
        "running",
        "started_at",
        "finished_at",
        "total",
        "done",
        "ok",
        "failed",
        "current",
    } <= set(payload)
    assert payload["running"] is False


def test_iptv_check_manual_start(client):
    response = client.post("/api/iptv/check")
    assert response.status_code == 202


def test_iptv_channel_has_streams_with_metadata(client):
    channels = client.get("/api/iptv/channels").json()
    channel = channels[0]
    assert channel["streams"]
    stream = channel["streams"][0]
    assert {
        "stream_id",
        "url",
        "stream_type",
        "source_name",
        "source_type",
        "is_official",
        "priority",
        "resolution",
        "bitrate",
        "availability",
        "last_checked",
    } <= set(stream)
    assert channel["source_name"]
    assert channel["availability"] in {"online", "offline", "unknown"}


def test_best_stream_prefers_resolution_then_priority():
    from app.services.iptv import Stream, _best_stream

    streams = [
        Stream(stream_id="720-official", url="a", resolution="720p", priority=1),
        Stream(stream_id="1080-catalog", url="b", resolution="1080p", priority=4),
        Stream(stream_id="1080-provider", url="c", resolution="1080p", priority=2),
    ]
    assert _best_stream(streams).stream_id == "1080-provider"


def test_best_stream_skips_offline_and_hides_nothing_without_checks():
    from app.services.iptv import Stream, _best_stream

    streams = [
        Stream(stream_id="off", url="a", resolution="4K", availability="offline"),
        Stream(stream_id="unknown", url="b", availability="unknown"),
    ]
    assert _best_stream(streams).stream_id == "unknown"
    assert _best_stream([streams[0]]) is None


def test_duplicate_streams_are_not_added():
    from app.services import iptv

    for channel, _source in iptv._all_channels(apply_checks=False):
        urls = [stream.url for stream in channel.streams]
        assert urls
        assert len(urls) == len(set(urls))
        assert channel.url in urls


MATCHTV_PAGE = """
$R[228]=[$R[229]={id:10,tvChannelId:130,alias:"matchtv",name:"Матч ТВ",url:"/channel/matchtv",schedule:$R[230]=[
$R[231]={time:"23:00",title:"\\"Хоккей\\" [12+]",genre:"хоккей",current:!1,image:null,url:null,ageRating:"12+"},
$R[232]={time:"01:00",title:"Новости [0+]",genre:"",current:!0,image:null,url:null,ageRating:"0+"}]},
$R[233]={id:11,tvChannelId:131,alias:"football",name:"Футбол 1",schedule:$R[234]=[
$R[235]={time:"10:00",title:"Чемпионат Италии",genre:"футбол",current:!1,image:null,url:null,ageRating:"6+"}]}]
"""


def test_parse_matchtv_schedule_and_day_rollover():
    from datetime import date

    from app.services.iptv_epg import parse_matchtv

    programs = parse_matchtv(MATCHTV_PAGE, date(2026, 11, 12))
    assert [item["title"] for item in programs] == ['"Хоккей" [12+]', "Новости [0+]"]
    assert programs[0]["start"].isoformat() == "2026-11-12T23:00:00+03:00"
    assert programs[0]["stop"].isoformat() == "2026-11-13T01:00:00+03:00"
    assert programs[1]["start"].isoformat() == "2026-11-13T01:00:00+03:00"
    assert programs[0]["category"] == "хоккей"


def test_official_programs_win_over_xmltv():
    from datetime import datetime

    from app.services.iptv import MSK, Channel, _day_programs

    channel = Channel(
        id="Match.ru", name="Матч ТВ", group=None, logo=None, url="u", tvg_id="Match.ru"
    )
    xmltv_item = {
        "start": datetime(2026, 11, 12, 10, 0, tzinfo=MSK),
        "stop": datetime(2026, 11, 12, 12, 0, tzinfo=MSK),
        "title": "Старая сетка",
        "source": "teleguide.info",
        "source_type": "xmltv",
        "is_official": False,
    }
    official_item = {
        "start": datetime(2026, 11, 12, 10, 30, tzinfo=MSK),
        "stop": datetime(2026, 11, 12, 11, 30, tzinfo=MSK),
        "title": "Официальная передача",
        "source": "Матч ТВ",
        "source_type": "official",
        "is_official": True,
    }
    gap_item = {
        "start": datetime(2026, 11, 12, 13, 0, tzinfo=MSK),
        "stop": datetime(2026, 11, 12, 14, 0, tzinfo=MSK),
        "title": "Из XMLTV",
        "source": "teleguide.info",
        "source_type": "xmltv",
        "is_official": False,
    }
    day_data = {
        "ids": {"Match.ru": [xmltv_item, gap_item]},
        "names": {},
        "official": {"Match.ru": [official_item]},
    }
    titles = [item["title"] for item in _day_programs(day_data, channel)]
    assert titles == ["Официальная передача", "Из XMLTV"]


def test_single_failure_does_not_mark_stream_dead(monkeypatch):
    from app.services import iptv

    monkeypatch.setattr(
        iptv, "cached_probe", lambda _url: {"ok": False, "fail_count": 1}
    )
    stream = iptv.Stream(stream_id="s", url="u")
    iptv._apply_probe(stream, True)
    assert stream.availability == "unknown"


def test_channels_stay_visible_when_all_streams_offline(client, monkeypatch):
    from app.services import iptv

    monkeypatch.setattr(
        iptv, "cached_probe", lambda _url: {"ok": False, "fail_count": 2}
    )
    items = iptv.channels()
    assert len(items) == 7
    assert all(item["availability"] == "offline" for item in items)
    assert all(item["streams"] for item in items)


def test_rewrite_mpd_goes_through_proxy():
    from app.services.iptv import rewrite_mpd

    mpd = (
        '<MPD><Period><BaseURL>/base/</BaseURL>'
        '<SegmentTemplate media="../../../dash-live2/seg-$Number%09d$.mp4" '
        'initialization="init.mp4"/></Period></MPD>'
    )
    result = rewrite_mpd(
        mpd, "https://cdn.example.com/dash-live2/streams/1tv-dvr/1tvdash.mpd?e=1"
    )
    assert "/api/iptv/dash?url=" in result
    assert "cdn.example.com%2Fdash-live2%2Fseg-$Number%09d$.mp4" in result
    assert "initialization=\"/api/iptv/dash?url=" in result
    assert "<BaseURL>/api/iptv/dash?url=" in result


def test_one_tv_stream_marker_is_dash():
    from app.services import iptv

    assert iptv._stream_type(iptv.ONE_TV_STREAM) == "dash"
    assert iptv.ONE_TV_STREAM in iptv.EXTRA_STREAMS["ChannelOne.ru"]


def test_epg_name_aliases_match_broadcast_titles():
    from app.services import iptv

    # в XMLTV эти каналы называются иначе, чем в каталоге потоков
    assert iptv._epg_name_key("Россия К") == iptv._epg_name_key("Культура")
    assert iptv._epg_name_key("Спас") == iptv._epg_name_key("Спас ТВ")
    # остальные названия не переписываются
    assert iptv._epg_name_key("Первый канал") == "первый канал"


def test_epg_aliases_give_programs_to_russia_k_and_spas():
    from datetime import datetime

    from app.services.iptv import MSK, Channel, _day_programs, _epg_name_key

    def program(title: str, hour: int) -> dict:
        return {
            "start": datetime(2026, 11, 12, hour, 0, tzinfo=MSK),
            "stop": datetime(2026, 11, 12, hour + 1, 0, tzinfo=MSK),
            "title": title,
            "source": "teleguide.info",
            "source_type": "xmltv",
            "is_official": False,
        }

    # так индекс by_name строится из display-name XMLTV
    day_data = {
        "ids": {},
        "names": {
            _epg_name_key("Культура"): [program("Новости культуры", 10)],
            _epg_name_key("Спас ТВ"): [program("Прямая линия", 11)],
        },
        "official": {},
    }
    russia_k = Channel(
        id="RussiaK.ru", name="Россия К", group=None, logo=None, url="u", tvg_id="RussiaK.ru"
    )
    spas = Channel(
        id="TelekanalSpas.ru",
        name="Спас",
        group=None,
        logo=None,
        url="u",
        tvg_id="TelekanalSpas.ru",
    )
    assert [item["title"] for item in _day_programs(day_data, russia_k)] == [
        "Новости культуры"
    ]
    assert [item["title"] for item in _day_programs(day_data, spas)] == ["Прямая линия"]


def test_spas_cdn_is_registered_as_reserve_stream():
    from app.services import iptv

    assert (
        "https://tvspas.mediacdn.ru/cdn/spas/playlist.m3u8"
        in iptv.EXTRA_STREAMS["TelekanalSpas.ru"]
    )


def test_stream_permission_classification():
    from app.services import iptv

    assert iptv._permission(iptv.ONE_TV_STREAM, "official") == (
        "official_public",
        "https://www.1tv.ru/live",
    )
    assert iptv._permission(
        "https://live.smotrim.ru/vgtrk/0/russia1-hd/index.m3u8", "free-tv"
    ) == ("official_web_player", "https://smotrim.ru/")
    assert iptv._permission(
        "http://192.0.2.241/kanal_1/index.m3u8", "catalog"
    ) == ("public_catalog", None)
    assert iptv._permission("https://example.com/a.m3u8", "provider") == (
        "user_playlist",
        None,
    )


def test_channels_api_reports_source_permission(client):
    allowed = {
        "official_public",
        "official_web_player",
        "licensed_partner",
        "public_catalog",
        "user_playlist",
        "subscription",
        "drm",
        "unverified",
        "unavailable",
    }
    channels = client.get("/api/iptv/channels").json()
    assert channels
    for channel in channels:
        assert channel["permission"] in allowed
        for stream in channel["streams"]:
            assert stream["permission"] in allowed
            assert "source_page" in stream


def test_2x2_has_catalog_reserve_streams():
    from app.services import iptv

    reserves = iptv.CATALOG_STREAMS["2x2.ru"]
    assert reserves == [iptv._NGENIX.format("CH_2X2")]
    # резерв из каталога не выдаёт себя за официальный источник
    stream = iptv._make_stream(reserves[0], "catalog")
    assert stream.source_type == "catalog"
    assert stream.permission == "public_catalog"
    assert stream.source_page is None


def test_reserve_streams_cover_checked_channels():
    from app.services import iptv

    assert len(iptv.RESERVE_STREAMS) == 25
    for tvg_id in (
        "ChannelOne.ru",
        "Russia1.ru",
        "NTV.ru",
        "Karusel.ru",
        "TNT.ru",
        "TelekanalSpas.ru",
    ):
        url = iptv.RESERVE_STREAMS[tvg_id][0]
        assert url.startswith("https://zabava-htlive.cdn.ngenix.net/hls/")


def test_reserve_stream_never_outranks_working_stream():
    from app.services import iptv

    working = iptv.Stream(stream_id="a", url="u1", resolution="SD", priority=4)
    reserve = iptv.Stream(
        stream_id="b", url="u2", resolution="1080p", priority=5, reserve=True
    )
    assert iptv._best_stream([working, reserve]) is working
    # если обычные потоки мертвы, резерв становится основным
    working.availability = "offline"
    assert iptv._best_stream([working, reserve]) is reserve


def test_net_guard_blocks_private_and_metadata():
    import pytest

    from app.services import net_guard

    for url in (
        "http://10.0.0.1/x.m3u8",
        "http://10.0.0.1/x.m3u8",
        "http://169.254.169.254/latest/meta-data",
        "http://0.0.0.0/x.m3u8",
        "http://[fd00::1]/x.m3u8",
    ):
        with pytest.raises(ValueError):
            net_guard.assert_allowed_url(url)


def test_net_guard_allows_public_ip():
    from app.services import net_guard

    net_guard.assert_allowed_url("http://8.8.8.8/x.m3u8")


def test_net_guard_allow_list(monkeypatch):
    from app.config import get_settings
    from app.services import net_guard

    monkeypatch.setattr(get_settings(), "iptv_allow_hosts", "10.0.0.1")
    net_guard.assert_allowed_url("http://10.0.0.1/x.m3u8")


def test_net_guard_does_not_follow_redirect_into_private(monkeypatch):
    import pytest

    from app.services import net_guard

    class FakeResponse:
        def __init__(self, status, location=None):
            self.status_code = status
            self.headers = {"location": location} if location else {}

    calls: list[str] = []

    class FakeHttp:
        def request(self, service, method, url, **kwargs):
            calls.append(url)
            return FakeResponse(302, "http://10.0.0.5/secret")

    monkeypatch.setattr(net_guard, "get_http", lambda: FakeHttp())
    with pytest.raises(ValueError):
        net_guard.safe_get("iptv", "http://8.8.8.8/x.m3u8")
    # запроса на внутренний адрес не было вовсе
    assert calls == ["http://8.8.8.8/x.m3u8"]


def test_iptv_settings_rejects_private_playlist(client):
    response = client.patch(
        "/api/iptv/settings", json={"playlist_url": "http://10.0.0.10/list.m3u"}
    )
    assert response.status_code == 400


def test_warm_logos_skips_cached_and_limits(monkeypatch):
    from app.services import iptv

    calls: list[str] = []
    monkeypatch.setattr(iptv, "fetch_logo", lambda url: calls.append(url) or (b"x", "image/png"))
    monkeypatch.setattr(iptv, "cache", type("C", (), {"contains": staticmethod(lambda key: key.endswith("cached"))}))
    monkeypatch.setattr(iptv, "logo_cache_key", lambda url: f"key-{url}")
    monkeypatch.setattr(iptv.time, "sleep", lambda value: None)
    iptv._logo_warming = False

    iptv.warm_logos(
        [{"logo": "a"}, {"logo": "b"}, {"logo": "cached"}, {"logo": "c"}],
        limit=2,
        pause=0,
    )
    for _ in range(50):
        if not iptv._logo_warming:
            break
        iptv.time.sleep(0.01)

    assert calls == ["a", "b"]


def test_fetch_logo_caches_image(monkeypatch):
    from app.services import iptv

    class FakeResponse:
        content = b"png"
        headers = {"content-type": "image/png"}

    monkeypatch.setattr(iptv.net_guard, "safe_get", lambda *a, **k: FakeResponse())
    iptv.cache.invalidate_service("iptv")

    first = iptv.fetch_logo("http://cdn.example/logo.png")
    assert first == (b"png", "image/png")
    assert iptv.cache.contains(iptv.logo_cache_key("http://cdn.example/logo.png"))

    # второй раз — из кэша, без сетевого вызова
    monkeypatch.setattr(
        iptv.net_guard, "safe_get", lambda *a, **k: (_ for _ in ()).throw(AssertionError)
    )
    assert iptv.fetch_logo("http://cdn.example/logo.png") == (b"png", "image/png")


def test_prefetch_probes_feeds_cached_probe():
    from app.services import iptv

    iptv.cache.invalidate_service("iptv")
    url_a = "https://a.example/stream.m3u8"
    url_b = "https://b.example/stream.m3u8"
    iptv.cache.set("iptv", iptv._probe_key(url_a), {"ok": True, "quality": "1080p"}, 60)
    iptv.cache.set("iptv", iptv._probe_key(url_b), {"ok": False, "fail_count": 2}, 60)

    probes = iptv._prefetch_probes({url_a, url_b})
    assert probes[url_a]["quality"] == "1080p"
    assert probes[url_b]["fail_count"] == 2

    iptv._probe_local.values = probes
    try:
        assert iptv.cached_probe(url_a)["ok"] is True
        assert iptv.cached_probe("https://c.example/stream.m3u8") is None
    finally:
        del iptv._probe_local.values


def test_channels_served_from_fresh_cache(monkeypatch):
    from types import SimpleNamespace

    from app.services import iptv

    settings = SimpleNamespace(
        is_mock=False,
        iptv_playlist_url="",
        iptv_catalog_url="https://example.com/ru.m3u",
        iptv_epg_url="",
        iptv_catalog_enabled=False,
    )
    monkeypatch.setattr(iptv, "get_settings", lambda: settings)
    builds: list[int] = []

    def build() -> list[dict]:
        builds.append(1)
        return [{"id": "channel"}]

    monkeypatch.setattr(iptv, "_build_channels", build)
    iptv.cache.invalidate_service("iptv")

    first = iptv.channels()
    second = iptv.channels()

    assert first == second == [{"id": "channel"}]
    assert len(builds) == 1
