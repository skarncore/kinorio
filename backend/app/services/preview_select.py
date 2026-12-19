"""Выбор отрезков и локальный скоринг для превью-клипов (D-108).

Алгоритм:
- фильмы: 15 секунд на каждые 15 минут длительности, не больше 8 кусков
  (потолок ~2 минуты), финальная треть не используется (без спойлеров);
- сериалы: первые 3 скачанные серии, по одному 15-секундному куску из
  середины каждой; если все серии короткие (≤60 с) — один кусок;
- начало/титры исключаются по MediaSegments/главам Jellyfin и эвристике;
- рядом с целевой позицией анализируется полоса 160p/2fps: яркость,
  движение, смены сцен, чёрные кадры и тишина; выбирается лучшее окно.

Функции чистые там, где возможно: `select_segments` принимает probe/analyze
функции, поэтому алгоритм тестируется без ffmpeg.
"""

from __future__ import annotations

import json
import math
import re
import subprocess
from dataclasses import dataclass, field
from typing import Any, Callable

CLIP_SECONDS = 15.0
MOVIE_STEP_SECONDS = 900.0
MOVIE_MAX_CLIPS = 8
SHORT_EPISODE_SECONDS = 60.0

FRAME_WIDTH = 160
FRAME_HEIGHT = 90
ANALYZE_FPS = 2.0
SEARCH_RADIUS = 45.0
CANDIDATE_STEP = 2.0
CUT_THRESHOLD = 0.12

_CHAPTER_EXCLUDE = re.compile(
    r"\b(intro|opening|outro|ending|credits?|recap|preview|theme)\b"
    r"|заставк|титр|конец|начальн|превью|анонс",
    re.IGNORECASE,
)
_SILENCE_START = re.compile(r"silence_start:\s*([0-9.]+)")
_SILENCE_END = re.compile(r"silence_end:\s*([0-9.]+)")


class PreviewProcessError(RuntimeError):
    """ffmpeg/ffprobe недоступен или завершился ошибкой."""


@dataclass
class ProbeInfo:
    duration: float
    has_audio: bool = True
    chapters: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class ZoneMetrics:
    fps: float
    brightness: list[float]
    motion: list[float]
    cuts: list[bool]
    has_audio: bool = True
    audio_known: bool = True
    silence: list[tuple[float, float]] = field(default_factory=list)


@dataclass
class SelectedSegment:
    source_index: int
    start: float
    duration: float
    score: float = 0.0


def _merge_intervals(intervals: list[tuple[float, float]]) -> list[tuple[float, float]]:
    ordered = sorted((max(0.0, a), max(0.0, b)) for a, b in intervals if b > a)
    merged: list[tuple[float, float]] = []
    for start, end in ordered:
        if merged and start <= merged[-1][1] + 0.05:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def _subtract_intervals(
    base: list[tuple[float, float]], excluded: list[tuple[float, float]]
) -> list[tuple[float, float]]:
    result = list(base)
    for ex_start, ex_end in _merge_intervals(excluded):
        next_result: list[tuple[float, float]] = []
        for start, end in result:
            if ex_end <= start or ex_start >= end:
                next_result.append((start, end))
                continue
            if ex_start > start:
                next_result.append((start, min(ex_start, end)))
            if ex_end < end:
                next_result.append((max(ex_end, start), end))
        result = next_result
    return [(a, b) for a, b in result if b - a > 0.25]


def metadata_exclusions(
    duration: float,
    segments: list[dict[str, Any]] | None = None,
    chapters: list[dict[str, Any]] | None = None,
) -> list[tuple[float, float]]:
    """Интервалы, которые нельзя показывать: Intro/Outro/Credits/Recap и главы."""
    excluded: list[tuple[float, float]] = []
    for segment in segments or []:
        kind = str(segment.get("type") or "").strip().lower()
        if not kind or kind == "unknown":
            continue
        try:
            start = float(segment.get("start") or 0)
            end = float(segment.get("end") or 0)
        except (TypeError, ValueError):
            continue
        if end > start:
            excluded.append((start, min(end, duration)))
    for index, chapter in enumerate(chapters or []):
        name = str(chapter.get("name") or "")
        if not name or not _CHAPTER_EXCLUDE.search(name):
            continue
        try:
            start = float(chapter.get("start") or 0)
        except (TypeError, ValueError):
            continue
        end = chapter.get("end")
        if end is None and index + 1 < len(chapters or []):
            end = chapters[index + 1].get("start")  # type: ignore[index]
        try:
            end_value = float(end) if end is not None else duration
        except (TypeError, ValueError):
            end_value = duration
        if end_value > start:
            excluded.append((start, min(end_value, duration)))
    return excluded


