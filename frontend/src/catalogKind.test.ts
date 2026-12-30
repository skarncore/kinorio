import { describe, expect, it } from "vitest";
import { catalogKindFrom, CATALOG_KINDS } from "./catalogKind";

describe("catalogKindFrom", () => {
  it("по умолчанию открывает фильмы", () => {
    expect(catalogKindFrom(null)).toBe("movies");
    expect(catalogKindFrom("")).toBe("movies");
    expect(catalogKindFrom("unknown")).toBe("movies");
  });

  it("понимает все категории каталога", () => {
    expect(CATALOG_KINDS.map((item) => item.id)).toEqual([
      "movies",
      "series",
      "cartoons",
      "anime",
    ]);
    for (const item of CATALOG_KINDS) {
      expect(catalogKindFrom(item.id)).toBe(item.id);
    }
  });
});
