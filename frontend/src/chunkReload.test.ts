import { describe, expect, it } from "vitest";
import { installChunkReload } from "./chunkReload";

describe("chunkReload", () => {
  it("перезагружает страницу при ошибке загрузки чанка один раз", () => {
    const reloads: number[] = [];
    const storage = new Map<string, string>();
    const win = new EventTarget() as EventTarget & {
      sessionStorage: Pick<Storage, "getItem" | "setItem">;
      location: { reload: () => void };
    };
    win.sessionStorage = {
      getItem: (key) => storage.get(key) ?? null,
      setItem: (key, value) => {
        storage.set(key, value);
      },
    };
    win.location = { reload: () => reloads.push(Date.now()) };

    const scope = globalThis as unknown as { window?: unknown };
    scope.window = win;
    try {
      installChunkReload();
      const first = new Event("vite:preloadError", { cancelable: true });
      win.dispatchEvent(first);
      expect(first.defaultPrevented).toBe(true);
      expect(reloads).toHaveLength(1);

      // повторное событие сразу после перезагрузки не зацикливает её
      const second = new Event("vite:preloadError", { cancelable: true });
      win.dispatchEvent(second);
      expect(reloads).toHaveLength(1);
    } finally {
      delete scope.window;
    }
  });
});
