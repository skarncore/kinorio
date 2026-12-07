from __future__ import annotations

from app.services.torznab import normalize_title


def test_normalize_tracker_a_season_pack():
    title = (
        "Властелин колец: Кольца власти / The Lord of the Rings: The Rings of Power "
        "/ Сезон: 2 / Серии: 1-8 из 8 (Уэйн Йип) "
        "[2024, WEB-DL 1080p][HDRezka, LostFilm]"
    )
    normalized = normalize_title(title)
    assert normalized.startswith("The Lord of the Rings: The Rings of Power")
    assert "S02E01-E08" in normalized
    assert "HDRezka" in normalized


def test_normalize_tracker_b_pack_marker():
    title = (
        "Властелин колец: Кольца власти / The Lord of the Rings: The Rings of Power "
        "[S02] (2024) WEB-DL 1080p | D | RHS"
    )
    normalized = normalize_title(title)
    assert normalized.startswith("The Lord of the Rings: The Rings of Power")
    assert " S02 " in normalized
    assert "RHS" in normalized


def test_normalize_multi_season_pack():
    """Сборник S01–S05: Sonarr понимает S01-S05 (isMultiSeason), а
    «S05E01-E62» он принимает за 62 серии пятого сезона."""
    title = (
        "Во все тяжкие / Breaking Bad [S01-05] (2008-2013) BDRip 1080p | LostFilm"
    )
    normalized = normalize_title(title, "Breaking Bad", year=2008)
    assert normalized.startswith("Breaking Bad (2008)")
    assert "S01-S05" in normalized

    from_seasons = (
        "Во все тяжкие / Breaking Bad / Сезоны 1-5 / Серии 1-62 (2008-2013)"
    )
    assert "S01-S05" in normalize_title(from_seasons, "Breaking Bad", year=2008)


def test_normalize_keeps_already_parsable_title():
    title = (
        "Властелин колец: Кольца власти / The Lord of the Rings: The Rings of Power  "
        "/ S2E1-8 of 8 (2024) WEB-DL 1080p"
    )
    assert normalize_title(title) == title


def test_normalize_fixes_encoding():
    broken = (
        "Р’Р»Р°СЃС‚РµР»РёРЅ РєРѕР»РµС† / The Lord of the Rings: The Rings of Power "
        "/ РЎРµР·РѕРЅ: 2 / РЎРµСЂРёРё: 1-8 РёР· 8"
    )
    normalized = normalize_title(broken)
    assert normalized.startswith("The Lord of the Rings")
    assert "S02E01-E08" in normalized


def test_caps_endpoint(client):
    response = client.get("/torznab/tv-main/api?apikey=cinepick&t=caps")
    assert response.status_code == 200
    assert 'id="5000"' in response.text


def test_invalid_api_key(client):
    response = client.get("/torznab/tv-main/api?apikey=nope&t=caps")
    assert response.status_code == 401


def test_unknown_indexer(client):
    response = client.get("/torznab/unknown/api?apikey=cinepick&t=caps")
    assert response.status_code == 404


def test_feed_returns_normalized_releases(client, monkeypatch):
    from app.services import torznab as service

    item = {
        "title": "Сезон: 2",
        "guid": "https://tracker-a.example/download.php?id=1",
        "downloadUrl": "http://prowlarr/download?link=abc",
        "size": 32_000_000_000,
        "seeders": 6,
        "leechers": 58,
        "categories": [{"id": 5000}],
        "publishDate": "2024-10-15T14:07:46Z",
    }
    monkeypatch.setattr(
        service,
        "releases",
        lambda **_kwargs: [
            (item, "The Lord of the Rings: The Rings of Power / S02E01-E08")
        ],
    )
    response = client.get(
        "/torznab/tv-main/api?apikey=cinepick&t=tvsearch&q=test&season=2"
    )
    assert response.status_code == 200
    body = response.text
    assert "S02E01-E08" in body
    assert "application/x-bittorrent" in body
    assert "<torznab:attr" in body
    assert "<size>32000000000</size>" in body


