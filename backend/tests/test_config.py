from __future__ import annotations

from app.config import Settings


def make(**kwargs) -> Settings:
    return Settings(_env_file=None, **kwargs)


def test_placeholders_are_treated_as_unset():
    settings = make(
        tmdb_api_key="<CHANGE_ME_TMDB_API_KEY>",
        tmdb_access_token="<CHANGE_ME_TMDB_ACCESS_TOKEN>",
        jellyfin_url="<CHANGE_ME_JELLYFIN_URL>",
        jellyfin_api_key="<CHANGE_ME_JELLYFIN_API_KEY>",
        prowlarr_url="<CHANGE_ME_PROWLARR_URL>",
    )
    assert settings.tmdb_api_key == ""
    assert settings.tmdb_access_token == ""
    assert settings.jellyfin_url == ""
    assert settings.jellyfin_api_key == ""
    assert settings.prowlarr_url == ""


def test_auto_mock_with_placeholders():
    settings = make(
        mock_mode="auto",
        tmdb_api_key="<CHANGE_ME_TMDB_API_KEY>",
        tmdb_access_token="",
    )
    assert settings.is_mock is True


def test_auto_mock_disabled_by_real_tmdb_key():
    settings = make(mock_mode="auto", tmdb_api_key="real-key", tmdb_access_token="")
    assert settings.is_mock is False
