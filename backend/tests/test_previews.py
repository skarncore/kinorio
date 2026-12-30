from __future__ import annotations

from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

from app.config import Settings
from app.db import SessionLocal
from app.models import Title, TitlePreview
from app import preview_worker
from app.services import previews
from app.services import preview_select as ps
from app.services.jellyfin import JellyfinClient
from app.utils import utcnow


def _metrics(
    brightness: float = 0.45,
    motion: float = 0.05,
    cuts: int = 2,
    silence: list[tuple[float, float]] | None = None,
    *,
    has_audio: bool = True,
    count: int = 240,
) -> ps.ZoneMetrics:
    values = [brightness] * count
    diffs = [0.0] + [motion] * (count - 1)
    cut_flags = [False] * count
    for index in range(1, min(count, 1 + cuts * 4), 4):
        cut_flags[index] = True
    return ps.ZoneMetrics(
        fps=2.0,
        brightness=values,
        motion=diffs,
        cuts=cut_flags,
        has_audio=has_audio,
        audio_known=True,
        silence=list(silence or []),
    )


def _analyze_uniform(_path, _start, duration, has_audio):
    count = max(2, int(round(duration * 2)))
    return ps.ZoneMetrics(
        fps=2.0,
        brightness=[0.45] * count,
        motion=[0.0] + [0.05] * (count - 1),
        cuts=[False] + [True if index == 5 else False for index in range(1, count)],
        has_audio=has_audio,
        audio_known=True,
        silence=[],
    )


# -- path mapping ----------------------------------------------------------


def test_map_jellyfin_path_identity_and_prefix():
    assert (
        previews.map_jellyfin_path("/media/Movies/A.mkv", "/media:/media")
        == "/media/Movies/A.mkv"
    )
    assert (
        previews.map_jellyfin_path(
            "/jellyfin/movies/A.mkv", "/jellyfin/movies:/media/movies"
        )
        == "/media/movies/A.mkv"
    )
    assert previews.map_jellyfin_path("/other/A.mkv", "/media:/media") == "/other/A.mkv"
    assert previews.map_jellyfin_path("/media/A.mkv", "") == "/media/A.mkv"


# -- selection algorithm ---------------------------------------------------


def test_movie_clip_count_formula_and_cap():
    assert ps.movie_clip_count(600) == 1
    assert ps.movie_clip_count(900) == 1
    assert ps.movie_clip_count(5400) == 6
    assert ps.movie_clip_count(7200) == 8
    assert ps.movie_clip_count(4 * 3600) == 8


def test_movie_usable_excludes_intro_and_final_third():
    segments = [{"type": "Intro", "start": 0, "end": 90}]
    chapters = [{"name": "End Credits", "start": 5700, "end": 6000}]
    intervals = ps.usable_intervals(6000, "movie", segments, chapters)
    assert intervals
    assert max(end for _, end in intervals) <= 6000 * 2 / 3
    assert min(start for start, _ in intervals) >= 90

    # финальная треть отрезана даже без титров
    plain = ps.usable_intervals(6000, "movie")
    assert max(end for _, end in plain) <= 4000


def test_series_usable_excludes_intro_and_outro_segments():
    segments = [
        {"type": "Intro", "start": 0, "end": 90},
        {"type": "Outro", "start": 2550, "end": 2700},
    ]
    intervals = ps.usable_intervals(2700, "tv", segments, [])
    assert intervals
    assert min(start for start, _ in intervals) >= 90
    assert max(end for _, end in intervals) <= 2550


def test_score_prefers_bright_moving_audible_window():
    good = ps.score_zone_window(_metrics(0.45, 0.05, 2), 0.0, 15.0, 7.5)
    black = ps.score_zone_window(_metrics(0.01, 0.05, 2), 0.0, 15.0, 7.5)
    silent = ps.score_zone_window(
        _metrics(0.45, 0.05, 2, silence=[(0.0, 60.0)]), 0.0, 15.0, 7.5
    )
    still = ps.score_zone_window(_metrics(0.45, 0.001, 2), 0.0, 15.0, 7.5)
    assert good > black
    assert good > silent
    assert good > still


