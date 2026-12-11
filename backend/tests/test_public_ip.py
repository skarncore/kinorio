from __future__ import annotations

from types import SimpleNamespace

from app import worker
from app.services import public_ip


def _settings(subdomain: str = "test-home", token: str = "secret") -> SimpleNamespace:
    return SimpleNamespace(duckdns_subdomain=subdomain, duckdns_token=token)


def test_is_ipv4_rejects_html_and_status_codes():
    assert public_ip.is_ipv4("203.0.113.7") is True
    assert public_ip.is_ipv4(" 198.51.100.9\n") is True
    assert public_ip.is_ipv4("502") is False
    assert public_ip.is_ipv4("<html>error</html>") is False
    assert public_ip.is_ipv4("256.1.1.1") is False


def test_current_ip_falls_back_to_second_source(monkeypatch):
    calls: list[str] = []

    class FakeHttp:
        def request(self, service, method, url, **_kwargs):
            calls.append(service)
            if service == "ipify":
                raise RuntimeError("timeout")
            return SimpleNamespace(text="198.51.100.9\n", status_code=200)

    monkeypatch.setattr(public_ip, "get_http", lambda: FakeHttp())

    assert public_ip.current_ip() == "198.51.100.9"
    assert calls == ["ipify", "ifconfig"]


def test_first_run_remembers_ip_without_notification(monkeypatch):
    updates: list[tuple] = []
    sent: list[str] = []
    monkeypatch.setattr(public_ip, "get_settings", _settings)
    monkeypatch.setattr(public_ip, "current_ip", lambda: "203.0.113.7")
    monkeypatch.setattr(
        public_ip, "update_duckdns", lambda *args: updates.append(args) or (True, "OK")
    )
    monkeypatch.setattr(public_ip, "_notify", lambda text: sent.append(text) or True)

    result = public_ip.run()

    assert result["changed"] is False
    assert updates == [("test-home", "secret", "203.0.113.7")]
    assert sent == []


def test_ip_change_updates_duckdns_and_notifies(monkeypatch):
    public_ip._save_state({"ip": "203.0.113.7", "duckdns": "ok"})
    sent: list[str] = []
    monkeypatch.setattr(public_ip, "get_settings", _settings)
    monkeypatch.setattr(public_ip, "current_ip", lambda: "198.51.100.9")
    monkeypatch.setattr(public_ip, "update_duckdns", lambda *_args: (True, "OK"))
    monkeypatch.setattr(public_ip, "_notify", lambda text: sent.append(text) or True)

    result = public_ip.run()

    assert result["changed"] is True
    assert len(sent) == 1
    assert "203.0.113.7 → 198.51.100.9" in sent[0]
    assert "duckdns.org обновлён" in sent[0]
    assert public_ip._load_state()["ip"] == "198.51.100.9"


def test_ip_change_is_reported_even_if_duckdns_fails(monkeypatch):
    """Смена IP — отдельное событие: сообщаем даже при ошибке DuckDNS."""
    public_ip._save_state({"ip": "203.0.113.7", "duckdns": "ok"})
    sent: list[str] = []
    monkeypatch.setattr(public_ip, "get_settings", _settings)
    monkeypatch.setattr(public_ip, "current_ip", lambda: "198.51.100.9")
    monkeypatch.setattr(public_ip, "update_duckdns", lambda *_args: (False, "KO"))
    monkeypatch.setattr(public_ip, "_notify", lambda text: sent.append(text) or True)

    public_ip.run()

    assert len(sent) == 1
    assert "203.0.113.7 → 198.51.100.9" in sent[0]
    assert "DuckDNS: ошибка — KO" in sent[0]
    state = public_ip._load_state()
    assert state["duckdns"] == "error"
    assert state["error"] == "KO"


