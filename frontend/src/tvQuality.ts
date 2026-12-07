import type { IptvStream } from "./types";

const LABELS: Record<string, string> = {
  "4K": "4K",
  "1080p": "Full HD",
  "720p": "HD",
  SD: "SD",
};

const RANK: Record<string, number> = { "4K": 4, "1080p": 3, "720p": 2, SD: 1 };

/** Реальное качество из манифеста → человекочитаемая метка. */
export function qualityLabel(value: string | null | undefined): string {
  if (!value) return "Качество неизвестно";
  return LABELS[value] ?? value;
}

function rank(value: string | null | undefined): number {
  return RANK[value || ""] ?? 0;
}

/** Лучший доступный поток: разрешение, затем приоритет источника. */
export function sortStreams(streams: IptvStream[]): IptvStream[] {
  return [...streams].sort((left, right) => {
    const online = Number(right.availability === "online") - Number(left.availability === "online");
    if (online) return online;
    // резерв каталога — только когда обычные потоки не сработали
    const reserve = Number(!!left.reserve) - Number(!!right.reserve);
    if (reserve) return reserve;
    const quality = rank(right.resolution) - rank(left.resolution);
    if (quality) return quality;
    return left.priority - right.priority;
  });
}

/** Хост потока — чтобы отличать варианты одного CDN в списке источников. */
export function hostOf(url: string): string {
  if (url.startsWith("1tv://")) return "1tv.ru";
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return "";
  }
}

const PERMISSIONS: Record<string, string> = {
  official_public: "официальный",
  official_web_player: "веб-плеер",
  licensed_partner: "партнёр",
  public_catalog: "каталог",
  user_playlist: "плейлист",
  subscription: "по подписке",
  drm: "DRM",
  unverified: "не проверен",
  unavailable: "недоступен",
};

/** Статус источника: официальный поток, веб-плеер вещателя или каталог. */
export function permissionLabel(value: string | null | undefined): string {
  if (!value) return "";
  return PERMISSIONS[value] ?? value;
}

/** В карточке подпись нужна только там, где источник не рядовой каталог. */
export function permissionBadge(value: string | null | undefined): string {
  if (!value || value === "public_catalog") return "";
  return permissionLabel(value);
}
