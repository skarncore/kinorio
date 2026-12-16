from __future__ import annotations

import httpx
import pytest

from app.services import qbittorrent as qbt


@pytest.fixture(autouse=True)
def _reset_login_cache():
    qbt._cookie = None
    qbt._cookie_at = 0.0
    yield
    qbt._cookie = None
    qbt._cookie_at = 0.0


class FakeSettings:
    qbittorrent_url = "http://qbittorrent.local:8080"
    qbittorrent_username = "admin"
    qbittorrent_password = "secret"


class FakeHttp:
    """Общий httpx-клиент: ответ логина и отдельно содержимое cookie-jar."""

    def __init__(
        self, status: int = 204, *, set_cookie: str | None = None, jar: str | None = None
    ) -> None:
        headers = {"set-cookie": set_cookie} if set_cookie else {}
        request = httpx.Request("POST", "http://qbittorrent.local:8080/api/v2/auth/login")
        self.response = httpx.Response(status, headers=headers, request=request)
        self.jar = jar
        self.calls: list[str] = []

    def request(self, _service, method, url, **_kwargs):
        self.calls.append(f"{method} {url}")
        return self.response

    def cookie(self, _url, _needle):
        return self.jar


def _client() -> qbt.QBittorrentClient:
    client = qbt.QBittorrentClient()
    client.settings = FakeSettings()
    client.mock = False
    client.enabled = True
    return client


def test_file_priorities_use_pipe_separator(monkeypatch):
    """qBittorrent 5.x: id файлов через «|», иначе 400 invalid integer."""
    calls: list[dict] = []

    class FakePostHttp:
        def request(self, _service, method, url, **kwargs):
            calls.append({"url": url, "data": kwargs.get("data")})
            request = httpx.Request("POST", url)
            return httpx.Response(200, request=request)

    client = _client()
    qbt._cookie = "SID=test"
    qbt._cookie_at = __import__("time").monotonic()
    monkeypatch.setattr(qbt, "get_http", lambda: FakePostHttp())
    monkeypatch.setattr(client, "files", lambda _hash: [
        {"index": 0, "name": "a.mkv"},
        {"index": 1, "name": "b.srt"},
        {"index": 2, "name": "c.srt"},
    ])
    client.set_file_priorities("abc", [0])

    prio = [c for c in calls if c["url"].endswith("/filePrio")]
    assert prio
    assert all("," not in str(c["data"]["id"]) for c in prio)
    assert prio[0]["data"]["id"] == "1|2"
    assert prio[1]["data"]["id"] == "0"


def test_add_returns_hash_from_added_torrent_ids(monkeypatch):
    """qBittorrent 5.x: хеш берём из added_torrent_ids, по имени не найти."""
    import httpx

    class FakePostHttp:
        def request(self, _service, method, url, **_kwargs):
            request = httpx.Request(method, url)
            return httpx.Response(
                200,
                request=request,
                json={
                    "added_torrent_ids": ["8F165DE6ED7F350238E6CABAE024605546EB1C32"],
                    "success_count": 1,
                    "pending_count": 0,
                },
            )

    client = _client()
    qbt._cookie = "SID=test"
    qbt._cookie_at = __import__("time").monotonic()
    monkeypatch.setattr(qbt, "get_http", lambda: FakePostHttp())

    added = client.add("http://proxy.local:8192/download/tracker-a?t=42")

    assert added == "8f165de6ed7f350238e6cabae024605546eb1c32"


def test_add_returns_magnet_hash(monkeypatch):
    """4.x отвечает текстом «Ok.» — хеш берём из магнита."""
    import httpx

    class FakePostHttp:
        def request(self, _service, method, url, **_kwargs):
            request = httpx.Request(method, url)
            return httpx.Response(200, request=request, text="Ok.")

    client = _client()
    qbt._cookie = "SID=test"
    qbt._cookie_at = __import__("time").monotonic()
    monkeypatch.setattr(qbt, "get_http", lambda: FakePostHttp())

    added = client.add("magnet:?xt=urn:btih:DEADBEEFDEADBEEFDEADBEEFDEADBEEFDEADBEEF")

    assert added == "deadbeefdeadbeefdeadbeefdeadbeefdeadbeef"


