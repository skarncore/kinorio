from __future__ import annotations


def test_catalog_movies(client):
    response = client.get("/api/catalog/movies")
    assert response.status_code == 200
    data = response.json()
    assert data["items"], "в mock-режиме каталог не должен быть пустым"
    first = data["items"][0]
    assert first["tmdb_id"]
    assert first["media_type"] == "movie"
    assert isinstance(data["has_more"], bool)
    assert data["total"] >= len(data["items"])


def test_catalog_unknown_kind(client):
    assert client.get("/api/catalog/foo").status_code == 404


def test_catalog_pagination(client):
    response = client.get("/api/catalog/movies", params={"offset": 1, "limit": 2})
    assert response.status_code == 200
    data = response.json()
    assert data["offset"] == 1
    assert len(data["items"]) <= 2
