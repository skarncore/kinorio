import type { DownloadProfile } from "./types";

export const SOURCE_LABELS: Record<string, string> = {
  "web-dl": "WEB-DL",
  webrip: "WEBRip",
  hdtv: "HDTV",
  bdrip: "BDRip",
  remux: "Remux",
};

export const CODEC_LABELS: Record<string, string> = {
  h264: "H.264",
  h265: "H.265",
  av1: "AV1",
};

export const CHANNEL_LABELS: Record<string, string> = {
  "2.0": "2.0",
  "5.1": "5.1",
  "7.1": "7.1",
};

/** [min, max] ГБ на фильм ~2 ч, только видео. */
const BASE: Record<string, Record<string, [number, number]>> = {
  "720p": {
    webrip: [1.4, 2.6],
    "web-dl": [2.0, 4.0],
    hdtv: [2.0, 3.8],
    bdrip: [3.8, 6.5],
  },
  "1080p": {
    webrip: [2.5, 4.5],
    "web-dl": [4.0, 8.0],
    hdtv: [3.0, 6.0],
    bdrip: [8.0, 14.0],
    remux: [22, 35],
  },
  "4k": {
    "web-dl": [12, 25],
    remux: [50, 85],
    webrip: [8, 16],
    hdtv: [10, 20],
    bdrip: [18, 36],
  },
};

const CODEC_FACTOR: Record<string, number> = { h264: 1, h265: 0.7, av1: 0.65 };
const DISC_SOURCES = new Set(["remux"]);
const AUDIO: Record<string, [number, number]> = {
  "2.0": [0.1, 0.25],
  "5.1": [0.35, 1.4],
  "7.1": [2.5, 7],
};

export function sourcesFor(quality: string): string[] {
  return Object.keys(BASE[quality] ?? {});
}

export function presetProfile(
  quality: DownloadProfile["quality"],
  overrides: Partial<DownloadProfile> = {},
): DownloadProfile {
  return {
    quality,
    sources: sourcesFor(quality).slice(0, 2),
    codecs: quality === "4k" ? ["h265"] : ["h264", "h265"],
    channels: "5.1",
    channels_only: false,
    lossless: quality !== "720p",
    lossless_only: false,
    ...overrides,
  };
}

const round = (value: number) => Math.max(0.1, Math.round(value * 10) / 10);

export interface SizeEstimate {
  film: [number, number];
  episode: [number, number];
}

/**
 * Оценка размера по выбранным чекбоксам: худший и лучший вариант.
 * Одна русская дорожка, эпизод ~45 мин = 0.375 от фильма ~2 ч.
 */
export function estimateSize(profile: DownloadProfile): SizeEstimate | null {
  const table = BASE[profile.quality] ?? {};
  const rows = profile.sources
    .filter((source) => table[source])
    .map((source) => {
      const [min, max] = table[source];
      if (DISC_SOURCES.has(source)) return [min, max] as [number, number];
      const factor = Math.min(
        ...profile.codecs.map((codec) => CODEC_FACTOR[codec] ?? 1),
        1,
      );
      return [min * factor, max * factor] as [number, number];
    });
  if (!rows.length) return null;

  let min = Math.min(...rows.map(([value]) => value));
  let max = Math.max(...rows.map(([, value]) => value));
  if (profile.quality === "4k") max *= 1.15; // HDR/Dolby Vision

  const audio = AUDIO[profile.channels];
  min += audio[0];
  max += profile.lossless ? Math.max(audio[1], 4.5) : audio[1];

  return {
    film: [round(min), round(max)],
    episode: [round(min * 0.375), round(max * 0.375)],
  };
}

export function sizeLabel(range: [number, number]): string {
  if (range[1] >= 10) {
    return `${Math.round(range[0])}–${Math.round(range[1])} ГБ`;
  }
  return `${range[0].toFixed(1)}–${range[1].toFixed(1)} ГБ`;
}
