import { describe, expect, it } from "vitest";
import {
  absoluteStreamUrl,
  nativeItemPlaybackAvailable,
  nativeMimeFor,
  nativePlaybackAvailable,
  openInsideApp,
  openJellyfinCard,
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
      absoluteStreamUrl("/api/iptv/hls?url=https%3A%2F%2Fcdn", "http://example.com/"),
    ).toBe("http://example.com/api/iptv/hls?url=https%3A%2F%2Fcdn");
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

describe("openInsideApp / openJellyfinCard", () => {
  it("без моста не открывает страницу внутри приложения", () => {
    expect(openInsideApp("http://jellyfin/web/index.html")).toBe(false);
    expect(() => openJellyfinCard("http://jellyfin/web/index.html")).not.toThrow();
  });

  it("с мостом открывает карточку в WebView, а не в браузере", () => {
    const calls: string[] = [];
    const scope = globalThis as unknown as {
      window?: { CinePickNative?: { openInside?: (url: string) => boolean } };
    };
    scope.window = {
      CinePickNative: {
        openInside: (url: string) => {
          calls.push(url);
          return true;
        },
      },
    };
    try {
      openJellyfinCard("http://jellyfin/web/index.html#/details?id=1");
      expect(calls).toEqual(["http://jellyfin/web/index.html#/details?id=1"]);
    } finally {
      delete scope.window;
    }
  });
});