def usable_intervals(
    duration: float,
    media_type: str,
    segments: list[dict[str, Any]] | None = None,
    chapters: list[dict[str, Any]] | None = None,
) -> list[tuple[float, float]]:
    """Допустимые для клипа интервалы: без начала, финальной трети и титров."""
    if duration <= 0:
        return []
    if media_type == "movie":
        start_guard = min(duration * 0.05, max(20.0, min(180.0, duration * 0.025)))
        end_guard = min(duration * 0.05, max(15.0, min(240.0, duration * 0.035)))
        # финальная треть не используется — там развязка/спойлеры
        usable_end = min(duration * 2.0 / 3.0, duration - end_guard)
    else:
        start_guard = min(duration * 0.05, max(5.0, min(90.0, duration * 0.02)))
        end_guard = min(duration * 0.03, max(3.0, min(60.0, duration * 0.02)))
        usable_end = duration - end_guard
    start_guard = min(start_guard, duration)
    if usable_end - start_guard < 1.0:
        # совсем короткий ролик — оставляем доступным почти весь
        start_guard = min(duration * 0.05, duration)
        usable_end = max(start_guard + 0.5, duration * 0.95)
    excluded = metadata_exclusions(duration, segments, chapters)
    intervals = _subtract_intervals([(start_guard, usable_end)], excluded)
    if not intervals:
        fallback_end = max(start_guard + 0.5, usable_end)
        intervals = [(start_guard, min(duration, fallback_end))]
    return intervals


def _point_at_fraction(
    intervals: list[tuple[float, float]], fraction: float
) -> tuple[float, int] | None:
    total = sum(end - start for start, end in intervals)
    if total <= 0:
        return None
    target = max(0.0, min(1.0, fraction)) * total
    walked = 0.0
    for index, (start, end) in enumerate(intervals):
        length = end - start
        if target <= walked + length or index == len(intervals) - 1:
            return start + max(0.0, min(length, target - walked)), index
        walked += length
    return None


def movie_clip_count(duration: float) -> int:
    """15 секунд на каждые 15 минут, но не больше 8 кусков (~2 минуты)."""
    if duration <= 0:
        return 1
    return max(1, min(MOVIE_MAX_CLIPS, int(math.floor(duration / MOVIE_STEP_SECONDS + 0.5))))


def _candidate_starts(
    interval: tuple[float, float], target_center: float, window: float
) -> tuple[list[float], float, float]:
    start, end = interval
    max_start = max(start, end - window)
    if max_start <= start + 0.01:
        return [start], start, end
    low = max(start, target_center - SEARCH_RADIUS - window / 2.0)
    high = min(max_start, target_center + SEARCH_RADIUS - window / 2.0)
    if high < low:
        clamped = max(start, min(max_start, target_center - window / 2.0))
        low = high = clamped
    starts: list[float] = []
    cursor = low
    while cursor < high - 0.01:
        starts.append(round(cursor, 3))
        cursor += CANDIDATE_STEP
    if not starts or abs(starts[-1] - high) > 0.01:
        starts.append(round(high, 3))
    return starts, min(starts), max(starts) + window


def _overlap_ratio(
    start: float, duration: float, intervals: list[tuple[float, float]]
) -> float:
    if duration <= 0:
        return 0.0
    total = 0.0
    end = start + duration
    for a, b in intervals:
        total += max(0.0, min(end, b) - max(start, a))
    return total / duration