def test_login_takes_cookie_from_jar(monkeypatch):
    """qBittorrent 5 отдаёт 204 без Set-Cookie, если SID уже жив в jar."""
    fake = FakeHttp(204, jar="QBT_SID_8080=abc")
    monkeypatch.setattr(qbt, "get_http", lambda: fake)

    assert _client()._login() == "QBT_SID_8080=abc"
    assert fake.calls == ["POST http://qbittorrent.local:8080/api/v2/auth/login"]


def test_login_prefers_set_cookie(monkeypatch):
    fake = FakeHttp(204, set_cookie="QBT_SID_8080=fresh; path=/")
    monkeypatch.setattr(qbt, "get_http", lambda: fake)

    assert _client()._login() == "QBT_SID_8080=fresh"


def test_login_without_cookie_raises(monkeypatch):
    fake = FakeHttp(204)
    monkeypatch.setattr(qbt, "get_http", lambda: fake)

    with pytest.raises(qbt.UpstreamError) as error:
        _client()._login()
    assert "no SID cookie" in str(error.value)


def test_cookie_is_cached_between_calls(monkeypatch):
    fake = FakeHttp(204, set_cookie="QBT_SID_8080=abc; path=/")
    monkeypatch.setattr(qbt, "get_http", lambda: fake)
    client = _client()

    assert client._login() == "QBT_SID_8080=abc"
    assert client._login() == "QBT_SID_8080=abc"
    assert len(fake.calls) == 1


def test_http_client_cookie_reads_jar():
    from app.http import HttpClient

    client = HttpClient()
    try:
        client._client.cookies.set(
            "QBT_SID_8080", "abc", domain="qbittorrent.local", path="/"
        )
        assert client.cookie("http://qbittorrent.local:8080", "SID") == "QBT_SID_8080=abc"
        assert client.cookie("http://other.local:8080", "SID") is None
    finally:
        client.close()


class FakeAnonymousHttp:
    """qBittorrent с bypass-аутентификацией: логин без Set-Cookie.

    API при этом доступно без cookie — проверяем именно это.
    """

    def __init__(self, probe_status: int = 200) -> None:
        self.probe_status = probe_status
        self.calls: list[str] = []

    def request(self, _service, method, url, **_kwargs):
        self.calls.append(f"{method} {url}")
        request = httpx.Request(method, url)
        if url.endswith("/api/v2/app/version"):
            return httpx.Response(self.probe_status, request=request)
        return httpx.Response(204, request=request)

    def cookie(self, _url, _needle):
        return None


def test_login_without_sid_works_when_auth_is_bypassed(monkeypatch):
    """204 без Set-Cookie и API без cookie: работаем без SID, не падаем."""
    fake = FakeAnonymousHttp(200)
    monkeypatch.setattr(qbt, "get_http", lambda: fake)

    assert _client()._login() == ""
    assert any("app/version" in call for call in fake.calls)


def test_login_without_sid_fails_when_api_needs_auth(monkeypatch):
    fake = FakeAnonymousHttp(403)
    monkeypatch.setattr(qbt, "get_http", lambda: fake)

    with pytest.raises(qbt.UpstreamError):
        _client()._login()


def test_anonymous_login_is_cached(monkeypatch):
    """Пустой SID кэшируется: иначе каждый вызов ходил бы в app/version."""
    fake = FakeAnonymousHttp(200)
    monkeypatch.setattr(qbt, "get_http", lambda: fake)
    client = _client()

    assert client._login() == ""
    assert client._login() == ""
    probes = [call for call in fake.calls if "app/version" in call]
    assert len(probes) == 1