def test_normalize_single_count_as_pack():
    title = (
        "Властелин колец: Кольца власти / The Lord of the Rings: The Rings of Power "
        "/ Сезон: 2 / Серии: 8 из 8 [2024, WEB-DL 2160p]"
    )
    assert " S02 " in normalize_title(title)


def test_normalize_reversed_season_style():
    title = (
        "Властелин колец: Кольца власти / The Lord of the Rings: The Rings of Power "
        "/ 1 сезон / 1-8 серии из 8 / (2022) WEB-DL 1080p"
    )
    normalized = normalize_title(title)
    assert "S01E01-E08" in normalized
    assert "WEB-DL 1080p" in normalized


def test_empty_query_uses_indexer_feed(client, monkeypatch):
    """Sonarr проверяет индексатор и делает RSS без q — нужна лента."""
    from app.services import torznab as service

    called = {"search": 0, "feed": 0}

    def fake_search(**_kwargs):
        called["search"] += 1
        return []

    def fake_feed(**_kwargs):
        called["feed"] += 1
        return [
            (
                {"title": "x", "size": 1, "guid": "g", "downloadUrl": "l"},
                "Show (2026) / S01E01",
            )
        ]

    monkeypatch.setattr(service, "search_releases", fake_search)
    monkeypatch.setattr(service, "feed_releases", fake_feed)
    response = client.get("/torznab/tv-main/api?apikey=cinepick&t=tvsearch&season=2")
    assert response.status_code == 200
    assert called == {"search": 0, "feed": 1}
    assert "<item>" in response.text


def test_caps_advertise_tvdbid(client):
    body = client.get("/torznab/tv-main/api?apikey=cinepick&t=caps").text
    assert "tvdbid" in body.lower()
    assert "q,season,ep,tvdbid" in body


def test_normalize_movie_titles():
    from app.services.torznab import normalize_movie_title

    dune = "Дюна: Часть вторая / Dune: Part Two (Дени Вильнёв) [2024 г., фантастика, WEB-DL 1080p]"
    normalized = normalize_movie_title(dune, "Dune Part Two")
    assert normalized.startswith("Dune: Part Two (2024)")
    assert "WEB-DL 1080p" in normalized

    deadpool = "Дэдпул и Росомаха / Deadpool & Wolverine (Шон Леви / Shawn Levy) [2024, боевик]"
    assert normalize_movie_title(deadpool).startswith("Deadpool & Wolverine (2024)")

    english_only = "The Batman 2022 1080p WEB-DL"
    assert normalize_movie_title(english_only) == english_only


def test_normalize_movie_title_with_year_in_name():
    # «Бегущий по лезвию 2049»: 2049 — часть названия, а не год. Radarr
    # разбирал «Blade Runner 2049 (2049)» как «Blade Runner» + год 2049 и
    # отвечал Unknown Movie. Такой год пишем без скобок — тогда разбор верный.
    from app.services.torznab import normalize_movie_title

    title = (
        "Бегущий по лезвию 2049 / Blade Runner 2049 (Дени Вильнёв) "
        "[2017, США, фантастика, BDRip 1080p] [Дублированный]"
    )
    normalized = normalize_movie_title(title, "Blade Runner 2049", year=2017)
    assert normalized.startswith("Blade Runner 2049 2017")
    assert "(2049)" not in normalized

    # обычный фильм по-прежнему получает год в скобках
    plain = "Монстры на каникулах 2 / Hotel Transylvania 2 [2015, США]"
    assert normalize_movie_title(plain, "Hotel Transylvania 2", year=2015).startswith(
        "Hotel Transylvania 2 (2015)"
    )


