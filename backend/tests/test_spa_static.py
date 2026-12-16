from __future__ import annotations

from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def _fresh_settings():
    """get_settings кэширован: после подмены env кэш надо сбросить."""
    from app.config import reset_settings_cache

    reset_settings_cache()
    yield
    reset_settings_cache()


def _client_with_dist(tmp_path: Path, monkeypatch):
    from fastapi.testclient import TestClient

    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html><title>ok</title>", encoding="utf-8")
    (dist / "assets" / "app.js").write_text("console.log(1)", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("SECRET", encoding="utf-8")

    monkeypatch.setenv("FRONTEND_DIST", str(dist))
    from app.config import reset_settings_cache

    reset_settings_cache()
    from app.main import create_app

    return TestClient(create_app()), tmp_path


def test_spa_serves_asset_and_index(tmp_path, monkeypatch):
    client, _ = _client_with_dist(tmp_path, monkeypatch)
    assert client.get("/assets/app.js").text == "console.log(1)"
    assert "ok" in client.get("/title/1").text


def test_spa_does_not_leak_files_outside_dist(tmp_path, monkeypatch):
    client, root = _client_with_dist(tmp_path, monkeypatch)
    # абсолютный путь в catch-all не должен открывать файлы вне dist
    for attack in ("//secret.txt", "/../secret.txt", "/..%2Fsecret.txt"):
        response = client.get(attack)
        assert response.status_code == 200
        assert "SECRET" not in response.text, attack
