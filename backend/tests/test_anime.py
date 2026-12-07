from __future__ import annotations


def test_anime_flag_by_language():
    from app.services.library import _anime_flag

    # Гибли: жанр 16 и японский оригинал
    assert _anime_flag(
        {"tmdb_id": 8392, "genre_ids": [14, 16, 10751], "original_language": "ja"}
    )
    # западная анимация — не аниме
    assert not _anime_flag(
        {"tmdb_id": 1022789, "genre_ids": [16], "original_language": "en"}
    )
    # японское кино без жанра 16 — не аниме
    assert not _anime_flag(
        {"tmdb_id": 1, "genre_ids": [28], "original_language": "ja"}
    )


def test_anime_flag_by_keyword(monkeypatch):
    from app.services import tmdb as tmdb_module
    from app.services.library import _anime_flag

    class FakeTmdb:
        def anime_keyword(self, tmdb_id: int, media_type: str = "movie") -> bool:
            return tmdb_id == 123

    monkeypatch.setattr(tmdb_module, "tmdb", lambda: FakeTmdb())
    # «Война Рохирримов»: язык en, но слово anime есть
    assert _anime_flag({"tmdb_id": 123, "genre_ids": [16], "original_language": "en"})
    assert not _anime_flag(
        {"tmdb_id": 999, "genre_ids": [16], "original_language": "en"}
    )


class _Settings:
    radarr_quality_profile_id = 7
    radarr_quality_profile_4k_id = 8
    radarr_quality_profile_animation_id = 9
    radarr_quality_profile_animation_4k_id = 11
    radarr_quality_profile_anime_id = 20
    radarr_quality_profile_anime_4k_id = 21
    sonarr_quality_profile_id = 7
    sonarr_quality_profile_720p_id = 8
    sonarr_quality_profile_4k_id = 10
    sonarr_quality_profile_anime_id = 30
    sonarr_quality_profile_anime_4k_id = 31


def _title(*, anime: bool | None, animation: bool = True):
    from app.models import Title

    return Title(
        tmdb_id=1,
        media_type="movie",
        title="Тест",
        genres_json=[{"id": 16}] if animation else [{"id": 28}],
        is_anime=anime,
    )


def test_radarr_profile_routes_anime(monkeypatch):
    from app.services import requests as service

    monkeypatch.setattr(service, "get_settings", lambda: _Settings())
    assert service._radarr_profile("1080p", _title(anime=True)) == 20
    assert service._radarr_profile("4k", _title(anime=True)) == 21
    # аниме-профиль не настроен — падаем на профиль мультфильмов
    monkeypatch.setattr(_Settings, "radarr_quality_profile_anime_id", 0, raising=False)
    assert service._radarr_profile("1080p", _title(anime=True)) == 9
    # мультфильм и живое кино идут прежними путями
    assert service._radarr_profile("1080p", _title(anime=False)) == 9
    assert service._radarr_profile("1080p", _title(anime=False, animation=False)) == 7
    # старые записи без флага ведут себя как раньше
    assert service._radarr_profile("1080p", _title(anime=None)) == 9


def test_sonarr_profile_routes_anime(monkeypatch):
    from app.services import requests as service

    monkeypatch.setattr(service, "get_settings", lambda: _Settings())
    assert service._sonarr_profile("1080p", _title(anime=True)) == 30
    assert service._sonarr_profile("4k", _title(anime=True)) == 31
    # 720p отдельного аниме-профиля не имеет — остаётся общий
    assert service._sonarr_profile("720p", _title(anime=True)) == 8
    assert service._sonarr_profile("1080p", _title(anime=False)) == 7


def test_remux_allowed_but_not_cutoff():
    from app.services.arr_profiles import _cutoff, _walk

    items = [
        {"quality": {"id": 7, "name": "Bluray-1080p"}, "allowed": False},
        {"quality": {"id": 30, "name": "Remux-1080p"}, "allowed": False},
    ]
    _walk(items, {"1080p"}, {"bdrip", "remux"})
    assert all(item["allowed"] for item in items)
    # Remux разрешён, но целью апгрейда не становится
    assert _cutoff(items) == 7


def test_build_plan_keeps_av1_block(monkeypatch):
    """«Применить» не должно снимать запрет AV1, поставленный вручную."""
    from app.services import arr_profiles as service

    def fake_get(service_name: str, path: str):
        if path == "/api/v3/customformat":
            return [
                {"id": 1, "name": "Русская озвучка"},
                {"id": 5, "name": "CinePick · AV1"},
            ]
        if path.startswith("/api/v3/qualityprofile/"):
            return {
                "id": 1,
                "name": "Шаблон",
                "items": [{"quality": {"id": 7, "name": "Bluray-1080p"}}],
            }
        return []

    monkeypatch.setattr(service, "_get", fake_get)
    plan = service.build_plan("radarr", "CinePick · Тест", "movie", 1)
    av1 = [item for item in plan["formatItems"] if item["name"] == "CinePick · AV1"]
    assert av1 and av1[0]["score"] == -10000 and av1[0]["format"] == 5


