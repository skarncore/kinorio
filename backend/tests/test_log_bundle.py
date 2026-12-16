from __future__ import annotations

import io
import zipfile

from app.services import log_bundle


def _zip_files(data: bytes) -> dict[str, str]:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return {
            name: archive.read(name).decode("utf-8", "replace")
            for name in archive.namelist()
        }


def test_redact_removes_known_secret_and_headers(monkeypatch):
    monkeypatch.setattr(log_bundle, "_known_secrets", lambda: ["super-secret-123"])
    text = (
        "GET /x?api_key=abc123&y=1\n"
        "token=deadbeef\n"
        "Authorization: Bearer abc.def.ghi\n"
        "Cookie: SID=abcdef; other=1\n"
        "value super-secret-123\n"
    )
    cleaned = log_bundle.redact(text)
    assert "super-secret-123" not in cleaned
    assert "abc123" not in cleaned
    assert "deadbeef" not in cleaned
    assert "abc.def.ghi" not in cleaned
    assert "SID=abcdef" not in cleaned


def test_build_redacts_every_service(monkeypatch):
    monkeypatch.setattr(log_bundle, "_known_secrets", lambda: ["super-secret-123"])
    monkeypatch.setattr(
        log_bundle,
        "_cinepick_logs",
        lambda: [("cinepick/api.log", "api_key=super-secret-123")],
    )
    monkeypatch.setattr(
        log_bundle, "_arr_logs", lambda *args, **kwargs: "Authorization: Bearer super-secret-123"
    )
    monkeypatch.setattr(
        log_bundle, "_jellyfin_logs", lambda: "token=super-secret-123"
    )
    monkeypatch.setattr(
        log_bundle, "_qbittorrent_logs", lambda: "password=super-secret-123"
    )

    data, filename = log_bundle.build()
    files = _zip_files(data)

    assert filename.startswith("cinepick-logs-")
    assert "meta.json" in files
    assert "cinepick/api.log" in files
    assert "radarr/log.txt" in files
    assert "jellyfin/log.txt" in files
    assert "qbittorrent/log.txt" in files
    assert all("super-secret-123" not in text for text in files.values())


def test_logs_endpoint_returns_zip(client, monkeypatch):
    monkeypatch.setattr(
        log_bundle, "build", lambda: (b"PK\x03\x04test", "cinepick-logs-test.zip")
    )
    response = client.get("/api/settings/diagnostics/logs")
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/zip"
    assert "cinepick-logs-test.zip" in response.headers["content-disposition"]
