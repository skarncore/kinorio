import { describe, expect, it } from "vitest";
import {
  absoluteStreamUrl,
  nativeItemPlaybackAvailable,
  nativeMimeFor,
  nativePlaybackAvailable,
  openInsideApp,
  openJellyfinCard,
  playJellyfinItem,
  playJellyfinStereoItem,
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
    expect(playJellyfinStereoItem("jf-1")).toBe(false);
    // и не пытается ничего открыть, если запасной ссылки нет
    playOrOpenJellyfin("jf-1", "Фильм", null);
  });

  it("стерео PCM открывает схему с pcm=1", () => {
    let href = "";
    const scope = globalThis as unknown as {
      window?: {
        location: {
          get href(): string;
          set href(value: string);
        };
        CinePickNative?: { playJellyfin?: (...args: unknown[]) => boolean };
      };
    };
    scope.window = {
      location: {
        get href() {
          return href;
        },
        set href(value: string) {
          href = value;
        },
      },
      CinePickNative: { playJellyfin: () => true },
    };
    try {
      expect(playJellyfinStereoItem("jf-1")).toBe(true);
      expect(href).toBe("cinepick://play/jf-1?pcm=1");
    } finally {
      delete scope.window;
    }
  });
});

describe("openInsideApp / openJellyfinCard", () => {
  it("без моста не открывает страницу внутри приложения", () => {
    expect(openInsideApp("/jellyfin/web/index.html")).toBe(false);
    expect(() => openJellyfinCard("/jellyfin/web/index.html")).not.toThrow();
  });

  it("относительный путь Jellyfin превращается в абсолютный", () => {
    const calls: string[] = [];
    const scope = globalThis as unknown as {
      window?: {
        location: { origin: string; assign: (url: string) => void };
        CinePickNative?: { openInside?: (url: string) => boolean };
      };
    };
    scope.window = {
      location: { origin: "http://app.test", assign: (url: string) => calls.push(url) },
      CinePickNative: {
        openInside: (url: string) => {
          calls.push(url);
          return true;
        },
      },
    };
    try {
      openJellyfinCard("/jellyfin/web/index.html#/details?id=1");
      expect(calls).toEqual([
        "http://app.test/jellyfin/web/index.html#/details?id=1",
      ]);
    } finally {
      delete scope.window;
    }
  });

  it("без моста идёт в ту же вкладку абсолютным адресом", () => {
    const assigned: string[] = [];
    const scope = globalThis as unknown as {
      window?: { location: { origin: string; assign: (url: string) => void } };
    };
    scope.window = {
      location: { origin: "http://app.test", assign: (url: string) => assigned.push(url) },
    };
    try {
      openJellyfinCard("/jellyfin/web/index.html#/details?id=2");
      expect(assigned).toEqual([
        "http://app.test/jellyfin/web/index.html#/details?id=2",
      ]);
    } finally {
      delete scope.window;
    }
  });
});
