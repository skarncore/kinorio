from __future__ import annotations


def test_bilingual_title_becomes_english():
    """Tracker B TV: русское название первым ломало Sonarr (Unknown Series)."""
    from app.services.torznab import normalize_bilingual_title

    source = (
        "Хорошая дочь / The Good Daughter [S01] (2026) WEB-DL 1080p | P-WinMedia"
    )
    result = normalize_bilingual_title(source, "The Good Daughter", year=2026)
    assert result.startswith("The Good Daughter [S01]")
    assert "1080p" in result
    assert "Хорошая" not in result


def test_bilingual_keeps_latin_titles_untouched():
    from app.services.torznab import normalize_bilingual_title

    source = "The Good Daughter [S01] (2026) WEB-DL 1080p"
    assert normalize_bilingual_title(source, "The Good Daughter", year=2026) == source


def test_bilingual_season_only_becomes_episode_range():
    """Пак «[S01]» без диапазона Sonarr принимал за одиночный эпизод."""
    from app.services.torznab import normalize_bilingual_title

    source = (
        "Хорошая дочь / The Good Daughter [S01] (2026) WEB-DL 1080p | P-WinMedia"
    )
    result = normalize_bilingual_title(
        source, "The Good Daughter", year=2026, episode_count=6
    )
    assert "S01E01-E06" in result
    assert "[S01]" not in result


def test_bilingual_season_only_kept_without_episode_count():
    """Без числа серий из TMDb название остаётся прежним."""
    from app.services.torznab import normalize_bilingual_title

    source = "Хорошая дочь / The Good Daughter [S01] (2026) WEB-DL 1080p"
    result = normalize_bilingual_title(source, "The Good Daughter", year=2026)
    assert "S01E01" not in result
    assert "[S01]" in result


def test_bilingual_range_skipped_for_other_season():
    from app.services.torznab import normalize_bilingual_title

    source = "Хорошая дочь / The Good Daughter [S01] (2026) WEB-DL 1080p"
    result = normalize_bilingual_title(
        source, "The Good Daughter", year=2026, episode_count=6, season=2
    )
    assert "S01E01" not in result
    assert "[S01]" in result