def test_select_segments_movie_plan():
    sources = [{"local_path": "/media/movies/test.mkv", "duration": 5400.0}]
    selected = ps.select_segments(
        sources,
        media_type="movie",
        probe_fn=lambda _path: ps.ProbeInfo(duration=5400.0, has_audio=True),
        analyze_fn=_analyze_uniform,
    )
    assert len(selected) == 6
    assert all(item.duration == 15.0 for item in selected)
    assert all(item.source_index == 0 for item in selected)
    starts = [item.start for item in selected]
    assert starts == sorted(starts)
    # без финальной трети
    assert max(start + 15.0 for start in starts) <= 5400 * 2 / 3
    # куски не перекрываются
    for first, second in zip(starts, starts[1:]):
        assert second >= first + 15.0


def test_select_segments_series_first_three_episodes():
    sources = [
        {"local_path": f"/media/tv/show/e{index}.mkv", "duration": 2700.0}
        for index in range(3)
    ]
    selected = ps.select_segments(
        sources,
        media_type="tv",
        probe_fn=lambda _path: ps.ProbeInfo(duration=2700.0, has_audio=True),
        analyze_fn=_analyze_uniform,
    )
    assert len(selected) == 3
    assert [item.source_index for item in selected] == [0, 1, 2]
    assert all(item.duration == 15.0 for item in selected)
    for item in selected:
        center = item.start + item.duration / 2
        # кусок из середины серии с небольшим допуском на скоринг
        assert abs(center - 1350.0) < 6.0


def test_select_segments_short_series_is_one_clip():
    sources = [
        {"local_path": f"/media/tv/short/e{index}.mkv", "duration": 45.0}
        for index in range(3)
    ]
    selected = ps.select_segments(
        sources,
        media_type="tv",
        probe_fn=lambda _path: ps.ProbeInfo(duration=45.0, has_audio=True),
        analyze_fn=_analyze_uniform,
    )
    assert len(selected) == 1
    assert selected[0].source_index == 0
    assert selected[0].duration == 15.0


def test_select_segments_series_skips_intro_and_outro():
    source = {
        "local_path": "/media/tv/show/e1.mkv",
        "duration": 2700.0,
        "segments": [
            {"type": "Intro", "start": 0, "end": 90},
            {"type": "Outro", "start": 2550, "end": 2700},
        ],
    }
    selected = ps.select_segments(
        [source],
        media_type="tv",
        probe_fn=lambda _path: ps.ProbeInfo(duration=2700.0, has_audio=True),
        analyze_fn=_analyze_uniform,
    )
    assert len(selected) == 1
    assert selected[0].start >= 90
    assert selected[0].start + selected[0].duration <= 2550


