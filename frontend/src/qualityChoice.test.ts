import { describe, expect, it } from "vitest";
import { isQualityUpgrade, libraryQualityChoice } from "./requests";

describe("выбор качества относительно скачанного", () => {
  it("1080p в медиатеке: 4K — апгрейд, 1080p — нет", () => {
    expect(isQualityUpgrade("4k", "1080p")).toBe(true);
    expect(isQualityUpgrade("1080p", "1080p")).toBe(false);
  });

  it("4K в медиатеке не даёт даунгрейд", () => {
    expect(isQualityUpgrade("1080p", "4K")).toBe(false);
    expect(isQualityUpgrade("4k", "4K HDR")).toBe(false);
  });

  it("720p и ниже считаются ниже 1080p", () => {
    expect(isQualityUpgrade("1080p", "720p")).toBe(true);
    expect(isQualityUpgrade("720p", "720p")).toBe(false);
    expect(isQualityUpgrade("1080p", "576p")).toBe(true);
  });

  it("неизвестное качество не включает апгрейд", () => {
    expect(isQualityUpgrade("4k", null)).toBe(false);
    expect(isQualityUpgrade("4k", "неизвестно")).toBe(false);
  });

  it("выбранным показываем то, что уже скачано", () => {
    expect(libraryQualityChoice("4K HDR")).toBe("4k");
    expect(libraryQualityChoice("1080p")).toBe("1080p");
    expect(libraryQualityChoice("720p")).toBe("720p");
    expect(libraryQualityChoice(null)).toBeNull();
  });
});
