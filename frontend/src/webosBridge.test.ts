import { afterEach, describe, expect, it, vi } from "vitest";
import { installWebosBridge, WEBOS_FRAME_NAME } from "./webosBridge";

type MessageListener = (event: MessageEvent) => void;

interface FakeWindow {
  name: string;
  parent: unknown;
  location: { href: string; search?: string; assign: (url: string) => void };
  addEventListener: (type: string, listener: MessageListener) => void;
  CinePickNative?: {
    playJellyfin?: (id: string, title: string, fallback?: string | null) => boolean;
    openInside?: (url: string) => boolean;
    play?: unknown;
  };
}

const scope = globalThis as unknown as {
  window?: unknown;
  fetch?: typeof fetch;
};

function fakeWindow(options: { inFrame?: boolean; name?: string; search?: string } = {}) {
  const assigned: string[] = [];
  const posted: unknown[] = [];
  const listeners: MessageListener[] = [];
  const parent = { postMessage: (message: unknown) => posted.push(message) };
  const win: FakeWindow = {
    name: options.name ?? (options.inFrame === false ? "" : WEBOS_FRAME_NAME),
    parent: options.inFrame === false ? null : parent,
    location: {
      href: "http://cinepick.test/library" + (options.search ?? ""),
      search: options.search ?? "",
      assign: (url: string) => assigned.push(url),
    },
    addEventListener: (type: string, listener: MessageListener) => {
      if (type === "message") listeners.push(listener);
    },
  };
  if (options.inFrame === false) win.parent = win;
  scope.window = win;
  return {
    win,
    parent,
    assigned,
    posted,
    dispatchMessage: (data: unknown, source: unknown = parent) => {
      listeners.forEach((listener) =>
        listener({ source, data } as MessageEvent),
      );
    },
  };
}

afterEach(() => {
  delete scope.window;
  delete scope.fetch;
  vi.restoreAllMocks();
});

describe("webosBridge", () => {
  it("не ставит мост вне фрейма webOS", () => {
    const fake = fakeWindow({ inFrame: false });
    expect(installWebosBridge()).toBe(false);
    expect(fake.win.CinePickNative).toBeUndefined();
  });

  it("узнаёт webOS-фрейм по query ?webos=1, даже если window.name сброшен", () => {
    const fake = fakeWindow({ name: "", search: "?webos=1" });
    expect(installWebosBridge()).toBe(true);
    expect(fake.win.CinePickNative?.playJellyfin).toBeTypeOf("function");
  });

  it("ставит мост во фрейме webOS и открывает Jellyfin внутри фрейма", () => {
    const fake = fakeWindow();
    expect(installWebosBridge()).toBe(true);
    expect(fake.win.CinePickNative?.playJellyfin).toBeTypeOf("function");
    expect(fake.win.CinePickNative?.play).toBeUndefined();

    expect(
      fake.win.CinePickNative?.openInside?.("/jellyfin/web/index.html#/home"),
    ).toBe(true);
    expect(fake.assigned).toEqual([
      "http://cinepick.test/jellyfin/web/index.html#/home",
    ]);
    expect(fake.win.CinePickNative?.openInside?.("javascript:alert(1)")).toBe(
      false,
    );
  });

  it("запрашивает план и передаёт поток родителю, не роняя ошибки", async () => {
    const fake = fakeWindow();
    const calls: { url: string; init?: RequestInit }[] = [];
    scope.fetch = vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
      calls.push({ url: String(url), init });
      if (String(url).startsWith("/api/play/item-1")) {
        return {
          ok: true,
          json: async () => ({
            item_id: "item-1",
            title: "Фильм",
            url: "/api/play/item-1/stream",
            mime: "video/mp4",
            position_ms: 45000,
            duration_ms: 7000000,
            fallback_url: "/jellyfin/web/index.html#/details?id=1",
          }),
        } as Response;
      }
      return { ok: true, json: async () => ({ ok: true }) } as Response;
    }) as unknown as typeof fetch;

    installWebosBridge();
    expect(
      fake.win.CinePickNative?.playJellyfin?.("item-1", "Фильм", null),
    ).toBe(true);
    await new Promise((resolve) => setTimeout(resolve, 0));

    expect(calls[0]?.url).toBe("/api/play/item-1");
    expect(fake.posted[0]).toEqual({
      source: "cinepick-webos",
      type: "play",
      itemId: "item-1",
      title: "Фильм",
      url: "http://cinepick.test/api/play/item-1/stream",
      mime: "video/mp4",
      startMs: 45000,
      durationMs: 7000000,
      fallbackUrl: "http://cinepick.test/jellyfin/web/index.html#/details?id=1",
    });

    fake.dispatchMessage({
      source: "cinepick-webos-host",
      type: "progress",
      itemId: "item-1",
      positionMs: 46000,
      played: false,
    });
    await new Promise((resolve) => setTimeout(resolve, 0));
    const progressCall = calls.find((call) => call.url === "/api/play/progress");
    expect(progressCall).toBeTruthy();
    expect(JSON.parse(String(progressCall?.init?.body))).toEqual({
      item_id: "item-1",
      position_ms: 46000,
      played: false,
    });
  });

  it("не принимает сообщения прогресса не от родителя", async () => {
    const fake = fakeWindow();
    scope.fetch = vi.fn(async () => ({ ok: true }) as Response) as unknown as typeof fetch;
    installWebosBridge();
    fake.dispatchMessage(
      {
        source: "cinepick-webos-host",
        type: "progress",
        itemId: "item-1",
        positionMs: 1000,
        played: false,
      },
      { postMessage: () => undefined },
    );
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(scope.fetch).not.toHaveBeenCalled();
  });
});
