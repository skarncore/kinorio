from __future__ import annotations

import re
from types import SimpleNamespace

from app.services import arr_profiles


def _settings(**overrides):
    base = dict(
        download_movie_sources="web-dl,bdrip,bluray,remux",
        download_movie_quality="1080p",
        download_movie_channels="5.1",
        download_movie_lossless=True,
        download_movie_lossless_only=False,
        download_movie_channels_only=False,
        download_ru_studios="LostFilm,RHS,HDRezka",
        download_ru_types="dub,mvo,dvo,avo",
        download_ru_priority_studios="LostFilm,HDRezka,RHS",
        download_ru_priority_score=20,
        download_ru_dub_score=20,
        download_ru_mvo_score=10,
        download_ru_dvo_score=5,
        download_ru_avo_score=-20,
        download_exclude_3d=False,
    )
    base.update(overrides)
    return SimpleNamespace(**base)


def setup_function(_func):
    arr_profiles.reset_format_cache()


def test_studio_regex_matches_only_selected_studios():
    regex = arr_profiles.studio_regex(["LostFilm"])
    assert regex
    assert re.search(regex, "Film [LostFilm] 1080p")
    assert not re.search(regex, "Film [RHS] 1080p")


def test_avo_regex_ignores_releases_with_better_audio():
    regex = arr_profiles.avo_only_regex()
    assert regex
    assert re.search(regex, "Фильм AVO 1080p")
    assert re.search(regex, "Фильм Одноголосый 1080p")
    assert not re.search(regex, "Фильм MVO + AVO 1080p")
    assert not re.search(regex, "Фильм Дубляж + AVO 1080p")
    assert not re.search(regex, "Фильм DUB RUS + AVO 1080p")
    assert not re.search(regex, "Фильм DVO + AVO 1080p")


def test_build_plan_adds_priority_and_type_scores(monkeypatch):
    monkeypatch.setattr(arr_profiles, "get_settings", lambda: _settings())
    monkeypatch.setattr(
        arr_profiles,
        "_get",
        lambda _service, _path: {
            "items": [
                {
                    "quality": {"id": 7, "name": "Bluray-1080p"},
                    "allowed": True,
                }
            ]
        },
    )
    monkeypatch.setattr(
        arr_profiles, "_ru_format", lambda _service: {"id": 1, "name": arr_profiles.RU_CUSTOM_FORMAT}
    )
    monkeypatch.setattr(
        arr_profiles,
        "_find_channels",
        lambda _service, _channels: {"id": 2, "name": arr_profiles.CHANNELS_NAME["5.1"]},
    )
    monkeypatch.setattr(arr_profiles, "_find_lossless", lambda _service: None)
    monkeypatch.setattr(arr_profiles, "_find_av1", lambda _service: None)
    monkeypatch.setattr(arr_profiles, "_find_xvid", lambda _service: None)

    plan = arr_profiles.build_plan("radarr", "Test", "movie", 1)

    scores = {item["name"]: item["score"] for item in plan["formatItems"]}
    assert scores[arr_profiles.RU_CUSTOM_FORMAT] == 100
    assert scores[arr_profiles.RU_PRIORITY_NAME] == 20
    assert scores[arr_profiles.RU_TYPE_NAMES["dub"]] == 20
    assert scores[arr_profiles.RU_TYPE_NAMES["mvo"]] == 10
    assert scores[arr_profiles.RU_TYPE_NAMES["dvo"]] == 5
    assert scores[arr_profiles.RU_TYPE_NAMES["avo"]] == -20
    # штраф AVO опускает порог, чтобы единственная дорожка не отбрасывалась
    assert plan["min_format_score"] == 80
    assert plan["ru_formats"][0]["name"] == arr_profiles.RU_PRIORITY_NAME


def test_build_plan_without_avo_keeps_threshold(monkeypatch):
    monkeypatch.setattr(
        arr_profiles, "get_settings", lambda: _settings(download_ru_types="dub,mvo,dvo")
    )
    monkeypatch.setattr(
        arr_profiles,
        "_get",
        lambda _service, _path: {
            "items": [
                {
                    "quality": {"id": 7, "name": "Bluray-1080p"},
                    "allowed": True,
                }
            ]
        },
    )
    monkeypatch.setattr(
        arr_profiles, "_ru_format", lambda _service: {"id": 1, "name": arr_profiles.RU_CUSTOM_FORMAT}
    )
    monkeypatch.setattr(arr_profiles, "_find_channels", lambda _service, _ch: None)
    monkeypatch.setattr(arr_profiles, "_find_lossless", lambda _service: None)
    monkeypatch.setattr(arr_profiles, "_find_av1", lambda _service: None)
    monkeypatch.setattr(arr_profiles, "_find_xvid", lambda _service: None)

    plan = arr_profiles.build_plan("radarr", "Test", "movie", 1)

    names = {item["name"] for item in plan["formatItems"]}
    assert arr_profiles.RU_TYPE_NAMES["avo"] not in names
    assert plan["min_format_score"] == 100


def test_ensure_named_format_is_cached(monkeypatch):
    calls: list[tuple[str, str, str]] = []

    def fake_post(_service, _path, payload):
        calls.append(("post", payload["name"], payload["specifications"][0]["fields"][0]["value"]))
        return {"id": 42, "name": payload["name"]}

    monkeypatch.setattr(arr_profiles, "_find_named_format", lambda _service, _name: None)
    monkeypatch.setattr(arr_profiles, "_post", fake_post)

    first = arr_profiles.ensure_named_format("radarr", "Test CF", "(?i)test")
    second = arr_profiles.ensure_named_format("radarr", "Test CF", "(?i)test")

    assert first == second == {"id": 42, "name": "Test CF"}
    assert calls == [("post", "Test CF", "(?i)test")]


def test_hdtv_2160p_never_allowed_in_4k_profiles():
    resolutions = {"4k", "1080p"}
    sources = {"web-dl", "webrip", "hdtv", "bdrip"}
    # HDTV-2160p (ТВ-вещание/апскейл) не должен считаться апгрейдом
    assert not arr_profiles._quality_allowed("HDTV-2160p", resolutions, sources)
    # 1080p HDTV остаётся запасным, настоящие 4K — WEBDL/Bluray
    assert arr_profiles._quality_allowed("HDTV-1080p", resolutions, sources)
    assert arr_profiles._quality_allowed("WEBDL-2160p", resolutions, sources)
    assert arr_profiles._quality_allowed("Bluray-2160p", resolutions, sources)
