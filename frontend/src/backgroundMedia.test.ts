import { describe, expect, it, vi } from "vitest";
import {
  backgroundMediaPaused,
  setBackgroundMediaPaused,
  subscribeBackgroundMedia,
} from "./backgroundMedia";

describe("backgroundMedia", () => {
  it("сообщает подписчикам о паузе и возобновлении", () => {
    setBackgroundMediaPaused(false);
    const listener = vi.fn();
    const unsubscribe = subscribeBackgroundMedia(listener);

    setBackgroundMediaPaused(true);
    expect(backgroundMediaPaused()).toBe(true);
    expect(listener).toHaveBeenLastCalledWith(true);

    // повторный вызов с тем же значением не дёргает подписчиков
    setBackgroundMediaPaused(true);
    expect(listener).toHaveBeenCalledTimes(1);

    setBackgroundMediaPaused(false);
    expect(listener).toHaveBeenLastCalledWith(false);
    expect(listener).toHaveBeenCalledTimes(2);

    unsubscribe();
    setBackgroundMediaPaused(true);
    expect(listener).toHaveBeenCalledTimes(2);
    setBackgroundMediaPaused(false);
  });
});
