from __future__ import annotations

from app.quality import (
    evaluate_release,
    library_matches_profile,
    parse_release_title,
    pick_best_release,
    quality_resolution,
    resolution_from_size,
    size_contradicts_quality,
)


def test_parses_russian_dub_1080p():
    info = parse_release_title("Oppenheimer.2023.1080p.WEB-DL.DUB.Rus.mkv")
    assert info.resolution == 1080
    assert info.audio_language == "ru"
    assert info.source == "web-dl"


def test_profile_1080p_ru_matches():
    verdict = evaluate_release("Oppenheimer.2023.1080p.WEB-DL.DUB.Rus.mkv", "1080p_ru")
    assert verdict.matches is True


def test_profile_rejects_english_only():
    verdict = evaluate_release("Barbie.2023.1080p.WEB-DL.ENG.mkv", "1080p_ru")
    assert verdict.matches is False
    assert "russian" in verdict.reason


def test_profile_rejects_xvid_for_hd():
    # XviD в 1080p/4K — почти всегда SD или апскейл, даже если в названии 1080p
    verdict = evaluate_release(
        "My.Neighbor.Totoro.1988.XviD.BDRip.1080p", "1080p_ru"
    )
    assert verdict.matches is False
    assert "XviD" in verdict.reason

    # для 720p-профиля (original_subs) это не запрет
    verdict = evaluate_release("My.Neighbor.Totoro.1988.XviD.BDRip.720p", "original_subs")
    assert verdict.matches is True


def test_profile_rejects_low_resolution():
    verdict = evaluate_release("Interstellar.2014.720p.BluRay.DUB.Rus.mkv", "1080p_ru")
    assert verdict.matches is False


def test_unknown_resolution_is_unknown_not_ok():
    verdict = evaluate_release("Some.Movie.WEB-DL.DUB.Rus.mkv", "1080p_ru")
    assert verdict.matches is None


def test_unknown_audio_is_unknown():
    verdict = evaluate_release("Some.Movie.2023.1080p.WEB-DL.mkv", "1080p_ru")
    assert verdict.matches is None


def test_4k_hdr_profile():
    assert evaluate_release("Dune.2024.2160p.UHD.BluRay.HDR.DUB.Rus.mkv", "4k_hdr_ru").matches is True
    assert evaluate_release("Dune.2024.2160p.UHD.BluRay.SDR.DUB.Rus.mkv", "4k_hdr_ru").matches is False


def test_any_profile():
    assert evaluate_release("Movie.2023.720p.WEB-DL.ENG.mkv", "any").matches is True
    assert evaluate_release("Movie.2023.mkv", "any").matches is None


def test_library_profile_matching():
    assert library_matches_profile(1080, "1080p_ru") is True
    assert library_matches_profile(720, "1080p_ru") is False
    assert library_matches_profile(2160, "4k_hdr_ru", hdr=False) is False
    assert library_matches_profile(2160, "4k_hdr_ru", hdr=True) is True
    assert library_matches_profile(None, "any") is None


def test_pick_best_release_prefers_matching_and_seeders():
    releases = [
        {"title": "Movie.2023.720p.WEB-DL.ENG.mkv", "seeders": 100, "size": 1},
        {"title": "Movie.2023.1080p.WEB-DL.DUB.Rus.mkv", "seeders": 5, "size": 2},
    ]
    best, verdict = pick_best_release(releases, "1080p_ru")
    assert best is not None and "1080p" in best["title"]
    assert verdict is not None and verdict.matches is True


def test_parses_extended_release_metadata():
    info = parse_release_title(
        "Movie.2024.2160p.UHD.BluRay.REMUX.HDR10+.DV.H.265.10bit."
        "TrueHD.Atmos.7.1.DUB.Rus-EniaHD.mkv"
    )
    assert info.codec == "H.265"
    assert info.bit_depth == 10
    assert info.audio_codec == "TrueHD Atmos"
    assert info.audio_channels == "7.1"
    assert info.audio_kind == "Дубляж"
    assert info.release_group == "EniaHD"
    assert info.cam is False


def test_parses_studio_subtitles_and_cam():
    info = parse_release_title(
        "Movie.2010.1080p.WEB-DL.H.264.DTS-HD.MA.5.1.MVO.Jaskier.SoftSub.Rus.Eng.mkv"
    )
    assert info.audio_codec == "DTS-HD MA"
    assert info.audio_kind == "Многоголосый"
    assert info.studio == "Jaskier"
    assert info.subtitles == "SoftSub · Eng/Rus"

    cam = parse_release_title("Movie.2026.HDCAM.1080p.x264.AC3.avi")
    assert cam.cam is True


def test_parses_edition_and_codec_aliases():
    info = parse_release_title("Dune.2021.IMAX.Extended.2160p.UHD.BluRay.x265.10bit.DV.mkv")
    assert info.edition == ["IMAX", "Extended"]
    assert info.codec == "H.265"
    assert info.bit_depth == 10


def test_hdrezka_and_hdrip_are_not_hdr():
    for title in (
        "Чужая мама / Other Mommy (2026) WEB-DL 1080p | P | HDRezka Studio",
        "Movie.2023.1080p.HDRip.XviD.DUB.Rus.avi",
        "Movie.2023.1080p.WEB-DL.DVDRip.DUB.Rus.mkv",
    ):
        info = parse_release_title(title)
        assert info.hdr is False, title
        assert info.hdr_known is False, title