def test_normalize_movie_title_ignores_foreign_query():
    from app.services.torznab import normalize_movie_title

    # Tracker B отдал «Мастера и Маргариту» на запрос 君たちはどう生きるか: подставлять
    # иероглифы как название нельзя, иначе Radarr скачает чужой фильм.
    master = "Мастер и Маргарита 2023 BDRip 2160p | 4K | HDR | GER Transfer-Лицензия"
    normalized = normalize_movie_title(master, "君たちはどう生きるか", year=2023)
    assert "君" not in normalized
    assert normalized.startswith("Мастер и Маргарита")

    # свой русский запрос подставлять можно
    assert normalize_movie_title(master, "Мастер и Маргарита").startswith(
        "Мастер и Маргарита (2023)"
    )
    # латинский запрос тоже — так русское название превращается в английское
    totoro = "Мой сосед Тоторо 1988 1080p BluRay"
    assert normalize_movie_title(totoro, "My Neighbor Totoro").startswith(
        "My Neighbor Totoro (1988)"
    )


def test_movie_rows_drop_foreign_query_without_latin_title():
    from app.services import torznab as service

    rows = [
        {
            "title": "Мастер и Маргарита 2023 BDRip 2160p | 4K | HDR | GER Transfer",
            "guid": "tracker-b-1",
            "categories": [{"id": 2000}],
        }
    ]
    assert service._movie_rows(rows, query="君たちはどう生きるか", normalize=True) == []
    kept = service._movie_rows(rows, query="Мастер и Маргарита", normalize=True)
    assert len(kept) == 1 and kept[0][1].startswith("Мастер и Маргарита (2023)")


def test_movie_releases_returns_query_result_without_tmdb_id(monkeypatch):
    from app.services import torznab as service

    class _Settings:
        is_mock = False
        prowlarr_url = "http://prowlarr"

    row = {
        "title": (
            "Мальчик и птица / Kimitachi wa Dou Ikiru ka / The Boy and the Heron "
            "[Movie] [2023] [WEB-DL 1080p] [Дублированный, (JAP+SUB)]"
        ),
        "guid": "https://tracker-a.example/download.php?id=175178",
        "categories": [{"id": 5070}],
        "size": 6388000000,
    }
    monkeypatch.setattr(service, "get_settings", lambda: _Settings())
    monkeypatch.setattr(service, "_prowlarr_search", lambda *a, **kw: [row])

    items = service.movie_releases(query="The Boy and the Heron", indexer_id=1)
    assert len(items) == 1
    assert items[0][1].startswith("The Boy and the Heron (2023)")


def test_movie_feed_caps(client):
    body = client.get("/torznab/movies-main/api?apikey=cinepick&t=caps").text
    assert 'id="2000"' in body
    assert 'movie-search available="yes"' in body


def test_movie_feed_returns_normalized(client, monkeypatch):
    from app.services import torznab as service

    item = {
        "title": "raw",
        "guid": "g",
        "downloadUrl": "http://dl",
        "size": 1_000,
        "seeders": 5,
        "leechers": 1,
        "categories": [{"id": 2000}],
        "publishDate": "2024-10-15T14:07:46Z",
    }
    monkeypatch.setattr(
        service,
        "movie_releases",
        lambda **_kwargs: [(item, "Dune: Part Two (2024) WEB-DL 1080p")],
    )
    response = client.get(
        "/torznab/movies-main/api?apikey=cinepick&t=movie&q=Dune"
    )
    assert response.status_code == 200
    assert "Dune: Part Two (2024)" in response.text
    assert "<category>2000</category>" in response.text


def test_normalize_puts_year_right_after_name():
    # без года сразу после имени Sonarr отвечает «Unknown Series»
    title = (
        "Тело / The Body / Сезон: 1 / Серии: 1-8 из 8 (Куинн Шепард) "
        "[2026, Ужасы, триллер, драма, WEB-DL 1080p] [Dub|Videofilm Int]"
    )
    # год берём из TMDb (2026), а не из раздачи — иначе Sonarr не матчит
    normalized = normalize_title(title, year=2026)
    assert normalized.startswith("The Body (2026)")
    assert "S01E01-E08" in normalized
    assert "Videofilm" in normalized
    # без года название не ломаем: год из раздачи бывает годом релиза
    assert normalize_title(title).startswith("The Body /")


