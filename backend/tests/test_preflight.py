from __future__ import annotations

from typing import Any

from app.http import UpstreamError
from app.preflight import run_preflight

RELEASE_OK = "Movie.2024.1080p.WEB-DL.DUB.Rus.mkv"
RELEASE_EN = "Movie.2024.1080p.WEB-DL.ENG.mkv"


class FakeProwlarr:
    def __init__(
        self,
        mapping: dict[str, list[dict[str, Any]]] | None = None,
        cached: set[str] | None = None,
        fail: bool = False,
    ) -> None:
        self.mapping = mapping or {}
        self.cached = cached or set()
        self.fail = fail
        self.calls: list[str] = []
        self.forced = False

    def is_cached(self, title: str, year: int | None, media_type: str = "movie") -> bool:
        return title in self.cached

    def releases(
        self, title: str, year: int | None, media_type: str = "movie", *, force: bool = False
    ) -> list[dict[str, Any]]:
        self.calls.append(title)
        if force:
            self.forced = True
        if self.fail:
            raise UpstreamError("prowlarr", "boom", status=500)
        return self.mapping.get(title, [])


def candidate(tmdb_id: int, title: str, *, in_library: bool = False) -> dict:
    return {
        "tmdb_id": tmdb_id,
        "title": title,
        "year": 2024,
        "in_library": in_library,
    }


def ok_release() -> list[dict]:
    return [{"title": RELEASE_OK, "seeders": 10, "size": 100}]


def test_budget_limits_uncached_searches():
    candidates = [candidate(index, f"Movie {index}") for index in range(1, 6)]
    mapping = {f"Movie {index}": ok_release() for index in range(1, 6)}
    client = FakeProwlarr(mapping)

    results = run_preflight(
        candidates, "1080p_ru", client=client, budget=2, concurrency=1, jitter_ms=0
    )

    assert len(client.calls) == 2
    assert sum(1 for result in results.values() if result.state == "ok") == 2
    assert sum(1 for result in results.values() if result.state == "skipped") == 3


def test_cached_results_do_not_consume_budget():
    candidates = [candidate(index, f"Cached {index}") for index in range(1, 4)]
    mapping = {
        f"Cached {index}": [
            {
                "title": f"Cached.{index}.2024.1080p.WEB-DL.DUB.Rus.mkv",
                "seeders": 10,
                "size": 100,
            }
        ]
        for index in range(1, 4)
    }
    client = FakeProwlarr(mapping, cached={f"Cached {index}" for index in range(1, 4)})

    results = run_preflight(
        candidates, "1080p_ru", client=client, budget=0, concurrency=1, jitter_ms=0
    )

    assert sum(1 for result in results.values() if result.state == "ok") == 3
    assert all(result.cached for result in results.values())


def test_in_library_is_not_searched():
    candidates = [candidate(1, "In Library", in_library=True), candidate(2, "External")]
    client = FakeProwlarr({"External": ok_release()})

    results = run_preflight(
        candidates, "1080p_ru", client=client, budget=6, concurrency=1, jitter_ms=0
    )

    assert results[1].state == "skipped_in_library"
    assert client.calls == ["External"]


def test_error_marks_remaining_unavailable_without_spam():
    candidates = [candidate(index, f"Movie {index}") for index in range(1, 6)]
    client = FakeProwlarr(fail=True)

    results = run_preflight(
        candidates, "1080p_ru", client=client, budget=6, concurrency=1, jitter_ms=0
    )

    assert len(client.calls) == 1
    assert all(result.state == "unavailable" for result in results.values())


def test_early_stop_after_three_suitable():
    candidates = [candidate(index, f"Movie {index}") for index in range(1, 6)]
    mapping = {f"Movie {index}": ok_release() for index in range(1, 6)}
    client = FakeProwlarr(mapping)

    results = run_preflight(
        candidates, "1080p_ru", client=client, budget=6, concurrency=1, jitter_ms=0
    )

    assert len(client.calls) == 3
    assert sum(1 for result in results.values() if result.state == "ok") == 3


def test_initial_suitable_skips_all_network():
    candidates = [candidate(index, f"Movie {index}") for index in range(1, 6)]
    client = FakeProwlarr({})

    run_preflight(
        candidates,
        "1080p_ru",
        client=client,
        budget=6,
        concurrency=1,
        jitter_ms=0,
        initial_suitable=3,
    )

    assert client.calls == []


def test_profile_mismatch_is_no_release_not_unknown():
    candidates = [candidate(1, "Only English")]
    client = FakeProwlarr(
        {
            "Only English": [
                {"title": "Only.English.2024.1080p.WEB-DL.ENG.mkv", "seeders": 1, "size": 1}
            ]
        }
    )

    results = run_preflight(
        candidates, "1080p_ru", client=client, budget=6, concurrency=1, jitter_ms=0
    )

    assert results[1].state == "no_release"
    assert results[1].warning


def test_unrelated_releases_are_dropped():
    candidates = [candidate(1, "12 12 12")]
    client = FakeProwlarr(
        {
            "12 12 12": [
                {
                    "title": "Записки аптекаря (ТВ-3, часть 1) [1-6 из 12] [2026] WEBRip 1080p",
                    "seeders": 30,
                    "size": 100,
                }
            ]
        }
    )

    results = run_preflight(
        candidates, "1080p_ru", client=client, budget=2, concurrency=1, jitter_ms=0
    )
    assert results[1].state == "no_release"
    assert results[1].release is None


