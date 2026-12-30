"""Нарезка и склейка превью-клипа через ffmpeg (D-108).

Формат: MP4 faststart, H.264 High 8-bit yuv420p, до 1080p без апскейла,
без аудиодорожки. Все куски кодируются одним проходом filter_complex и
склеиваются в один файл; результат пишется во временный файл и атомарно
подменяет готовый.
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path
from typing import Any

from .preview_select import PreviewProcessError, SelectedSegment

SCALE_FILTER = (
    "scale=w='min(1920,iw)':h='min(1080,ih)':"
    "force_original_aspect_ratio=decrease,"
    "scale=trunc(iw/2)*2:trunc(ih/2)*2,"
    "fps=30,setsar=1,format=yuv420p"
)
_CROP_RE = re.compile(r"crop=(\d+):(\d+):(\d+):(\d+)")


def parse_cropdetect(stderr: str) -> tuple[int, int, int, int] | None:
    """Самый частый crop=w:h:x:y из вывода ffmpeg cropdetect."""
    counts: dict[tuple[int, int, int, int], int] = {}
    for match in _CROP_RE.finditer(stderr or ""):
        width, height, x, y = (int(value) for value in match.groups())
        if width < 64 or height < 64:
            continue
        key = (width, height, x, y)
        counts[key] = counts.get(key, 0) + 1
    if not counts:
        return None
    return max(counts.items(), key=lambda item: (item[1], item[0][0] * item[0][1]))[0]


def _source_size(
    path: str, ffprobe_bin: str = "ffprobe"
) -> tuple[int, int] | None:
    try:
        result = subprocess.run(
            [
                ffprobe_bin,
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_entries",
                "stream=width,height",
                "-of",
                "csv=p=0",
                path,
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0:
        return None
    text = (result.stdout or "").strip().splitlines()
    if not text:
        return None
    parts = text[0].strip().split(",")
    if len(parts) < 2:
        return None
    try:
        return int(parts[0]), int(parts[1])
    except ValueError:
        return None


def _valid_bar_crop(
    crop: tuple[int, int, int, int], src_w: int, src_h: int
) -> bool:
    """Похоже ли на настоящие полосы: прямоугольник по центру кадра."""
    width, height, x, y = crop
    if width < src_w * 0.6 or height < src_h * 0.6:
        return False
    if width >= src_w - 2 and height >= src_h - 2:
        return False
    if x < 0 or y < 0 or x + width > src_w or y + height > src_h:
        return False
    tol_x = max(4, int(src_w * 0.01))
    tol_y = max(4, int(src_h * 0.01))
    return (
        abs(x - (src_w - x - width)) <= tol_x
        and abs(y - (src_h - y - height)) <= tol_y
    )


def detect_content_crop(
    path: str,
    times: float | list[float],
    *,
    ffmpeg_bin: str = "ffmpeg",
    ffprobe_bin: str = "ffprobe",
    threads: int = 2,
) -> tuple[int, int, int, int] | None:
    """Найти чёрные полосы letterbox (2.39:1 в кадре 16:9) и вернуть crop.

    Иначе эти полосы попадают в клип и на странице тайтла видны резкими
    горизонтальными линиями сверху и снизу превью. Замеряем несколько
    моментов: тёмный кадр не должен обрезать картинку, а смена пропорций
    (IMAX-сцены) — оставлять полосы в других кусках.
    """
    size = _source_size(path, ffprobe_bin)
    if size is None:
        return None
    src_w, src_h = size
    if src_w <= 0 or src_h <= 0:
        return None
    sample_times = [times] if isinstance(times, (int, float)) else list(times)
    thread_cap = max(1, int(threads))
    crops: list[tuple[int, int, int, int]] = []
    for at in sample_times[:4]:
        try:
            result = subprocess.run(
                [
                    ffmpeg_bin,
                    "-hide_banner",
                    "-nostats",
                    "-ss",
                    f"{max(0.0, float(at)):.3f}",
                    "-threads",
                    str(thread_cap),
                    "-i",
                    path,
                    "-frames:v",
                    "12",
                    "-an",
                    "-sn",
                    "-vf",
                    "cropdetect=24:2:0",
                    "-f",
                    "null",
                    "-",
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=60,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            continue
        crop = parse_cropdetect(result.stderr or "")
        if crop is not None and _valid_bar_crop(crop, src_w, src_h):
            crops.append(crop)
    if not crops:
        return None
    # Самый «узкий» валидный кадр: убирает полосы во всех кусках, даже
    # если часть сцен расширена (IMAX) и полосы там тоньше.
    return min(crops, key=lambda item: item[0] * item[1])


def build_command(
    segments: list[SelectedSegment],
    sources: list[dict[str, Any]],
    output_path: Path,
    *,
    crf: int = 21,
    preset: str = "medium",
    ffmpeg_bin: str = "ffmpeg",
    threads: int = 2,
    crops: dict[int, tuple[int, int, int, int]] | None = None,
) -> list[str]:
    thread_cap = max(1, int(threads))
    cmd: list[str] = [
        ffmpeg_bin,
        "-hide_banner",
        "-v",
        "error",
        "-nostdin",
        "-y",
        "-filter_threads",
        str(thread_cap),
        "-filter_complex_threads",
        str(thread_cap),
    ]
    chains: list[str] = []
    for index, segment in enumerate(segments):
        path = str(sources[segment.source_index].get("local_path") or "")
        if not path:
            raise PreviewProcessError("segment has no source path")
        cmd.extend(
            [
                "-ss",
                f"{segment.start:.3f}",
                "-t",
                f"{segment.duration:.3f}",
                "-threads",
                str(thread_cap),
                "-i",
                path,
            ]
        )
        crop = (crops or {}).get(index)
        crop_filter = (
            f"crop={crop[0]}:{crop[1]}:{crop[2]}:{crop[3]},"
            if crop
            else ""
        )
        chains.append(f"[{index}:v]{crop_filter}{SCALE_FILTER}[v{index}]")
    if len(segments) == 1:
        chains.append("[v0]null[out]")
    else:
        joined = "".join(f"[v{index}]" for index in range(len(segments)))
        chains.append(f"{joined}concat=n={len(segments)}:v=1:a=0[out]")
    cmd.extend(
        [
            "-filter_complex",
            ";".join(chains),
            "-map",
            "[out]",
            # Не тащить в клип главы/метаданные/лишние дорожки исходника:
            # MP4-муксер писал главы как bin_data с полной длительностью
            # фильма, и Safari из-за неё останавливался на конце клипа.
            "-map_metadata",
            "-1",
            "-map_chapters",
            "-1",
            "-sn",
            "-dn",
            "-an",
            "-c:v",
            "libx264",
            "-preset",
            str(preset),
            "-crf",
            str(int(crf)),
            "-profile:v",
            "high",
            "-pix_fmt",
            "yuv420p",
            "-threads",
            str(thread_cap),
            "-movflags",
            "+faststart",
            str(output_path),
        ]
    )
    return cmd


def render_preview(
    segments: list[SelectedSegment],
    sources: list[dict[str, Any]],
    output_path: Path,
    *,
    crf: int = 21,
    preset: str = "medium",
    ffmpeg_bin: str = "ffmpeg",
    threads: int = 2,
    timeout: int = 1800,
) -> float:
    """Сделать клип и вернуть его длительность в секундах."""
    if not segments:
        raise PreviewProcessError("no segments to render")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = output_path.with_name(
        f"{output_path.stem}.tmp{output_path.suffix or '.mp4'}"
    )
    # временный файл должен иметь .mp4-суффикс, чтобы ffmpeg понял контейнер
    if temp_path.suffix.lower() != ".mp4":
        temp_path = output_path.with_name(output_path.name + ".tmp.mp4")
    # Ключ crops — индекс куска в segments (его и ждёт build_command), а не
    # индекс источника: у фильма источник один, кусков до восьми, и без
    # crop у 1..7 concat падал с «Input link parameters do not match»
    # (разные размеры кадров) и превью не собиралось.
    crops: dict[int, tuple[int, int, int, int]] = {}
    for index, source in enumerate(sources):
        used = [
            (position, segment)
            for position, segment in enumerate(segments)
            if segment.source_index == index
        ]
        path = str(source.get("local_path") or "")
        if not used or not path:
            continue
        times = [
            segment.start + min(2.0, segment.duration / 2)
            for _, segment in used
        ]
        if len(times) > 4:
            step = (len(times) - 1) / 3
            times = [times[round(pos * step)] for pos in range(4)]
        crop = detect_content_crop(
            path,
            times,
            ffmpeg_bin=ffmpeg_bin,
            threads=threads,
        )
        if crop:
            for position, _ in used:
                crops[position] = crop
    cmd = build_command(
        segments,
        sources,
        temp_path,
        crf=crf,
        preset=preset,
        ffmpeg_bin=ffmpeg_bin,
        threads=threads,
        crops=crops,
    )
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        try:
            temp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise PreviewProcessError(f"ffmpeg render failed: {exc}") from exc
    if result.returncode != 0:
        try:
            temp_path.unlink(missing_ok=True)
        except OSError:
            pass
        tail = (result.stderr or "").strip()[-400:]
        raise PreviewProcessError(
            f"ffmpeg render exited {result.returncode}: {tail}"
        )
    if not temp_path.is_file() or temp_path.stat().st_size <= 0:
        try:
            temp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise PreviewProcessError("ffmpeg produced empty preview")
    os.replace(temp_path, output_path)
    return round(sum(segment.duration for segment in segments), 3)
