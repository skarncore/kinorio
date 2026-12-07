import { describe, expect, it } from "vitest";
import { ageLabel, formatPersonDate, yearsLabel } from "./person";

describe("person age", () => {
  it("formats TMDb dates in Russian", () => {
    expect(formatPersonDate("1996-06-01")).toBe("1 июня 1996");
    expect(formatPersonDate("1941")).toBe("1941");
    expect(formatPersonDate(null)).toBe("");
  });

  it("declines years", () => {
    expect(yearsLabel(1)).toBe("1 год");
    expect(yearsLabel(2)).toBe("2 года");
    expect(yearsLabel(5)).toBe("5 лет");
    expect(yearsLabel(11)).toBe("11 лет");
    expect(yearsLabel(21)).toBe("21 год");
    expect(yearsLabel(22)).toBe("22 года");
    expect(yearsLabel(25)).toBe("25 лет");
    expect(yearsLabel(58)).toBe("58 лет");
  });

  it("counts full years for a living person", () => {
    const now = new Date(2026, 11, 6);
    expect(ageLabel("1996-06-01", null, now)).toBe("30 лет");
    expect(ageLabel("1996-12-31", null, now)).toBe("29 лет");
  });

  it("counts age at death", () => {
    expect(ageLabel("1941-01-05", "2000-01-01")).toBe("умер в 58 лет");
  });

  it("does not invent age for partial dates", () => {
    expect(ageLabel("1941", null)).toBe("");
    expect(ageLabel(null, null)).toBe("");
  });
});