def test_collection_variants_cover_trilogy_naming():
    from app.services.torznab import collection_variants

    variants = collection_variants("The Lord of the Rings Collection")
    assert variants[0] == "The Lord of the Rings trilogy"
    assert "The Lord of the Rings" in variants
    assert variants[-1] == "The Lord of the Rings Collection"

    # без слова Collection ничего не выдумываем
    assert collection_variants("John Wick") == ["John Wick"]


def test_movie_releases_falls_back_to_collection(monkeypatch):
    from app.services import torznab

    calls: list[str] = []

    def fake_search(query, *, limit, offset, indexer_id=None):
        calls.append(query)
        if query == "The Lord of the Rings trilogy":
            return [
                {
                    "title": "Властелин колец.Трилогия / The Lord of the Rings.Trilogy",
                    "guid": "pack-1",
                    "size": 50 * 1024**3,
                    "categories": [{"id": 2000}],
                }
            ]
        return []

    class FakeSettings:
        is_mock = False
        prowlarr_url = "http://prowlarr.local"
        prowlarr_api_key = "key"

    monkeypatch.setattr(torznab, "get_settings", lambda: FakeSettings())
    monkeypatch.setattr(
        torznab,
        "_movie_queries",
        lambda tmdb_id, imdb_id: ["The Lord of the Rings: The Fellowship of the Ring"],
    )
    monkeypatch.setattr(torznab, "_prowlarr_search", fake_search)
    monkeypatch.setattr(
        torznab, "_collection_query", lambda tmdb_id: "The Lord of the Rings Collection"
    )

    result = torznab.movie_releases(tmdb_id=120, indexer_id=1)

    assert result, "пак коллекции должен попасть в выдачу"
    assert "Trilogy" in result[0][1]
    assert calls[0] == "The Lord of the Rings: The Fellowship of the Ring"
    assert "The Lord of the Rings trilogy" in calls


def test_series_year_prefers_year_from_query():
    from app.services import torznab

    assert torznab._series_year("The Body (2026)") == 2026


def test_series_year_searches_without_year(monkeypatch):
    from app.services import tmdb as tmdb_module
    from app.services import torznab

    seen: list[str] = []

    class FakeTmdb:
        def search(self, text: str, limit: int):
            seen.append(text)
            return [{"media_type": "tv", "year": 2026}]

    monkeypatch.setattr(tmdb_module, "tmdb", lambda: FakeTmdb())

    assert torznab._series_year("The Body") == 2026
    assert seen == ["The Body"]


def test_series_year_falls_back_to_query_year(monkeypatch):
    from app.services import tmdb as tmdb_module
    from app.services import torznab

    class FakeTmdb:
        def search(self, text: str, limit: int):
            return []

    monkeypatch.setattr(tmdb_module, "tmdb", lambda: FakeTmdb())

    assert torznab._series_year("The Body (2026)") == 2026


def test_caps_declares_tvdbid():
    from app.services.torznab import TV_CAPS

    assert 'supportedParams="q,season,ep,tvdbid"' in TV_CAPS


def test_feed_includes_tvdbid_attr():
    from app.services.torznab import feed

    items = [
        (
            {
                "title": "Тело / The Body / Сезон: 1 / Серии: 1-8 из 8",
                "guid": "g1",
                "downloadUrl": "http://x/1",
                "size": 100,
                "seeders": 5,
                "leechers": 1,
                "tvdb_id": 463695,
            },
            "The Body (2026) / S01E01-E08",
        )
    ]

    xml = feed(items, query="Body 2026")

    assert 'name="tvdbid" value="463695"' in xml


def test_normalize_replaces_wrong_year():
    from app.services.torznab import normalize_title

    raw = "The Body 2024 / Сезон: 1 / Серии: 1-8 из 8 (Куинн Шепард) [2026, WEB-DL 1080p]"

    title = normalize_title(raw, "Body 2026", year=2026)

    assert title.startswith("The Body (2026) / S01E01-E08")
    assert "2024" not in title.split("/")[0]


