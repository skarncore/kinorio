from __future__ import annotations

from sqlalchemy import select

from app.cache import cache
from app.models import Title
from app.services import library


class FakeTmdb:
    def __init__(self) -> None:
        self.calls = 0

    def person(self, person_id: int) -> dict:
        self.calls += 1
        return {
            "id": person_id,
            "name": "Актёр",
            "profile_path": None,
            "biography": "Биография персоны.",
            "birthday": "1970-01-02",
            "deathday": None,
            "place_of_birth": "Москва",
            "also_known_as": ["А. Актёр"],
            "imdb_id": "nm1234567",
            "known_for_department": "Acting",
            "homepage": "https://example.com",
            "gender": 2,
        }

    def person_external_ids(self, _person_id: int) -> dict[str, str]:
        self.calls += 1
        return {"imdb_id": "nm1234567", "wikidata_id": "Q1"}

    def person_images(self, _person_id: int) -> list[str]:
        self.calls += 1
        return ["/photo.jpg"]

    def poster(self, tmdb_id: int, _path: str | None = None) -> str:
        return f"/api/images?poster={tmdb_id}"

    def person_credits(self, person_id: int) -> list[dict]:
        self.calls += 1
        return []


class FakeJellyfin:
    def library(self) -> dict:
        return {}


class FakeTmdbWithCredits(FakeTmdb):
    def person_credits(self, person_id: int) -> list[dict]:
        self.calls += 1
        return [
            {
                "movie": {
                    "tmdb_id": 900001 + index,
                    "media_type": "movie",
                    "title": f"Фильм {index}",
                    "original_title": f"Movie {index}",
                    "original_language": "ru",
                    "year": 2000 + index,
                    "release_date": f"{2000 + index}-01-01",
                    "vote_average": 7.0,
                    "vote_count": 100,
                    "popularity": 10,
                    "genre_ids": [],
                },
                "roles": ["Актёр"],
            }
            for index in range(3)
        ]


def test_person_page_is_cached(db, monkeypatch):
    cache.invalidate_service("person")
    fake = FakeTmdb()
    monkeypatch.setattr(library, "tmdb", lambda: fake)
    monkeypatch.setattr(library, "jellyfin", lambda: FakeJellyfin())

    first = library.person_page(db, 987654, 1, 24)
    calls_after_first = fake.calls
    second = library.person_page(db, 987654, 1, 24)

    assert calls_after_first == 4  # person + external + images + credits
    assert fake.calls == calls_after_first  # второй раз из кэша
    assert second.person.name == first.person.name == "Актёр"
    assert second.person.biography == "Биография персоны."
    assert second.person.birthday == "1970-01-02"
    assert second.person.place_of_birth == "Москва"
    assert second.person.also_known_as == ["А. Актёр"]
    assert second.person.imdb_id == "nm1234567"
    assert second.person.known_for_department == "Acting"
    assert second.person.homepage == "https://example.com"
    assert second.person.gender == 2
    assert second.person.external_ids == {"imdb_id": "nm1234567", "wikidata_id": "Q1"}
    assert second.person.images == [] or second.person.images[0].startswith("/api/images?url=")


def test_person_page_commits_cards_once(db, monkeypatch):
    """Фильмография: один коммит на страницу, а не на каждую карточку.

    Каждый коммит в Postgres — fsync WAL; на NAS это ~110 мс, то есть
    отдельные коммиты добавляли к холодной странице до 3 с.
    """
    cache.invalidate_service("person")
    fake = FakeTmdbWithCredits()
    monkeypatch.setattr(library, "tmdb", lambda: fake)
    monkeypatch.setattr(library, "jellyfin", lambda: FakeJellyfin())

    commits: list[int] = []
    original_commit = db.commit

    def counting_commit() -> None:
        commits.append(1)
        original_commit()

    monkeypatch.setattr(db, "commit", counting_commit)

    page = library.person_page(db, 987655, 1, 24)

    assert page.total == 3
    assert len(page.items) == 3
    assert len(commits) == 1
    # записи в titles действительно сохранены
    assert db.scalar(select(Title).where(Title.tmdb_id == 900001)) is not None


def test_person_does_not_use_foreign_biography(monkeypatch):
    from types import SimpleNamespace

    from app.services import tmdb as tmdb_module

    client = tmdb_module.TMDbClient.__new__(tmdb_module.TMDbClient)
    client.settings = SimpleNamespace(is_mock=False, tmdb_meta_ttl=3600)
    client.mock = False
    calls: list[dict] = []

    def fake_get(_path: str, params=None, *, localize=True):
        calls.append(dict(params or {}))
        if (params or {}).get("language") == "en-US":
            return {
                "id": 608,
                "name": "Hayao Miyazaki",
                "biography": "English biography",
                "birthday": "1941-01-05",
                "deathday": None,
                "place_of_birth": "Tokyo",
                "also_known_as": ["Miyazaki"],
                "imdb_id": "nm0594503",
            }
        return {"id": 608, "name": "Хаяо Миядзаки", "biography": "", "also_known_as": []}

    client._get = fake_get
    monkeypatch.setattr(tmdb_module, "cached_call", lambda *_a, **_k: _a[3]())

    data = client.person(608)

    assert data["name"] == "Хаяо Миядзаки"
    # биография остаётся русской: пустая лучше английской
    assert data["biography"] == ""
    # факты из en-US добираем
    assert data["place_of_birth"] == "Tokyo"
    assert data["imdb_id"] == "nm0594503"
    assert len(calls) == 2


class EmptyBioTmdb(FakeTmdb):
    def person(self, person_id: int) -> dict:
        data = super().person(person_id)
        data["biography"] = ""
        return data


def test_person_uses_wikipedia_when_tmdb_biography_empty(db, monkeypatch):
    cache.invalidate_service("person")
    fake = EmptyBioTmdb()
    monkeypatch.setattr(library, "tmdb", lambda: fake)
    monkeypatch.setattr(library, "jellyfin", lambda: FakeJellyfin())
    monkeypatch.setattr(
        library,
        "wikipedia_biography",
        lambda _qid: {
            "text": "Русский текст из Википедии.",
            "url": "https://ru.wikipedia.org/wiki/Test",
        },
    )

    page = library.person_page(db, 555001, 1, 24)

    assert page.person.biography == "Русский текст из Википедии."
    assert page.person.biography_url == "https://ru.wikipedia.org/wiki/Test"