def test_select_segments_scoring_picks_good_part_of_zone():
    """Скоринг уводит окно от чёрной/тихой части к живой рядом с целью."""
    source = {"local_path": "/media/movies/dark.mkv", "duration": 2700.0}
    calls: list[tuple[float, float]] = []

    def analyze(_path, start, duration, has_audio):
        calls.append((start, duration))
        count = max(2, int(round(duration * 2)))
        # первая треть зоны — чёрная и почти без движения, остальное — хорошее
        split = count // 3
        brightness = [0.01] * split + [0.45] * (count - split)
        motion = [0.0] * count
        for index in range(split + 1, count):
            motion[index] = 0.05
        cuts = [False] * count
        for index in range(split + 4, count, 16):
            cuts[index] = True
        return ps.ZoneMetrics(
            fps=2.0,
            brightness=brightness,
            motion=motion,
            cuts=cuts,
            has_audio=has_audio,
            audio_known=True,
            silence=[],
        )

    selected = ps.select_segments(
        [source],
        media_type="movie",
        probe_fn=lambda _path: ps.ProbeInfo(duration=2700.0, has_audio=True),
        analyze_fn=analyze,
    )
    assert calls and selected
    # окно не должно целиком лежать в чёрной части зоны
    zone_start, zone_duration = calls[0]
    zone_count = int(round(zone_duration * 2))
    split_time = zone_start + (zone_count // 3) / 2.0
    assert selected[0].start >= split_time - 1.0


# -- Jellyfin manifest parsing --------------------------------------------


def test_jellyfin_preview_source_parses_media_fields():
    client = JellyfinClient.__new__(JellyfinClient)
    client.settings = Settings(_env_file=None)
    client.mock = False
    client.enabled = False
    ticks = 10_000_000
    row = {
        "Id": "episode-1",
        "MediaSources": [{"Path": "/media/TV/Show/S01E01.mkv"}],
        "RunTimeTicks": 120 * ticks,
        "Chapters": [
            {"Name": "Intro", "StartPositionTicks": 0},
            {"Name": "Part", "StartPositionTicks": 60 * ticks},
        ],
    }
    source = client._preview_source(row)
    assert source is not None
    assert source["path"] == "/media/TV/Show/S01E01.mkv"
    assert source["duration"] == 120.0
    assert [chapter["start"] for chapter in source["chapters"]] == [0.0, 60.0]
    assert [chapter["end"] for chapter in source["chapters"]] == [60.0, 120.0]
    assert source["segments"] == []


# -- queue, serving, cache -------------------------------------------------


def _preview_file(tmp_path, name="movie-603.mp4", content=b"0123456789"):
    directory = tmp_path / "previews"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    path.write_bytes(content)
    return path


def test_ready_url_and_serving_range(client, db, tmp_path, monkeypatch):
    monkeypatch.setattr(previews, "previews_dir", lambda: tmp_path / "previews")
    _preview_file(tmp_path)
    db.add(
        TitlePreview(
            tmdb_id=603,
            media_type="movie",
            status="ready",
            file_name="movie-603.mp4",
            fingerprint="fp-1",
            manifest_json={},
            source_key="k",
        )
    )
    db.commit()

    assert previews.ready_url(db, 603, "movie") == "/api/previews/movie/603"

    full = client.get("/api/previews/movie/603")
    assert full.status_code == 200
    assert full.content == b"0123456789"
    assert full.headers["content-type"] == "video/mp4"
    assert full.headers["accept-ranges"] == "bytes"
    etag = full.headers["etag"]

    partial = client.get(
        "/api/previews/movie/603", headers={"Range": "bytes=2-5"}
    )
    assert partial.status_code == 206
    assert partial.content == b"2345"
    assert partial.headers["content-range"] == "bytes 2-5/10"
    assert partial.headers["content-length"] == "4"

    suffix = client.get(
        "/api/previews/movie/603", headers={"Range": "bytes=-3"}
    )
    assert suffix.status_code == 206
    assert suffix.content == b"789"

    not_modified = client.get(
        "/api/previews/movie/603", headers={"If-None-Match": etag}
    )
    assert not_modified.status_code == 304

    bad_range = client.get(
        "/api/previews/movie/603", headers={"Range": "bytes=50-"}
    )
    assert bad_range.status_code == 416
    assert bad_range.headers["content-range"] == "bytes */10"

    # не ready — 404, даже если файл лежит на диске
    row = db.query(TitlePreview).filter_by(tmdb_id=603).one()
    row.status = "processing"
    db.commit()
    assert client.get("/api/previews/movie/603").status_code == 404
    assert previews.ready_url(db, 603, "movie") is None


def test_plan_library_add_update_unchanged_remove(db, tmp_path, monkeypatch):
    import app.services.jellyfin as jellyfin_module

    monkeypatch.setattr(previews, "previews_dir", lambda: tmp_path)
    snapshot: dict[int, dict] = {
        603: {
            "tmdb_id": 603,
            "media_type": "movie",
            "type": "Movie",
            "item_id": "jf-603",
            "title": "Матрица",
        }
    }

    class FakeJellyfin:
        def library(self):
            return dict(snapshot)

    monkeypatch.setattr(jellyfin_module, "jellyfin", lambda: FakeJellyfin())
    manifest = {
        "tmdb_id": 603,
        "media_type": "movie",
        "sources": [{"path": "/media/movies/matrix.mkv", "duration": 8000.0}],
    }
    monkeypatch.setattr(
        previews, "_build_manifest", lambda _media_type, _info: dict(manifest)
    )

    assert previews.plan_library(db) == {
        "added": 1,
        "updated": 0,
        "unchanged": 0,
        "removed": 0,
    }
    row = db.query(TitlePreview).filter_by(tmdb_id=603).one()
    assert row.status == "pending"
    assert row.source_key

    row.status = "ready"
    row.fingerprint = "fp"
    row.file_name = "movie-603.mp4"
    db.commit()
    (tmp_path / "movie-603.mp4").write_bytes(b"clip")
    assert previews.plan_library(db) == {
        "added": 0,
        "updated": 0,
        "unchanged": 1,
        "removed": 0,
    }
    db.refresh(row)
    assert row.status == "ready"

    # исходник в Jellyfin изменился — задание снова pending
    manifest = {
        "tmdb_id": 603,
        "media_type": "movie",
        "sources": [{"path": "/media/movies/matrix-new.mkv", "duration": 8000.0}],
    }
    monkeypatch.setattr(
        previews, "_build_manifest", lambda _media_type, _info: dict(manifest)
    )
    assert previews.plan_library(db) == {
        "added": 0,
        "updated": 1,
        "unchanged": 0,
        "removed": 0,
    }
    db.refresh(row)
    assert row.status == "pending"
    assert row.fingerprint is None

    # тайтл пропал из медиатеки — строка и файл удаляются
    row.status = "ready"
    row.file_name = "movie-603.mp4"
    row.fingerprint = "fp"
    db.commit()
    snapshot.clear()
    assert previews.plan_library(db) == {
        "added": 0,
        "updated": 0,
        "unchanged": 0,
        "removed": 1,
    }
    assert db.query(TitlePreview).filter_by(tmdb_id=603).first() is None
    assert not (tmp_path / "movie-603.mp4").exists()


def test_title_feed_exposes_preview_url_only_for_library(db, tmp_path, monkeypatch):
    from app.services import title_feed

    monkeypatch.setattr(previews, "previews_dir", lambda: tmp_path)
    (tmp_path / "movie-603.mp4").write_bytes(b"clip")
    db.add(
        Title(
            id="t-603",
            tmdb_id=603,
            media_type="movie",
            title="Матрица",
            original_title="The Matrix",
            year=1999,
            poster_path="/m.jpg",
            genres_json=[],
            vote_average=7.0,
            popularity=1.0,
        )
    )
    db.add(
        TitlePreview(
            tmdb_id=603,
            media_type="movie",
            status="ready",
            file_name="movie-603.mp4",
            fingerprint="fp",
            manifest_json={},
            source_key="k",
        )
    )
    db.commit()
    library_item = {
        "tmdb_id": 603,
        "media_type": "movie",
        "type": "Movie",
        "item_id": "jf-603",
        "quality": "Bluray-1080p",
        "resolution": None,
        "height": 1080,
        "audio_tracks": [],
    }
    monkeypatch.setattr(
        title_feed, "_library_snapshot", lambda: {603: library_item}
    )
    cached = {
        "tmdb_id": 603,
        "media_type": "movie",
        "title": "Матрица",
        "in_library": False,
        "status": "no_release",
        "action": "none",
        "release_status": "released",
        "source": "tmdb",
    }
    patched = title_feed._apply_live(db, cached, "1080p_ru", "movie")
    assert patched["in_library"] is True
    assert patched["preview_url"] == "/api/previews/movie/603"

    # вне медиатеки preview_url не отдаём
    monkeypatch.setattr(title_feed, "_library_snapshot", lambda: {})
    patched_absent = title_feed._apply_live(db, cached, "1080p_ru", "movie")
    assert patched_absent["in_library"] is False
    assert patched_absent["preview_url"] is None


# -- preview worker --------------------------------------------------------


def _worker_row(db, tmdb_id=603):
    row = TitlePreview(
        tmdb_id=tmdb_id,
        media_type="movie",
        status="pending",
        source_key="k",
        manifest_json={
            "tmdb_id": tmdb_id,
            "media_type": "movie",
            "sources": [
                {
                    "path": "/media/movies/matrix.mkv",
                    "duration": 8000.0,
                    "chapters": [],
                    "segments": [],
                }
            ],
        },
    )
    db.add(row)
    db.commit()
    return row


def test_preview_cpu_affinity_parse_and_apply(monkeypatch):
    assert preview_worker.parse_cpu_affinity("6,7") == {6, 7}
    assert preview_worker.parse_cpu_affinity("6-7") == {6, 7}
    assert preview_worker.parse_cpu_affinity("") == set()
    for bad in ("a", "7-6", "-1", "6-"):
        try:
            preview_worker.parse_cpu_affinity(bad)
        except ValueError:
            continue
        raise AssertionError(f"ожидалась ошибка для {bad!r}")

    calls: dict[str, object] = {}

    def fake_nice(delta: int) -> int:
        current = int(calls.get("nice", 0))
        calls["nice"] = current + delta
        return int(calls["nice"])

    def fake_run(cmd, **kwargs):
        calls["ionice"] = cmd

    def fake_setaffinity(pid: int, cpus: set[int]) -> None:
        assert pid == 0
        calls["affinity"] = set(cpus)

    monkeypatch.setattr(preview_worker.os, "nice", fake_nice)
    monkeypatch.setattr(preview_worker.shutil, "which", lambda name: "/usr/bin/ionice")
    monkeypatch.setattr(preview_worker.subprocess, "run", fake_run)
    monkeypatch.setattr(
        preview_worker.os, "sched_setaffinity", fake_setaffinity, raising=False
    )
    monkeypatch.setattr(
        preview_worker.os, "sched_getaffinity", lambda pid: {6, 7}, raising=False
    )
    settings = SimpleNamespace(
        preview_nice=19, preview_io_idle=True, preview_cpu_affinity="6-7"
    )
    applied = preview_worker.apply_process_limits(settings)
    assert applied == {"nice": 19, "ionice": "idle", "cpu_affinity": [6, 7]}
    assert calls["affinity"] == {6, 7}
    assert calls["ionice"][:3] == ["/usr/bin/ionice", "-c", "3"]

    # Пустой список ядер — affinity не трогаем; ошибки не роняют воркер.
    calls.clear()
    settings = SimpleNamespace(
        preview_nice=19, preview_io_idle=False, preview_cpu_affinity="bad"
    )
    applied = preview_worker.apply_process_limits(settings)
    assert "cpu_affinity" not in applied
    assert "affinity" not in calls


def test_preview_worker_processes_job_and_revalidates(db, tmp_path, monkeypatch):
    media = tmp_path / "matrix.mkv"
    media.write_bytes(b"source-v1")
    preview_dir = tmp_path / "previews"
    monkeypatch.setattr(previews, "previews_dir", lambda: preview_dir)
    monkeypatch.setattr(
        preview_worker.previews, "local_media_path", lambda path: str(media)
    )
    calls = {"select": 0}

    def fake_select(sources, *, media_type, probe_fn, analyze_fn):
        calls["select"] += 1
        assert media_type == "movie"
        assert sources[0]["local_path"] == str(media)
        return [ps.SelectedSegment(source_index=0, start=10.0, duration=15.0, score=0.9)]

    def fake_render(segments, sources, output_path, *, crf, preset, ffmpeg_bin, threads=2):
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(b"rendered-clip")
        return 15.0

    monkeypatch.setattr(preview_worker, "select_segments", fake_select)
    monkeypatch.setattr(preview_worker, "render_preview", fake_render)

    row = _worker_row(db)
    assert preview_worker.run_once(db) is True
    refreshed = db.get(TitlePreview, row.id)
    db.refresh(refreshed)
    assert refreshed.status == "ready"
    assert refreshed.file_name == "movie-603.mp4"
    assert refreshed.segments_count == 1
    assert refreshed.duration == 15.0
    assert refreshed.attempts == 0
    assert (preview_dir / "movie-603.mp4").read_bytes() == b"rendered-clip"
    assert calls["select"] == 1

    # очередь пуста; повторный проход ничего не делает
    assert preview_worker.run_once(db) is False
    assert calls["select"] == 1

    # исходник подменили — revalidate возвращает задание в pending
    media.write_bytes(b"source-v2-longer")
    assert preview_worker.revalidate_ready(db) == 1
    db.refresh(refreshed)
    assert refreshed.status == "pending"
    assert refreshed.fingerprint is None


def test_preview_worker_failure_attempts_and_failed_status(db, tmp_path, monkeypatch):
    media = tmp_path / "matrix.mkv"
    media.write_bytes(b"source")
    monkeypatch.setattr(previews, "previews_dir", lambda: tmp_path / "previews")
    monkeypatch.setattr(
        preview_worker.previews, "local_media_path", lambda path: str(media)
    )
    monkeypatch.setattr(
        preview_worker,
        "select_segments",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            ps.PreviewProcessError("boom")
        ),
    )
    row = _worker_row(db, tmdb_id=604)
    limit = max(1, int(preview_worker.get_settings().preview_max_attempts))
    for attempt in range(1, limit + 1):
        assert preview_worker.run_once(db) is True
        db.refresh(row)
        assert row.attempts == attempt
        assert "boom" in (row.error or "")
        expected = "failed" if attempt == limit else "pending"
        assert row.status == expected
    assert preview_worker.run_once(db) is False