def test_tvdb_by_query_resolves_external_id(monkeypatch):
    from app.services import tmdb as tmdb_module
    from app.services import torznab

    class FakeTmdb:
        def search(self, text: str, limit: int):
            return [{"media_type": "tv", "tmdb_id": 291507, "year": 2026}]

        def external_ids(self, tmdb_id: int, media_type: str):
            return {"tvdb_id": 463695}

    monkeypatch.setattr(tmdb_module, "tmdb", lambda: FakeTmdb())

    assert torznab._tvdb_by_query("Body 2026") == 463695


def test_releases_resolves_tvdb_when_query_only(monkeypatch):
    from app.services import torznab

    raw = (
        "Тело / The Body / Сезон: 1 / Серии: 1-8 из 8 (Куинн Шепард) "
        "[2026, WEB-DL 1080p]"
    )
    monkeypatch.setattr(
        torznab, "search_releases", lambda **kwargs: [{"title": raw, "guid": "g"}]
    )
    monkeypatch.setattr(torznab, "_tvdb_by_query", lambda query: 463695)
    monkeypatch.setattr(torznab, "_series_year_by_tvdb", lambda tvdb_id: 2026)
    monkeypatch.setattr(torznab, "_series_year", lambda query: 1999)

    items = torznab.releases(query="Body 2026", season=1, indexer_id=1)

    assert items[0][1].startswith("The Body (2026) / S01E01-E08")
    assert items[0][0]["tvdb_id"] == 463695


def test_releases_marks_only_episode_releases_with_tvdb(monkeypatch):
    from app.services import torznab

    series = "Тело / The Body / Сезон: 1 / Серии: 1-8 из 8 (Куинн Шепард) [2026, WEB-DL 1080p]"
    other = "Опасные отношения / Over Your Dead Body (Йорма Такконе) [2026, BDRip 1080p]"
    monkeypatch.setattr(
        torznab,
        "search_releases",
        lambda **kwargs: [{"title": series, "guid": "g1"}, {"title": other, "guid": "g2"}],
    )
    monkeypatch.setattr(torznab, "_tvdb_by_query", lambda query: 463695)
    monkeypatch.setattr(torznab, "_series_year_by_tvdb", lambda tvdb_id: 2026)
    monkeypatch.setattr(torznab, "_series_year", lambda query: None)

    items = torznab.releases(query="Body 2026", season=1, indexer_id=1)

    assert items[0][0]["tvdb_id"] == 463695
    assert "tvdb_id" not in items[1][0]


def test_q_only_caps(client):
    body = client.get("/torznab/movies-q/api?apikey=cinepick&t=caps").text
    assert '<movie-search available="yes" supportedParams="q"/>' in body
    assert "imdbid" not in body
    assert "tmdbid" not in body


def test_q_only_search_uses_prowlarr_by_title(monkeypatch):
    from app.services import torznab

    captured: dict = {}
    row = {
        "title": (
            "Властелин колец: Две крепости / The Lord of the Rings: The Two Towers "
            "(2002) UHD BDRip-HEVC 2160p | 4K | HDR | D, P, A"
        ),
        "guid": "g1",
        "downloadUrl": "http://prowlarr/1",
        "size": 32 * 1024**3,
        "seeders": 9,
        "categories": [{"id": 2000}],
    }

    def fake_search(query: str, **kwargs):
        captured.update(query=query, **kwargs)
        return [row]

    class FakeSettings:
        is_mock = False
        prowlarr_url = "http://prowlarr"

    monkeypatch.setattr(torznab, "get_settings", lambda: FakeSettings())
    monkeypatch.setattr(torznab, "_prowlarr_search", fake_search)

    items = torznab.q_only_movie_releases(query="The Two Towers 2002", limit=50, indexer_id=2)

    assert captured["indexer_id"] == 2
    assert captured["query"] == "The Two Towers 2002"
    assert items and items[0][1].startswith(
        "The Lord of the Rings: The Two Towers (2002)"
    )