def score_zone_window(
    zone: ZoneMetrics,
    start_rel: float,
    duration: float,
    target_rel: float,
    radius: float = SEARCH_RADIUS,
) -> float:
    """Оценка окна [start_rel, start_rel+duration] внутри проанализированной зоны."""
    if duration <= 0:
        return -1.0
    fps = zone.fps or ANALYZE_FPS
    count = len(zone.brightness)
    if count == 0:
        return 0.0
    i0 = max(0, min(count - 1, int(round(start_rel * fps))))
    i1 = max(i0 + 1, min(count, int(round((start_rel + duration) * fps))))
    bright = zone.brightness[i0:i1]
    if not bright:
        return 0.0
    mean_brightness = sum(bright) / len(bright)
    if 0.28 <= mean_brightness <= 0.68:
        brightness_score = 1.0
    elif mean_brightness < 0.28:
        brightness_score = max(0.0, 1.0 - (0.28 - mean_brightness) / 0.28)
    else:
        brightness_score = max(0.0, 1.0 - (mean_brightness - 0.68) / 0.32)
    dark_fraction = sum(
        1 for value in bright if value < 0.07 or value > 0.94
    ) / len(bright)
    visibility_score = 1.0 - dark_fraction

    diffs: list[float] = []
    cuts = 0
    for index in range(i0 + 1, i1):
        if index >= len(zone.motion):
            break
        if index < len(zone.cuts) and zone.cuts[index]:
            cuts += 1
            continue
        diffs.append(zone.motion[index])
    mean_motion = sum(diffs) / len(diffs) if diffs else 0.0
    motion_score = min(1.0, mean_motion / 0.035)
    if 1 <= cuts <= 3:
        cuts_score = 1.0
    elif cuts == 0:
        cuts_score = 0.72
    elif cuts <= 6:
        cuts_score = 0.82
    else:
        cuts_score = max(0.3, 1.0 - (cuts - 6) * 0.1)

    if not zone.has_audio:
        audio_score = 0.65
    elif not zone.audio_known:
        audio_score = 0.72
    else:
        silent = 0.0
        for seg_start, seg_end in zone.silence:
            silent += max(0.0, min(seg_end, start_rel + duration) - max(seg_start, start_rel))
        silent_ratio = min(1.0, silent / duration)
        audio_score = max(0.0, 1.0 - silent_ratio / 0.75)

    center = start_rel + duration / 2.0
    distance = min(1.0, abs(center - target_rel) / max(radius, 1.0))
    total = (
        0.32 * motion_score
        + 0.22 * brightness_score
        + 0.14 * cuts_score
        + 0.17 * audio_score
        + 0.15 * visibility_score
    )
    return total - 0.18 * distance


def _select_for_source(
    *,
    source_index: int,
    path: str,
    duration: float,
    media_type: str,
    fractions: list[float],
    segments: list[dict[str, Any]] | None,
    chapters: list[dict[str, Any]] | None,
    has_audio: bool,
    analyze_fn: Callable[[str, float, float, bool], ZoneMetrics],
    selected: list[SelectedSegment],
    avoid: list[tuple[float, float]],
) -> None:
    intervals = usable_intervals(duration, media_type, segments, chapters)
    if not intervals:
        return
    for fraction in fractions:
        point = _point_at_fraction(intervals, fraction)
        if point is None:
            continue
        target_center, interval_index = point
        interval = intervals[interval_index]
        window = min(CLIP_SECONDS, interval[1] - interval[0])
        if window <= 0.5:
            continue
        starts, zone_start, zone_end = _candidate_starts(interval, target_center, window)
        zone_duration = max(window, zone_end - zone_start)
        zone = analyze_fn(path, zone_start, zone_duration, has_audio)
        target_rel = max(0.0, min(zone_duration, target_center - zone_start))
        scored: list[tuple[float, float]] = []
        fallback: list[tuple[float, float]] = []
        for start in starts:
            rel = start - zone_start
            value = score_zone_window(zone, rel, window, target_rel, SEARCH_RADIUS)
            overlap = _overlap_ratio(start, window, avoid)
            if overlap > 0.05:
                fallback.append((value - 0.5 * overlap, start))
            else:
                scored.append((value, start))
        pool = scored or fallback
        if not pool:
            continue
        best_score, best_start = max(pool, key=lambda item: item[0])
        selected.append(
            SelectedSegment(
                source_index=source_index,
                start=round(best_start, 3),
                duration=round(window, 3),
                score=round(best_score, 4),
            )
        )
        avoid.append((best_start, best_start + window))