def test_preview_worker_storage_limit_evicts_oldest(db, tmp_path, monkeypatch):
    preview_dir = tmp_path / "previews"
    preview_dir.mkdir()
    monkeypatch.setattr(previews, "previews_dir", lambda: preview_dir)
    older = utcnow() - timedelta(days=2)
    new = utcnow()
    rows = []
    for index, (tmdb_id, stamp) in enumerate(((701, older), (702, new))):
        name = f"movie-{tmdb_id}.mp4"
        (preview_dir / name).write_bytes(b"x" * (700 * 1024))
        row = TitlePreview(
            tmdb_id=tmdb_id,
            media_type="movie",
            status="ready",
            file_name=name,
            fingerprint=f"fp-{index}",
            manifest_json={},
            source_key=f"k-{index}",
            updated_at=stamp,
        )
        db.add(row)
        rows.append(row)
    db.commit()
    monkeypatch.setattr(
        preview_worker, "get_settings", lambda: SimpleNamespace(preview_max_total_mb=1)
    )
    assert preview_worker.enforce_storage_limit(db) == 1
    db.refresh(rows[0])
    db.refresh(rows[1])
    assert rows[0].status == "evicted"
    assert rows[0].file_name is None
    assert not (preview_dir / "movie-701.mp4").exists()
    assert rows[1].status == "ready"
    assert (preview_dir / "movie-702.mp4").exists()


