"""A/B-контракт диспетчера Torznab: четыре профиля из конфига."""

from __future__ import annotations


def test_caps_for_all_profiles(client):
    tv = client.get("/torznab/tv-main/api?apikey=cinepick&t=caps").text
    assert 'id="5000"' in tv
    assert 'supportedParams="q,season,ep,tvdbid"' in tv

    bilingual = client.get("/torznab/tv-bilingual/api?apikey=cinepick&t=caps").text
    assert 'id="5000"' in bilingual

    movie = client.get("/torznab/movies-main/api?apikey=cinepick&t=caps").text
    assert 'id="2000"' in movie
    assert 'supportedParams="q,imdbid,tmdbid"' in movie

    q_only = client.get("/torznab/movies-q/api?apikey=cinepick&t=caps").text
    assert 'supportedParams="q"' in q_only
    assert "imdbid" not in q_only


def test_channel_title_comes_from_config(client):
    body = client.get(
        "/torznab/tv-main/api?apikey=cinepick&t=tvsearch&q=nothing"
    ).text
    assert "<title>CinePick · TV</title>" in body

    body = client.get(
        "/torznab/movies-q/api?apikey=cinepick&t=movie&q=nothing"
    ).text
    assert "<title>CinePick · Movies Q</title>" in body


def test_tv_bilingual_passes_bilingual_flag(client, monkeypatch):
    from app.services import torznab

    captured: dict = {}

    def fake_releases(**kwargs):
        captured.update(kwargs)
        return []

    monkeypatch.setattr(torznab, "releases", fake_releases)
    response = client.get(
        "/torznab/tv-bilingual/api?apikey=cinepick&t=tvsearch&q=Show&season=1"
    )
    assert response.status_code == 200
    assert captured["bilingual"] is True
    assert captured["indexer_id"] == 3


def test_movie_title_passes_indexer_id(client, monkeypatch):
    from app.services import torznab

    captured: dict = {}

    def fake_movie(**kwargs):
        captured.update(kwargs)
        return []

    monkeypatch.setattr(torznab, "movie_releases", fake_movie)
    client.get("/torznab/movies-main/api?apikey=cinepick&t=movie&tmdbid=120")
    assert captured["indexer_id"] == 1


def test_movie_q_only_uses_q_only_search_and_feed(client, monkeypatch):
    from app.services import torznab

    captured: dict = {}

    def fake_q(**kwargs):
        captured.update(kwargs)
        return []

    monkeypatch.setattr(torznab, "q_only_movie_releases", fake_q)
    client.get("/torznab/movies-q/api?apikey=cinepick&t=movie&q=Dune")
    assert captured["indexer_id"] == 2

    feed: dict = {}

    def fake_feed(**kwargs):
        feed.update(kwargs)
        return []

    monkeypatch.setattr(torznab, "feed_releases", fake_feed)
    client.get("/torznab/movies-q/api?apikey=cinepick&t=movie")
    assert feed["movie"] is True
    assert feed["indexer_id"] == 2


def test_bad_request_and_unknown_slug(client):
    assert client.get("/torznab/tv-main/api?apikey=cinepick&t=movie").status_code == 400
    assert client.get("/torznab/movies-main/api?apikey=cinepick&t=tvsearch").status_code == 400
    assert client.get("/torznab/nope/api?apikey=cinepick&t=caps").status_code == 404
    assert client.get("/torznab/tv-main/api?apikey=nope&t=caps").status_code == 401
