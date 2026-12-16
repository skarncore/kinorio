import { describe, expect, it } from "vitest";

import { trendBadge } from "./trendBadge";

describe("trendBadge", () => {
  it("показывает RU, когда озвучка подтверждена", () => {
    expect(
      trendBadge({ audio_verified: true, source_found: true, release_state: "ok" }),
    ).toEqual({ text: "RU", tone: "ok" });
  });

  it("показывает «источник есть», если релиз найден без русской дорожки", () => {
    expect(
      trendBadge({ audio_verified: false, source_found: true, release_state: "ok" }),
    ).toEqual({ text: "источник есть", tone: "warn" });
  });

  it("показывает «источник есть» и для неподходящего релиза", () => {
    expect(
      trendBadge({
        audio_verified: false,
        source_found: true,
        release_state: "no_release",
      }),
    ).toEqual({ text: "источник есть", tone: "warn" });
  });

  it("показывает «нет релиза», если проверка ничего не нашла", () => {
    expect(
      trendBadge({
        audio_verified: false,
        source_found: false,
        release_state: "no_release",
      }),
    ).toEqual({ text: "нет релиза", tone: "muted" });
  });

  it("показывает «озвучка не проверена», если проверки не было", () => {
    expect(
      trendBadge({ audio_verified: false, source_found: false, release_state: null }),
    ).toEqual({ text: "озвучка не проверена", tone: "warn" });
    expect(
      trendBadge({
        audio_verified: false,
        source_found: false,
        release_state: "unavailable",
      }),
    ).toEqual({ text: "озвучка не проверена", tone: "warn" });
  });

  it("молчит, если состояние неизвестно", () => {
    expect(
      trendBadge({ audio_verified: null, source_found: false, release_state: null }),
    ).toBeNull();
  });
});