def select_segments(
    sources: list[dict[str, Any]],
    *,
    media_type: str,
    probe_fn: Callable[[str], ProbeInfo | None],
    analyze_fn: Callable[[str, float, float, bool], ZoneMetrics],
) -> list[SelectedSegment]:
    """Собрать план нарезки из манифеста источников.

    `sources` — элементы manifest["sources"] с уже подставленным полем
    `local_path` (путь внутри контейнера).
    """
    if not sources:
        return []
    probes: list[ProbeInfo | None] = []
    for source in sources:
        path = str(source.get("local_path") or "")
        try:
            info = probe_fn(path) if path else None
        except Exception:
            info = None
        probes.append(info)

    def duration_of(index: int) -> float:
        info = probes[index]
        if info is not None and info.duration > 0:
            return info.duration
        try:
            return float(sources[index].get("duration") or 0)
        except (TypeError, ValueError):
            return 0.0

    selected: list[SelectedSegment] = []
    if media_type == "tv":
        indexes = [i for i in range(min(3, len(sources))) if duration_of(i) > 0]
        if not indexes:
            return []
        durations = [duration_of(i) for i in indexes]
        short_series = all(value <= SHORT_EPISODE_SECONDS for value in durations)
        if short_series:
            indexes = indexes[:1]
        for index in indexes:
            probe = probes[index]
            info = probe or ProbeInfo(
                duration=duration_of(index),
                has_audio=True,
                chapters=[],
            )
            if probe is not None and probe.duration <= 0:
                info = ProbeInfo(
                    duration=duration_of(index),
                    has_audio=probe.has_audio,
                    chapters=probe.chapters,
                )
            source = sources[index]
            chapters = list(source.get("chapters") or [])
            # главы из ffprobe добавляем, если Jellyfin их не дал
            if not chapters and info.chapters:
                chapters = info.chapters
            avoid: list[tuple[float, float]] = []
            _select_for_source(
                source_index=index,
                path=str(source.get("local_path") or ""),
                duration=duration_of(index),
                media_type="tv",
                fractions=[0.5],
                segments=source.get("segments") or [],
                chapters=chapters,
                has_audio=info.has_audio,
                analyze_fn=analyze_fn,
                selected=selected,
                avoid=avoid,
            )
    else:
        index = 0
        duration = duration_of(index)
        if duration <= 0:
            return []
        probe = probes[0]
        info = probe or ProbeInfo(duration=duration, has_audio=True, chapters=[])
        source = sources[0]
        chapters = list(source.get("chapters") or [])
        if not chapters and info.chapters:
            chapters = info.chapters
        count = movie_clip_count(duration)
        fractions = [(i + 0.5) / count for i in range(count)]
        avoid_movie: list[tuple[float, float]] = []
        _select_for_source(
            source_index=index,
            path=str(source.get("local_path") or ""),
            duration=duration,
            media_type="movie",
            fractions=fractions,
            segments=source.get("segments") or [],
            chapters=chapters,
            has_audio=info.has_audio,
            analyze_fn=analyze_fn,
            selected=selected,
            avoid=avoid_movie,
        )
    return selected


# -- ffprobe / ffmpeg I/O ---------------------------------------------------