def test_render_command_strips_source_chapters_and_data_streams():
    """Главы исходника не должны попадать в клип как bin_data (ломает loop в Safari)."""
    from pathlib import Path

    from app.services.preview_render import build_command

    cmd = build_command(
        [ps.SelectedSegment(source_index=0, start=10.0, duration=15.0, score=1.0)],
        [{"local_path": "/media/movie.mkv"}],
        Path("/data/previews/movie-1.mp4"),
    )
    joined = " ".join(cmd)
    assert "-map_chapters -1" in joined
    assert "-map_metadata -1" in joined
    assert "-dn" in joined
    assert "-sn" in joined
    assert "-an" in joined
    assert "+faststart" in joined
    assert "-threads 2" in joined
    assert "-filter_threads 2" in joined
    assert "-filter_complex_threads 2" in joined


def test_render_command_crops_letterbox_bars():
    """Чёрные полосы 2.39:1 в кадре 16:9 обрезаются до кодирования."""
    from pathlib import Path

    from app.services.preview_render import build_command, parse_cropdetect

    stderr = "\n".join(
        [
            "[Parsed_cropdetect_0] crop=1920:804:0:138",
            "[Parsed_cropdetect_0] crop=1920:804:0:138",
            "[Parsed_cropdetect_0] crop=1920:806:0:136",
        ]
    )
    assert parse_cropdetect(stderr) == (1920, 804, 0, 138)
    from app.services.preview_render import _valid_bar_crop

    assert _valid_bar_crop((1920, 804, 0, 138), 1920, 1080)
    assert _valid_bar_crop((1440, 1080, 240, 0), 1920, 1080)
    # тёмная сцена не должна выглядеть как несимметричная «полоса»
    assert not _valid_bar_crop((1920, 758, 0, 138), 1920, 1080)
    assert not _valid_bar_crop((550, 144, 868, 132), 1920, 1080)

    cmd = build_command(
        [ps.SelectedSegment(source_index=0, start=10.0, duration=15.0, score=1.0)],
        [{"local_path": "/media/movie.mkv"}],
        Path("/data/previews/movie-1.mp4"),
        crops={0: (1920, 804, 0, 138)},
    )
    assert "crop=1920:804:0:138,scale=" in " ".join(cmd)


