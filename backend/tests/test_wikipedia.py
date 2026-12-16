from __future__ import annotations

from app.services import wikipedia


def test_ruwiki_title_from_sitelinks(monkeypatch):
    monkeypatch.setattr(
        wikipedia,
        "_wikidata_get",
        lambda _params: {
            "entities": {
                "Q2267853": {
                    "sitelinks": {
                        "ruwiki": {"title": "Хендерсон, Стивен (актёр)"}
                    }
                }
            }
        },
    )

    assert wikipedia._ruwiki_title("Q2267853") == "Хендерсон, Стивен (актёр)"


def test_ruwiki_title_missing(monkeypatch):
    monkeypatch.setattr(wikipedia, "_wikidata_get", lambda _params: {"entities": {}})

    assert wikipedia._ruwiki_title("Q1") is None


def test_extract_skips_missing_pages(monkeypatch):
    monkeypatch.setattr(
        wikipedia,
        "_wikipedia_get",
        lambda _params: {
            "query": {
                "pages": [
                    {"missing": True},
                    {"extract": "  Русский текст статьи.  "},
                ]
            }
        },
    )

    assert wikipedia._extract("Статья") == "Русский текст статьи."


def test_extract_returns_empty_without_text(monkeypatch):
    monkeypatch.setattr(
        wikipedia,
        "_wikipedia_get",
        lambda _params: {"query": {"pages": [{"extract": ""}]}},
    )

    assert wikipedia._extract("Статья") == ""