def probe_media(path: str, ffprobe_bin: str = "ffprobe") -> ProbeInfo | None:
    """Длительность, наличие звука и главы файла через ffprobe."""
    try:
        result = subprocess.run(
            [
                ffprobe_bin,
                "-v",
                "error",
                "-print_format",
                "json",
                "-show_format",
                "-show_streams",
                "-show_chapters",
                path,
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=90,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise PreviewProcessError(f"ffprobe failed: {exc}") from exc
    if result.returncode != 0:
        raise PreviewProcessError(f"ffprobe exited {result.returncode}")
    try:
        data = json.loads(result.stdout or "{}")
    except ValueError as exc:
        raise PreviewProcessError("ffprobe returned invalid JSON") from exc
    duration = 0.0
    try:
        duration = float((data.get("format") or {}).get("duration") or 0)
    except (TypeError, ValueError):
        duration = 0.0
    has_audio = False
    for stream in data.get("streams") or []:
        if stream.get("codec_type") == "video" and duration <= 0:
            try:
                duration = float(stream.get("duration") or 0)
            except (TypeError, ValueError):
                pass
        elif stream.get("codec_type") == "audio":
            has_audio = True
    chapters: list[dict[str, Any]] = []
    for chapter in data.get("chapters") or []:
        try:
            start = float(chapter.get("start_time") or 0)
            end = float(chapter.get("end_time") or 0)
        except (TypeError, ValueError):
            continue
        tags = chapter.get("tags") or {}
        chapters.append({"name": str(tags.get("title") or ""), "start": start, "end": end})
    return ProbeInfo(duration=duration, has_audio=has_audio, chapters=chapters)


def _parse_silence(
    text: str | bytes | None, duration: float
) -> list[tuple[float, float]]:
    if isinstance(text, bytes):
        text = text.decode("utf-8", errors="replace")
    payload = text or ""
    starts = [float(value) for value in _SILENCE_START.findall(payload)]
    ends = [float(value) for value in _SILENCE_END.findall(payload)]
    intervals: list[tuple[float, float]] = []
    for index, begin in enumerate(starts):
        finish = ends[index] if index < len(ends) else duration
        finish = min(finish, duration)
        if finish > begin:
            intervals.append((begin, finish))
    return intervals


def _build_analyze_command(
    path: str,
    start: float,
    duration: float,
    ffmpeg_bin: str,
    *,
    with_audio: bool,
) -> list[str]:
    """Один проход: 160p/2fps видео в stdout и silencedetect в stderr."""
    video_filter = (
        f"fps={ANALYZE_FPS:g},"
        f"scale={FRAME_WIDTH}:{FRAME_HEIGHT}:flags=bilinear,format=gray"
    )
    cmd: list[str] = [
        ffmpeg_bin,
        "-hide_banner",
        "-nostats",
        "-loglevel",
        "info",
        "-ss",
        f"{start:.3f}",
        "-t",
        f"{duration:.3f}",
        "-threads",
        "2",
        "-i",
        path,
    ]
    if with_audio:
        cmd.extend(
            [
                "-filter_complex",
                f"[0:v]{video_filter}[v];"
                "[0:a]silencedetect=noise=-40dB:d=0.5[a]",
                "-map",
                "[v]",
                "-f",
                "rawvideo",
                "-",
                "-map",
                "[a]",
                "-f",
                "null",
                "/dev/null",
            ]
        )
    else:
        cmd.extend(["-an", "-sn", "-vf", video_filter, "-f", "rawvideo", "-"])
    return cmd


def analyze_zone(
    path: str,
    start: float,
    duration: float,
    has_audio: bool = True,
    *,
    ffmpeg_bin: str = "ffmpeg",
) -> ZoneMetrics:
    """Покадровый анализ полосы в 160p/2fps + карта тишины за один проход."""
    if duration <= 0:
        return ZoneMetrics(ANALYZE_FPS, [], [], [], has_audio=has_audio, audio_known=has_audio)
    frame_size = FRAME_WIDTH * FRAME_HEIGHT
    attempts = [True, False] if has_audio else [False]
    result = None
    audio_known = False
    for with_audio in attempts:
        try:
            result = subprocess.run(
                _build_analyze_command(
                    path, start, duration, ffmpeg_bin, with_audio=with_audio
                ),
                capture_output=True,
                timeout=300,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise PreviewProcessError(f"ffmpeg analyze failed: {exc}") from exc
        if result.returncode == 0:
            audio_known = with_audio
            break
    if result is None or result.returncode != 0:
        raise PreviewProcessError(
            f"ffmpeg analyze exited {result.returncode if result else 'no result'}"
        )
    raw = result.stdout or b""
    brightness: list[float] = []
    motion: list[float] = []
    cuts: list[bool] = []
    previous: bytes | None = None
    for offset in range(0, len(raw) - frame_size + 1, frame_size):
        frame = raw[offset : offset + frame_size]
        brightness.append(sum(frame) / (255.0 * frame_size))
        if previous is None:
            motion.append(0.0)
            cuts.append(False)
        else:
            diff = sum(
                abs(a - b) for a, b in zip(previous, frame)
            ) / (255.0 * frame_size)
            motion.append(diff)
            cuts.append(diff > CUT_THRESHOLD)
        previous = frame
    silence = _parse_silence(result.stderr or "", duration) if audio_known else []
    return ZoneMetrics(
        fps=ANALYZE_FPS,
        brightness=brightness,
        motion=motion,
        cuts=cuts,
        has_audio=has_audio,
        audio_known=audio_known,
        silence=silence,
    )