def test_render_preview_applies_crop_to_every_segment(tmp_path, monkeypatch):
    """Crop должен попасть на все куски одного источника, иначе concat падает."""
    from pathlib import Path

    from app.services import preview_render as pr

    output = Path(tmp_path) / "movie-1.mp4"
    captured: list[str] = []

    monkeypatch.setattr(
        pr,
        "detect_content_crop",
        lambda path, times, **kwargs: (1268, 850, 326, 116),
    )

    def fake_run(cmd, **kwargs):
        captured.extend(cmd)
        # render_preview проверяет, что временный файл не пустой
        Path(cmd[-1]).write_bytes(b"mp4")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(pr.subprocess, "run", fake_run)

    segments = [
        ps.SelectedSegment(source_index=0, start=100.0, duration=15.0, score=1.0),
        ps.SelectedSegment(source_index=0, start=200.0, duration=15.0, score=1.0),
        ps.SelectedSegment(source_index=0, start=300.0, duration=15.0, score=1.0),
    ]
    duration = pr.render_preview(
        segments,
        [{"local_path": "/media/movie.mkv"}],
        output,
        ffmpeg_bin="ffmpeg",
        threads=2,
    )

    assert duration == 45.0
    assert output.is_file()
    joined = " ".join(captured)
    assert joined.count("crop=1268:850:326:116,scale=") == 3


