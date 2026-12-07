import { describe, expect, it } from "vitest";
import {
  absoluteStreamUrl,
  nativeItemPlaybackAvailable,
  nativeMimeFor,
  nativePlaybackAvailable,
  playJellyfinItem,
  playNative,
  playOrOpenJellyfin,
} from "./nativePlayer";

describe("nativePlayer", () => {
  it("выбирает MIME по формату потока", () => {
    expect(nativeMimeFor(false)).toBe("application/x-mpegURL");
    expect(nativeMimeFor(true)).toBe("application/dash+xml");
  });

  it("оставляет абсолютный адрес как есть", () => {
    expect(absoluteStreamUrl("https://cdn.example/a.m3u8")).toBe(
      "https://cdn.example/a.m3u8",
    );
  });

  it("разворачивает прокси-путь относительно сервера", () => {
    expect(
      absoluteStreamUrl("/api/iptv/hls?url=https%3A%2F%2Fcdn", "http://cinepick.home.arpa/"),
    ).toBe("http://cinepick.home.arpa/api/iptv/hls?url=https%3A%2F%2Fcdn");
  });

  it("без моста ничего не запускает", () => {
    expect(nativePlaybackAvailable()).toBe(false);
    expect(
      playNative({ url: "http://x/a.m3u8", mime: nativeMimeFor(false), title: "x", startMs: 0 }),
    ).toBe(false);
  });

  it("без playItem не открывает фильм Jellyfin", () => {
    expect(nativeItemPlaybackAvailable()).toBe(false);
    expect(playJellyfinItem({ itemId: "jf-1", title: "Фильм" })).toBe(false);
    // и не пытается ничего открыть, если запасной ссылки нет
    playOrOpenJellyfin("jf-1", "Фильм", null);
  });
});