def test_hdr_markers_still_detected():
    for title in (
        "Dune.2024.2160p.UHD.BluRay.HDR.DUB.Rus.mkv",
        "Dune.2024.2160p.WEB-DL.HDR10+.DUB.Rus.mkv",
        "Dune.2024.2160p.WEB-DL.Dolby.Vision.DUB.Rus.mkv",
        "Dune.2024.2160p.WEB-DL.DoVi.DUB.Rus.mkv",
        "Dune.2024.2160p.WEB-DL.DV.DUB.Rus.mkv",
    ):
        info = parse_release_title(title)
        assert info.hdr is True, title


def test_parses_3d_release():
    for title in (
        "Shrek.2007.3D.Half-OU.1080p.BluRay.mkv",
        "Shrek.2007.HOU.1080p.BluRay.mkv",
        "Shrek.2007.HSBS.1080p.BluRay.mkv",
    ):
        assert parse_release_title(title).is_3d is True
    assert parse_release_title("Shrek.2007.1080p.BluRay.mkv").is_3d is False


def test_nya_kira_dub_is_russian():
    from app.quality import parse_release_title

    info = parse_release_title(
        "My Neighbor Totoro [1988] 1080p BDRip x265 DTS-HD MA 2.0 Kira [SEV]"
    )
    assert info.audio_language == "ru"
    assert info.resolution == 1080


def test_dual_audio_without_russian_stays_unknown():
    from app.quality import parse_release_title

    info = parse_release_title(
        "My Neighbor Totoro (1988) v2 [1080p x265 HEVC 10bit BluRay Dual Audio AAC]"
    )
    # качество распознано, а язык озвучки — нет: это не русский релиз
    assert info.resolution == 1080
    assert info.source == "bluray"
    assert info.audio_language is None


def test_quality_resolution_from_radarr_name():
    assert quality_resolution("Bluray-1080p") == 1080
    assert quality_resolution("WEBDL-720p") == 720
    assert quality_resolution("Remux-2160p") == 2160
    assert quality_resolution("Unknown") == 0
    assert quality_resolution(None) == 0


def test_size_contradicts_guessed_720p():
    """8.9 ГБ за 119 минут — это 1080p, а не 720p."""
    size = 9_535_939_973
    assert size_contradicts_quality(size, "WEBDL-720p", 119) is True
    assert size_contradicts_quality(size, "Bluray-1080p", 119) is False
    # без длительности работает абсолютный потолок: 8.9 ГБ > 6 ГБ для 720p
    assert size_contradicts_quality(size, "WEBDL-720p") is True


def test_size_contradicts_only_when_really_off():
    small_sd = int(1.4 * 2**30)
    assert size_contradicts_quality(small_sd, "Bluray-480p", 119) is False
    normal_720p = int(3 * 2**30)
    assert size_contradicts_quality(normal_720p, "WEBDL-720p", 120) is False


def test_resolution_from_size_picks_plausible_height():
    size = 9_535_939_973
    assert resolution_from_size(size, 119) == 1080
    assert resolution_from_size(int(1.4 * 2**30), 119) == 480
    assert resolution_from_size(int(57 * 2**30), 152) == 2160
    assert resolution_from_size(0) is None


def test_relevant_release_rejects_other_year():
    from app.quality import is_relevant_release

    # Релиз 1998 года не должен считаться релизом фильма 2026 года.
    assert not is_relevant_release(
        "Ebenezer (1998) [AVO]", "Скрудж", "Ebenezer", year=2026
    )
    assert is_relevant_release(
        "Ebenezer (2026) [1080p] [DVO]", "Скрудж", "Ebenezer", year=2026
    )
    # Допуск ±1: трекер и TMDb могут расходиться на год.
    assert is_relevant_release(
        "A Cure for Wellness (2016) BDRip", "A Cure for Wellness", year=2017
    )
    # Год без релиза не мешает: сравнивать нечего.
    assert is_relevant_release("Ebenezer [AVO]", "Ebenezer", year=2026)


def test_relevant_release_ignores_year_inside_title():
    from app.quality import is_relevant_release

    assert is_relevant_release(
        "Blade Runner 2049 1080p BDRip", "Blade Runner 2049", year=2017
    )
    assert is_relevant_release("1917.2019.BDRip", "1917", year=2019)
    assert is_relevant_release("2012 (2009) BDRip", "2012", year=2009)


def test_meets_quality_compares_requested_and_file_resolution():
    from app.quality import meets_quality

    assert meets_quality("4k", "Bluray-1080p") is False
    assert meets_quality("4k", "Bluray-2160p") is True
    assert meets_quality("1080p", "Bluray-720p") is False
    assert meets_quality("1080p", "Bluray-1080p") is True
    # неизвестное качество файла не блокирует заявку навсегда
    assert meets_quality("4k", None) is True
    assert meets_quality(None, "Bluray-480p") is True


def test_release_year_mismatch():
    from app.quality import release_year_mismatch

    assert release_year_mismatch("The Fall (2006) [1080p] [DVO]", "The Fall", year=2008)
    # допуск ±1: премьера и мировой прокат расходятся
    assert not release_year_mismatch("The Fall (2007) [1080p]", "The Fall", year=2008)
    assert not release_year_mismatch("The Fall [1080p]", "The Fall", year=2008)
    assert not release_year_mismatch(None, "The Fall", year=2008)
    # год в самом названии не считается годом релиза
    assert not release_year_mismatch(
        "Blade Runner 2049 1080p", "Blade Runner 2049", year=2017
    )
    assert not release_year_mismatch("1917.2019.BDRip", "1917", year=2019)
