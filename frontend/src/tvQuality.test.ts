import { describe, expect, it } from "vitest";
import {
  hostOf,
  permissionBadge,
  permissionLabel,
  qualityLabel,
  sortStreams,
} from "./tvQuality";
import type { IptvStream } from "./types";

function stream(overrides: Partial<IptvStream>): IptvStream {
  return {
    stream_id: "s1",
    url: "https://example.invalid/a.m3u8",
    stream_type: "hls",
    source_name: "Free-TV",
    source_type: "free-tv",
    is_official: false,
    permission: "public_catalog",
    source_page: null,
    reserve: false,
    priority: 3,
    resolution: null,
    height: null,
    bitrate: null,
    availability: "unknown",
    last_checked: null,
    ...overrides,
  };
}

describe("qualityLabel", () => {
  it("переводит разрешение из манифеста в метку", () => {
    expect(qualityLabel("4K")).toBe("4K");
    expect(qualityLabel("1080p")).toBe("Full HD");
    expect(qualityLabel("720p")).toBe("HD");
    expect(qualityLabel("SD")).toBe("SD");
  });

  it("не выдумывает качество", () => {
    expect(qualityLabel(null)).toBe("Качество неизвестно");
  });
});

describe("sortStreams", () => {
  it("ставит онлайн и лучшее разрешение первыми", () => {
    const sorted = sortStreams([
      stream({ stream_id: "sd", url: "a", resolution: "SD", availability: "online" }),
      stream({ stream_id: "hq", url: "b", resolution: "1080p", availability: "online", priority: 4 }),
      stream({ stream_id: "off", url: "c", resolution: "4K", availability: "offline" }),
    ]);
    expect(sorted.map((item) => item.stream_id)).toEqual(["hq", "sd", "off"]);
  });

  it("ставит резерв каталога после обычных потоков", () => {
    const sorted = sortStreams([
      stream({ stream_id: "reserve", url: "a", resolution: "1080p", reserve: true, priority: 5 }),
      stream({ stream_id: "main", url: "b", resolution: "SD", priority: 4 }),
    ]);
    expect(sorted.map((item) => item.stream_id)).toEqual(["main", "reserve"]);
  });

  it("при равном качестве выбирает более приоритетный источник", () => {
    const sorted = sortStreams([
      stream({ stream_id: "catalog", url: "a", resolution: "720p", priority: 4 }),
      stream({ stream_id: "official", url: "b", resolution: "720p", priority: 1 }),
    ]);
    expect(sorted[0].stream_id).toBe("official");
  });
});

describe("hostOf", () => {
  it("выделяет хост, чтобы отличать варианты одного CDN", () => {
    expect(hostOf("https://cdn.ntv.ru/ntv1/playlist.m3u8")).toBe("cdn.ntv.ru");
    expect(hostOf("http://31.148.5.241/kanal_4/index.m3u8")).toBe("31.148.5.241");
    expect(hostOf("not a url")).toBe("");
  });
});

describe("permissionBadge", () => {
  it("подписывает официальный поток и веб-плеер вещателя", () => {
    expect(permissionLabel("official_public")).toBe("официальный");
    expect(permissionLabel("official_web_player")).toBe("веб-плеер");
    expect(permissionLabel("user_playlist")).toBe("плейлист");
    expect(permissionLabel("public_catalog")).toBe("каталог");
  });

  it("в карточке канала не дублирует рядовой каталог", () => {
    expect(permissionBadge("public_catalog")).toBe("");
    expect(permissionBadge(null)).toBe("");
    expect(permissionBadge("official_web_player")).toBe("веб-плеер");
  });
});
