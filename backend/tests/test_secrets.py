from __future__ import annotations

from cryptography.fernet import Fernet

from app.config import get_settings
from app.db import SessionLocal
from app.models import Setting
from app.runtime_settings import OVERRIDES_KEY, load_overrides, save_service
from app.secrets import PREFIX, decrypt_secrets, encrypt_secrets


def test_encrypt_roundtrip(monkeypatch):
    monkeypatch.setattr(get_settings(), "secrets_key", Fernet.generate_key().decode())

    encrypted = encrypt_secrets({"jellyfin_api_key": "super-secret", "jellyfin_url": "http://x"})

    assert encrypted["jellyfin_api_key"].startswith(PREFIX)
    assert encrypted["jellyfin_url"] == "http://x"
    assert decrypt_secrets(encrypted)["jellyfin_api_key"] == "super-secret"


def test_save_service_stores_ciphertext(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "secrets_key", Fernet.generate_key().decode())

    with SessionLocal() as db:
        save_service(
            db,
            "jellyfin",
            url="http://192.0.2.10:8096",
            api_key="super-secret-key",
        )
        row = db.get(Setting, OVERRIDES_KEY)
        assert row is not None
        assert "super-secret-key" not in row.value_json
        assert PREFIX in row.value_json

    assert settings.jellyfin_api_key == "super-secret-key"


def test_legacy_plaintext_still_loads(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "secrets_key", Fernet.generate_key().decode())
    with SessionLocal() as db:
        db.add(
            Setting(
                key=OVERRIDES_KEY,
                value_json='{"jellyfin_api_key": "legacy-key", "jellyfin_url": "http://x"}',
            )
        )
        db.commit()

    load_overrides()

    assert settings.jellyfin_api_key == "legacy-key"


def test_broken_ciphertext_is_ignored(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "secrets_key", Fernet.generate_key().decode())
    with SessionLocal() as db:
        db.add(
            Setting(
                key=OVERRIDES_KEY,
                value_json='{"jellyfin_api_key": "enc:v1:broken"}',
            )
        )
        db.commit()

    assert "jellyfin_api_key" not in decrypt_secrets({"jellyfin_api_key": "enc:v1:broken"})
    load_overrides()
    assert settings.jellyfin_api_key != "enc:v1:broken"