def test_build_plan_bans_xvid_for_hd(monkeypatch):
    from app.services import arr_profiles as service

    def fake_get(service_name: str, path: str):
        if path == "/api/v3/customformat":
            return [
                {"id": 1, "name": "Русская озвучка"},
                {"id": 9, "name": "CinePick · XviD/DivX"},
            ]
        if path.startswith("/api/v3/qualityprofile/"):
            return {
                "id": 1,
                "name": "Шаблон",
                "items": [{"quality": {"id": 7, "name": "Bluray-1080p"}}],
            }
        return []

    monkeypatch.setattr(service, "_get", fake_get)
    plan = service.build_plan("radarr", "CinePick · Тест", "movie", 1)
    xvid = [item for item in plan["formatItems"] if item["name"] == "CinePick · XviD/DivX"]
    assert xvid and xvid[0]["score"] == -10000 and xvid[0]["format"] == 9
    assert plan["create_xvid"] is False


def test_build_plan_does_not_ban_xvid_for_720p(monkeypatch):
    from app.services import arr_profiles as service

    def fake_get(service_name: str, path: str):
        if path == "/api/v3/customformat":
            return [{"id": 1, "name": "Русская озвучка"}]
        if path.startswith("/api/v3/qualityprofile/"):
            return {
                "id": 1,
                "name": "Шаблон",
                "items": [{"quality": {"id": 3, "name": "Bluray-720p"}}],
            }
        return []

    monkeypatch.setattr(service, "_get", fake_get)
    plan = service.build_plan("radarr", "CinePick · Тест", "movie", 1)
    names = [item["name"] for item in plan["formatItems"]]
    assert "CinePick · XviD/DivX" not in names
    assert plan["create_xvid"] is False


def test_apply_plan_reuses_created_format(monkeypatch):
    """Второй план не создаёт «CinePick · 3D» повторно: Sonarr отвечает 400."""
    from app.services import arr_profiles as service

    created: list[str] = []

    def fake_find_3d(service_name: str):
        return {"id": 3, "name": "CinePick · 3D"} if created else None

    def fake_create_3d(service_name: str):
        created.append(service_name)
        return {"id": 3, "name": "CinePick · 3D"}

    monkeypatch.setattr(service, "_find_3d", fake_find_3d)
    monkeypatch.setattr(service, "_create_3d", fake_create_3d)
    monkeypatch.setattr(service, "_find_channels", lambda *a, **k: {"id": 2, "name": "CinePick 5.1+"})
    monkeypatch.setattr(service, "_find_lossless", lambda *a, **k: {"id": 4, "name": "CinePick Lossless"})
    monkeypatch.setattr(service, "_ru_format", lambda *a, **k: {"id": 1, "name": "Русская озвучка"})
    monkeypatch.setattr(service, "ensure_ru_format", lambda *a, **k: {"id": 1, "name": "Русская озвучка"})
    monkeypatch.setattr(
        service,
        "_get",
        lambda service_name, path: (
            [{"id": 3, "name": "CinePick · 3D"}] if created else []
        ) if path == "/api/v3/customformat" else [],
    )
    monkeypatch.setattr(service, "_put", lambda *a, **k: {"id": 1, "name": "Тест"})
    monkeypatch.setattr(service, "_post", lambda *a, **k: {"id": 1, "name": "Тест"})

    plan = {
        "service": "sonarr",
        "name": "CinePick · Тест",
        "channels": "5.1",
        "cutoff": 7,
        "items": [{"quality": {"id": 7, "name": "Bluray-1080p"}, "allowed": True}],
        "formatItems": [
            {"format": 1, "name": "Русская озвучка", "score": 100},
            {"format": 4, "name": "CinePick Lossless", "score": 30},
            {"format": 0, "name": "CinePick 5.1+", "score": 20},
            {"format": 0, "name": "CinePick · 3D", "score": -10000},
        ],
        "min_format_score": 100,
        "create_channels": True,
        "create_lossless": True,
        "create_3d": True,
        "ru_regex": "(?i)(RUS)",
    }
    service.apply_plan(dict(plan))
    service.apply_plan(dict(plan))
    assert created == ["sonarr"]
