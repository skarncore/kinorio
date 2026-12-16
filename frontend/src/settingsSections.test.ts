import { describe, expect, it } from "vitest";
import {
  DEFAULT_SETTINGS_SECTION,
  SETTINGS_SECTIONS,
  sectionFromHash,
} from "./settingsSections";

describe("settings sections", () => {
  it("открывает раздел из hash", () => {
    expect(sectionFromHash("#downloads")).toBe("downloads");
    expect(sectionFromHash("#diagnostics")).toBe("diagnostics");
    expect(sectionFromHash("#about")).toBe("about");
    expect(sectionFromHash("#previews")).toBe("previews");
    expect(sectionFromHash("#overview")).toBe("overview");
  });

  it("игнорирует hash без решётки и лишние символы", () => {
    expect(sectionFromHash("iptv")).toBe("iptv");
    expect(sectionFromHash("#library?x=1")).toBe(DEFAULT_SETTINGS_SECTION);
  });

  it("падает на дефолтный раздел при неизвестном значении", () => {
    expect(sectionFromHash("#unknown")).toBe(DEFAULT_SETTINGS_SECTION);
    expect(sectionFromHash("")).toBe(DEFAULT_SETTINGS_SECTION);
  });

  it("содержит уникальные id разделов", () => {
    const ids = SETTINGS_SECTIONS.map((item) => item.id);
    expect(new Set(ids).size).toBe(ids.length);
  });
});