def test_unconfigured_duckdns_skips_ip_lookup(monkeypatch):
    """Без DuckDNS не ходим за внешним IP: функция не используется."""
    calls: list[str] = []
    sent: list[str] = []
    monkeypatch.setattr(public_ip, "get_settings", lambda: _settings("", ""))
    monkeypatch.setattr(
        public_ip, "current_ip", lambda: calls.append("lookup") or "198.51.100.9"
    )
    monkeypatch.setattr(public_ip, "_notify", lambda text: sent.append(text) or True)

    result = public_ip.run()

    assert result == {"ok": True, "duckdns": "not configured"}
    assert calls == []
    assert sent == []


def test_lookup_failure_is_silent(monkeypatch):
    public_ip._save_state({"ip": "203.0.113.7"})
    sent: list[str] = []
    monkeypatch.setattr(public_ip, "get_settings", _settings)
    monkeypatch.setattr(public_ip, "current_ip", lambda: None)
    monkeypatch.setattr(public_ip, "_notify", lambda text: sent.append(text) or True)

    result = public_ip.run()

    assert result["ok"] is False
    assert sent == []


def test_worker_registers_public_ip_job(monkeypatch):
    ids: list[str] = []

    class FakeScheduler:
        def __init__(self, *_args, **_kwargs) -> None:
            pass

        def add_job(self, *_args, **kwargs) -> None:
            ids.append(str(kwargs.get("id")))

        def start(self) -> None:
            pass

    from apscheduler.schedulers import background

    monkeypatch.setattr(background, "BackgroundScheduler", FakeScheduler)
    monkeypatch.setattr(worker, "_load_runtime_settings", lambda: None)

    worker.start_worker()

    assert "public_ip_monitor" in ids


def test_identical_error_is_reported_once(monkeypatch):
    """Одна и та же ошибка DuckDNS не должна приходить каждые 10 минут."""
    public_ip._save_state({"ip": "203.0.113.7", "duckdns": "ok"})
    sent: list[str] = []
    monkeypatch.setattr(public_ip, "get_settings", _settings)
    monkeypatch.setattr(public_ip, "current_ip", lambda: "198.51.100.9")
    monkeypatch.setattr(public_ip, "update_duckdns", lambda *_args: (False, "KO"))
    monkeypatch.setattr(public_ip, "_notify", lambda text: sent.append(text) or True)

    public_ip.run()  # IP сменился, DuckDNS не принял — ушло сообщение о смене
    public_ip.run()  # тот же IP, повтор обновления — сообщение уже было
    public_ip.run()

    assert len(sent) == 1
    assert "203.0.113.7 → 198.51.100.9" in sent[0]
    assert "DuckDNS: ошибка — KO" in sent[0]


def test_new_error_text_is_reported_again(monkeypatch):
    public_ip._save_state({"ip": "203.0.113.7", "duckdns": "error", "error": "KO"})
    sent: list[str] = []
    monkeypatch.setattr(public_ip, "get_settings", _settings)
    monkeypatch.setattr(public_ip, "current_ip", lambda: "203.0.113.7")
    monkeypatch.setattr(public_ip, "update_duckdns", lambda *_args: (False, "timeout"))
    monkeypatch.setattr(public_ip, "_notify", lambda text: sent.append(text) or True)

    public_ip.run()

    assert len(sent) == 1
    assert "timeout" in sent[0]


def test_recovery_notifies_once(monkeypatch):
    public_ip._save_state({"ip": "203.0.113.7", "duckdns": "error", "error": "KO"})
    sent: list[str] = []
    monkeypatch.setattr(public_ip, "get_settings", _settings)
    monkeypatch.setattr(public_ip, "current_ip", lambda: "203.0.113.7")
    monkeypatch.setattr(public_ip, "update_duckdns", lambda *_args: (True, "OK"))
    monkeypatch.setattr(public_ip, "_notify", lambda text: sent.append(text) or True)

    public_ip.run()

    assert len(sent) == 1
    assert "снова обновляется" in sent[0]
    assert public_ip._load_state()["error"] is None