def test_release_matches_original_title():
    candidates = [
        {
            "tmdb_id": 7,
            "title": "Разделение",
            "original_title": "Severance",
            "year": 2022,
            "in_library": False,
        }
    ]
    client = FakeProwlarr(
        {
            "Разделение": [
                {"title": "Severance.S01.1080p.WEB-DL.DUB.Rus.mkv", "seeders": 5, "size": 10}
            ]
        }
    )

    results = run_preflight(
        candidates, "1080p_ru", client=client, budget=2, concurrency=1, jitter_ms=0
    )
    assert results[7].state == "ok"


def test_non_latin_titles_do_not_match_unrelated_releases():
    candidates = [candidate(1, "மூக்குத்தி அம்மன் 2")]
    client = FakeProwlarr(
        {
            "மூக்குத்தி அம்மன் 2": [
                {
                    "title": "Дьявол носит Prada 2 / The Devil Wears Prada 2 (2026) WEB-DL 2160p",
                    "seeders": 8,
                    "size": 100,
                }
            ]
        }
    )

    results = run_preflight(
        candidates, "1080p_ru", client=client, budget=2, concurrency=1, jitter_ms=0
    )
    assert results[1].state == "no_release"


def test_cam_and_ts_are_always_rejected():
    client = FakeProwlarr(
        {
            "Тестовый фильм": [
                {"title": "Тестовый.фильм.2026.CAMRip.1080p", "seeders": 900, "size": 10},
                {"title": "Тестовый.фильм.2026.TS.1080p", "seeders": 800, "size": 10},
            ]
        }
    )
    results = run_preflight(
        [candidate(21, "Тестовый фильм")],
        "1080p_ru",
        client=client,
        budget=2,
        concurrency=1,
        jitter_ms=0,
    )
    assert results[21].state == "no_release"


def test_force_bypasses_cached_prowlarr():
    fake = FakeProwlarr(
        mapping={"Movie": [{"title": RELEASE_OK, "size": 1024**3, "seeders": 3}]},
        cached={"Movie"},
    )
    candidate_item = candidate(1, "Movie")
    result = run_preflight(
        [candidate_item],
        "1080p_ru",
        client=fake,
        force=True,
    )
    assert result[1].state == "ok"
    assert fake.forced is True


def test_3d_releases_are_excluded_by_default():
    from app.preflight import _evaluate

    result = _evaluate(
        [
            {
                "title": "Shrek.2007.3D.Half-OU.1080p.BluRay.DUB.Rus.mkv",
                "seeders": 10,
                "size": 100,
            }
        ],
        "1080p_ru",
        cached=False,
    )
    assert result.state == "no_release"


ROMAJI_RELEASE = (
    "Tonari no Totoro (My Neighbor Totoro) 1988 MVO, DVO, AVO , Sub BDRip 1080p - RUSSIAN"
)


def _totoro_candidate(*, alt_titles: list[str]) -> dict:
    return {
        "tmdb_id": 8392,
        "title": "Мой сосед Тоторо",
        "original_title": "となりのトトロ",
        "alt_titles": alt_titles,
        "year": 1988,
        "in_library": False,
    }


def test_alternative_title_makes_romaji_release_relevant():
    """Ромадзи из TMDb делает релиз релевантным: «My Neighbor Totoro»."""
    client = FakeProwlarr(
        {"Мой сосед Тоторо": [{"title": ROMAJI_RELEASE, "seeders": 7, "size": 10_000_000_000}]}
    )

    results = run_preflight(
        [_totoro_candidate(alt_titles=["My Neighbor Totoro", "Tonari no Totoro"])],
        "1080p_ru",
        client=client,
        budget=1,
        concurrency=1,
        jitter_ms=0,
    )

    assert results[8392].state == "ok"


def test_without_alternative_titles_romaji_release_is_dropped():
    client = FakeProwlarr(
        {"Мой сосед Тоторо": [{"title": ROMAJI_RELEASE, "seeders": 7, "size": 10_000_000_000}]}
    )

    results = run_preflight(
        [_totoro_candidate(alt_titles=[])],
        "1080p_ru",
        client=client,
        budget=1,
        concurrency=1,
        jitter_ms=0,
    )

    assert results[8392].state == "no_release"


def test_english_title_is_searched_first():
    """Английское название — первый запрос: трекеры индексируют латиницу."""
    client = FakeProwlarr(
        {"My Neighbor Totoro": [{"title": ROMAJI_RELEASE, "seeders": 7, "size": 10_000_000_000}]}
    )

    results = run_preflight(
        [_totoro_candidate(alt_titles=["My Neighbor Totoro"])],
        "1080p_ru",
        client=client,
        budget=1,
        concurrency=1,
        jitter_ms=0,
    )

    assert results[8392].state == "ok"
    assert client.calls[0] == "My Neighbor Totoro"
    # русский запрос всё равно делается: Proxy A отвечает только на него
    assert client.calls == ["My Neighbor Totoro", "Мой сосед Тоторо"]


def test_russian_title_is_fallback_when_english_empty():
    """Если по-английски пусто — русское название тоже ищется."""
    client = FakeProwlarr(
        {"Мой сосед Тоторо": [{"title": ROMAJI_RELEASE, "seeders": 7, "size": 10_000_000_000}]}
    )

    results = run_preflight(
        [_totoro_candidate(alt_titles=["My Neighbor Totoro"])],
        "1080p_ru",
        client=client,
        budget=1,
        concurrency=1,
        jitter_ms=0,
    )

    assert results[8392].state == "ok"
    assert client.calls == ["My Neighbor Totoro", "Мой сосед Тоторо"]
