from __future__ import annotations

from app.services import wikidata


def _time(year: int, precision: int = 9) -> dict:
    return {
        "time": f"+{year:04d}-00-00T00:00:00Z",
        "precision": precision,
    }


def _claim(target: str, qualifiers: dict | None = None) -> dict:
    return {
        "mainsnak": {
            "snaktype": "value",
            "datavalue": {"value": {"id": target}, "type": "wikibase-entityid"},
        },
        "qualifiers": qualifiers or {},
    }


def test_person_extras_none_without_wikidata_id():
    assert wikidata.person_extras(None) == {"relations": [], "awards": []}


def test_relations_and_awards_are_normalized(monkeypatch):
    root = {
        "labels": {"ru": {"value": "Том Холланд"}},
        "claims": {
            "P26": [_claim("Q189489", {"P1319": [{"datavalue": {"value": _time(2025)}}]})],
            "P22": [_claim("Q5290554")],
            "P166": [
                _claim(
                    "Q1133614",
                    {
                        "P585": [{"datavalue": {"value": _time(2019)}}],
                        "P1686": [
                            {
                                "datavalue": {
                                    "value": {"id": "Q155653"},
                                    "type": "wikibase-entityid",
                                }
                            }
                        ],
                    },
                )
            ],
        },
    }
    refs = {
        "Q189489": {
            "labels": {"ru": {"value": "Зендея"}},
            "claims": {"P4985": [{"mainsnak": {"snaktype": "value", "datavalue": {"value": "505710"}}}]},
        },
        "Q5290554": {
            "labels": {"ru": {"value": "Доминик Холланд"}},
            "claims": {"P4985": [{"mainsnak": {"snaktype": "value", "datavalue": {"value": "1231643"}}}]},
        },
        "Q1133614": {"labels": {"ru": {"value": "Национальный совет кинокритиков США"}}},
        "Q155653": {
            "labels": {"ru": {"value": "Унесённые призраками"}},
            "claims": {
                "P4947": [
                    {"mainsnak": {"snaktype": "value", "datavalue": {"value": "129"}}}
                ]
            },
        },
    }

    def fake_entities(ids):
        table = {"Q2023710": root, **refs}
        return {item: table[item] for item in ids if item in table}

    monkeypatch.setattr(wikidata, "_entities", fake_entities)

    data = wikidata._relations_and_awards("Q2023710")

    assert data["relations"][0] == {
        "name": "Зендея",
        "role": "супруг(а)",
        "tmdb_id": 505710,
        "wikidata_id": "Q189489",
        "start": "2025",
        "end": None,
    }
    assert data["relations"][1]["name"] == "Доминик Холланд"
    assert data["relations"][1]["role"] == "отец"
    assert data["relations"][1]["tmdb_id"] == 1231643
    assert data["awards"] == [
        {
            "name": "Национальный совет кинокритиков США",
            "year": "2019",
            "work": "Унесённые призраками",
            "work_tmdb_id": 129,
        }
    ]


def test_relation_duplicates_are_removed(monkeypatch):
    root = {
        "claims": {
            "P40": [_claim("Q1"), _claim("Q1")],
        }
    }

    def fake_entities(ids):
        table = {
            "Q2023710": root,
            "Q1": {"labels": {"ru": {"value": "Ребёнок"}}},
        }
        return {item: table[item] for item in ids if item in table}

    monkeypatch.setattr(wikidata, "_entities", fake_entities)

    data = wikidata._relations_and_awards("Q2023710")

    assert len(data["relations"]) == 1


def test_time_value_respects_precision():
    assert wikidata._time_value(_time(2025, 9)) == "2025"
    assert wikidata._time_value(
        {"time": "+2025-03-00T00:00:00Z", "precision": 10}
    ) == "2025-03"
    assert wikidata._time_value(
        {"time": "+2025-03-02T00:00:00Z", "precision": 11}
    ) == "2025-03-02"
    assert wikidata._time_value({"time": "bad", "precision": 11}) is None