def test_q_only_endpoint_returns_normalized(client, monkeypatch):
    from app.services import torznab

    monkeypatch.setattr(
        torznab,
        "q_only_movie_releases",
        lambda **kwargs: [
            (
                {"title": "raw", "guid": "g", "downloadUrl": "http://x/1"},
                "The Lord of the Rings: The Two Towers (2002) UHD BDRip-HEVC 2160p",
            )
        ],
    )

    response = client.get(
        "/torznab/movies-q/api"
        "?apikey=cinepick&t=movie&q=The+Two+Towers+2002&cat=2000"
    )

    assert response.status_code == 200
    assert "The Lord of the Rings: The Two Towers (2002)" in response.text




def test_q_only_feed_without_query_satisfies_radarr(client, monkeypatch):
    from app.services import torznab

    captured: dict = {}

    def fake_feed(**kwargs):
        captured.update(kwargs)
        return [
            (
                {"title": "raw", "guid": "g", "downloadUrl": "http://x/1"},
                "The Lord of the Rings: The Two Towers (2002) UHD BDRip-HEVC 2160p",
            )
        ]

    monkeypatch.setattr(torznab, "feed_releases", fake_feed)

    response = client.get(
        "/torznab/movies-q/api?apikey=cinepick&t=movie&cat=2000&limit=100"
    )

    assert response.status_code == 200
    assert "<item>" in response.text
    assert "CinePick · Movies Q" in response.text
    assert captured["indexer_id"] == 2
    assert captured["movie"] is True


def test_anime_movie_category_is_accepted():
    """Аниме-фильмы Tracker A лежат в 5070, а не в 2000."""
    from app.services import torznab

    rows = [
        {
            "title": "Мой сосед Тоторо / My Neighbor Totoro [Movie][1988][DUB] 1080p",
            "guid": "totoro-1",
            "categories": [{"id": 5070}],
        }
    ]
    result = torznab._movie_rows(
        rows, query="My Neighbor Totoro", normalize=True, year=1988
    )
    assert result
    assert result[0][1].startswith("My Neighbor Totoro (1988)")


def test_normalize_pack_count_expands_to_episode_range():
    """«Серии: 8 из 8» плюс число серий из TMDb → S02E01-E08 для Sonarr."""
    title = (
        "Властелин колец: Кольца власти / The Lord of the Rings: The Rings of Power "
        "/ Сезон: 2 / Серии: 8 из 8 [2024, WEB-DL 2160p]"
    )
    normalized = normalize_title(title, episode_count=8)
    assert "S02E01-E08" in normalized
    assert "WEB-DL 2160p" in normalized


def test_pack_range_not_applied_to_other_season():
    """Пак другого сезона не получает число серий запрошенного сезона."""
    title = (
        "Властелин колец: Кольца власти / The Lord of the Rings: The Rings of Power "
        "/ Сезон: 2 / Серии: 8 из 8 [2024, WEB-DL 2160p]"
    )
    normalized = normalize_title(title, episode_count=8, season=3)
    assert "S02E01" not in normalized
    assert "S02" in normalized


def test_series_title_matches_guards_tvdbid():
    from app.services.torznab import _series_title_matches

    # чужой сериал в выдаче по слову «Lucky» — tvdbid вешать нельзя
    assert not _series_title_matches(
        "Spelskandalen.S01.2022.WEB-DL.1080p.ExKinoRay", "Lucky 2026", "Lucky"
    )
    assert not _series_title_matches(
        "Xian tai you shu (2026) S01-S01 [2025, мелодрама]", "Lucky 2026", "Lucky"
    )
    # свой сериал — можно
    assert _series_title_matches("Lucky.S01.2026.WEB-DL.1080p", "Lucky 2026", "Lucky")
    assert _series_title_matches(
        "Xian tai you shu (2026) S01-S01", "Xian tai you shu 2026", "Xian tai you shu"
    )
