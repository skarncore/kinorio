import { describe, expect, it } from "vitest";
import { subscribePlayerReturn } from "./playerReturn";

describe("playerReturn", () => {
  it("обновляет страницу при возврате из плеера и вкладки", () => {
    const calls: string[] = [];
    const win = new EventTarget();
    const doc = new EventTarget();
    Object.defineProperty(doc, "hidden", { value: false, configurable: true });
    const scope = globalThis as unknown as {
      window?: unknown;
      document?: unknown;
    };
    scope.window = win;
    scope.document = doc;
    try {
      const unsubscribe = subscribePlayerReturn(() => calls.push("refresh"));
      win.dispatchEvent(new Event("cinepick:player-closed"));
      win.dispatchEvent(new Event("focus"));
      doc.dispatchEvent(new Event("visibilitychange"));

      const restored = new Event("pageshow");
      Object.defineProperty(restored, "persisted", { value: true });
      win.dispatchEvent(restored);

      expect(calls).toHaveLength(4);

      unsubscribe();
      win.dispatchEvent(new Event("focus"));
      expect(calls).toHaveLength(4);
    } finally {
      delete scope.window;
      delete scope.document;
    }
  });

  it("не обновляет страницу, пока вкладка скрыта", () => {
    const calls: string[] = [];
    const win = new EventTarget();
    const doc = new EventTarget();
    Object.defineProperty(doc, "hidden", { value: true, configurable: true });
    const scope = globalThis as unknown as {
      window?: unknown;
      document?: unknown;
    };
    scope.window = win;
    scope.document = doc;
    try {
      const unsubscribe = subscribePlayerReturn(() => calls.push("refresh"));
      doc.dispatchEvent(new Event("visibilitychange"));
      expect(calls).toEqual([]);
      unsubscribe();
    } finally {
      delete scope.window;
      delete scope.document;
    }
  });
});
