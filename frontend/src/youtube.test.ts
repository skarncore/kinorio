import { afterEach, describe, expect, it, vi } from "vitest";
import { loadYouTube } from "./youtube";

/**
 * jsdom в проекте нет, поэтому подменяем только то, что нужно загрузчику:
 * window.YT, document.createElement и document.head.appendChild.
 */
function stubDom() {
  const scripts: Array<Record<string, unknown>> = [];
  const fakeWindow: Record<string, unknown> = {
    setTimeout: (fn: () => void, ms: number) => setTimeout(fn, ms),
    clearTimeout: (id: number) => clearTimeout(id),
  };
  const fakeDocument = {
    createElement: () => {
      const script: Record<string, unknown> = {
        remove: () => undefined,
      };
      scripts.push(script);
      return script;
    },
    head: { appendChild: (node: unknown) => node },
  };
  vi.stubGlobal("window", fakeWindow);
  vi.stubGlobal("document", fakeDocument);
  return { fakeWindow, scripts };
}

describe("loadYouTube", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("не кэширует отказ: после ошибки грузит заново", async () => {
    const { scripts } = stubDom();

    const first = loadYouTube();
    expect(scripts).toHaveLength(1);
    (scripts[0].onerror as () => void)();
    await expect(first).rejects.toThrow();

    // один таймаут не должен навсегда отключать трейлеры
    const second = loadYouTube();
    expect(scripts).toHaveLength(2);
    (scripts[1].onerror as () => void)();
    await expect(second).rejects.toThrow();
  });

  it("успешная загрузка кэшируется", async () => {
    const { fakeWindow, scripts } = stubDom();
    const first = loadYouTube();
    expect(scripts).toHaveLength(1);
    const yt = { Player: function Player() {} };
    fakeWindow.YT = yt;
    (fakeWindow.onYouTubeIframeAPIReady as () => void)();
    await expect(first).resolves.toBe(yt);

    // второй вызов уже не создаёт новый script
    await expect(loadYouTube()).resolves.toBe(yt);
    expect(scripts).toHaveLength(1);
  });
});
