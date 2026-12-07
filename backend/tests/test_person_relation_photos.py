from __future__ import annotations

import urllib.parse

from app.services import library


class FakeClient:
    def person_photo(self, person_id: int) -> str | None:
        if person_id == 5:
            return "/photo5.jpg"
        raise RuntimeError("tmdb is down")


def test_relation_photos_added_for_tmdb_ids():
    relations = [
        {
            "name": "Зендея",
            "role": "супруг(а)",
            "tmdb_id": 5,
            "wikidata_id": "Q1",
            "start": "2025",
            "end": None,
        },
        {
            "name": "Paddy Holland",
            "role": "брат/сестра",
            "tmdb_id": None,
            "wikidata_id": "Q2",
            "start": None,
            "end": None,
        },
    ]

    result = library._relation_photos(FakeClient(), relations)

    assert result[0]["photo_url"]
    assert "/api/images?url=" in result[0]["photo_url"]
    assert urllib.parse.unquote(result[0]["photo_url"]).endswith(
        "/w185/photo5.jpg"
    )
    assert result[1]["photo_url"] is None


def test_relation_photo_error_is_not_fatal():
    relations = [
        {
            "name": "Кто-то",
            "role": "родственник",
            "tmdb_id": 6,
            "wikidata_id": None,
            "start": None,
            "end": None,
        }
    ]

    result = library._relation_photos(FakeClient(), relations)

    assert result[0]["photo_url"] is None