def test_preview_worker_resets_stale_processing_on_start(db):
    row = TitlePreview(
        tmdb_id=999,
        media_type="movie",
        status="processing",
        source_key="k",
        manifest_json={},
    )
    db.add(row)
    db.commit()
    assert preview_worker.reset_stale_processing(db) == 1
    db.refresh(row)
    assert row.status == "pending"
    assert preview_worker.reset_stale_processing(db) == 0


def test_analyze_zone_single_pass_with_audio(monkeypatch):
    frame_size = ps.FRAME_WIDTH * ps.FRAME_HEIGHT
    frame_a = bytes([40]) * frame_size
    frame_b = bytes([200]) * frame_size
    calls: list[list[str]] = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        assert kwargs["capture_output"] is True
        return SimpleNamespace(
            returncode=0,
            stdout=frame_a + frame_b,
            stderr="silence_start: 1.5\nsilence_end: 4.0\n",
        )

    monkeypatch.setattr(ps.subprocess, "run", fake_run)
    metrics = ps.analyze_zone(
        "/media/movie.mkv", 10.0, 30.0, has_audio=True, ffmpeg_bin="ffmpeg"
    )
    assert len(calls) == 1, "видео и звук должны анализироваться одним проходом"
    cmd = calls[0]
    assert "silencedetect=noise=-40dB:d=0.5" in " ".join(cmd)
    assert "[0:v]" in " ".join(cmd)
    assert "rawvideo" in cmd
    assert metrics.audio_known is True
    assert metrics.silence == [(1.5, 4.0)]
    assert len(metrics.brightness) == 2
    assert metrics.fps == 2.0


def test_analyze_zone_falls_back_to_video_only_when_audio_fails(monkeypatch):
    frame_size = ps.FRAME_WIDTH * ps.FRAME_HEIGHT
    calls: list[list[str]] = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        if "silencedetect=noise=-40dB:d=0.5" in " ".join(cmd):
            return SimpleNamespace(returncode=1, stdout=b"", stderr="no audio")
        return SimpleNamespace(
            returncode=0, stdout=bytes([100]) * frame_size, stderr=""
        )

    monkeypatch.setattr(ps.subprocess, "run", fake_run)
    metrics = ps.analyze_zone("/media/movie.mkv", 0.0, 15.0, has_audio=True)
    assert len(calls) == 2
    assert metrics.audio_known is False
    assert metrics.silence == []
    assert len(metrics.brightness) == 1


def test_detect_content_crop_tolerates_non_utf8_ffmpeg_output(monkeypatch):
    from app.services import preview_render as pr

    calls: list[dict] = []
    monkeypatch.setattr(
        pr, "_source_size", lambda path, ffprobe_bin="ffprobe": (1920, 1080)
    )

    def fake_run(cmd, **kwargs):
        calls.append(kwargs)
        return SimpleNamespace(
            returncode=0,
            stdout="",
            stderr="crop=1920:804:0:138\n",
        )

    monkeypatch.setattr(pr.subprocess, "run", fake_run)
    crop = pr.detect_content_crop("/media/movie.mkv", [10.0], threads=2)
    assert crop == (1920, 804, 0, 138)
    assert calls and calls[0]["errors"] == "replace"
