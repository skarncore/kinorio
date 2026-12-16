import { describe, expect, it } from "vitest";
import { ApiError } from "./api";
import { tvdbConfirmation } from "./tvdbConfirmation";

describe("разбор ответа о подтверждении TVDB", () => {
  it("достаёт кандидатов из detail 422", () => {
    const err = new ApiError("сообщение", 422, {
      code: "tvdb_confirmation_required",
      message: "Выберите вариант",
      candidates: [
        { tvdb_id: 438604, title: "Sealook", year: 2022, tmdb_id: 219266 },
        { tvdb_id: 0, title: "битый", year: null, tmdb_id: null },
      ],
    });
    const detail = tvdbConfirmation(err);
    expect(detail?.message).toBe("Выберите вариант");
    expect(detail?.candidates).toEqual([
      { tvdb_id: 438604, title: "Sealook", year: 2022, tmdb_id: 219266 },
    ]);
  });

  it("пустой список кандидатов — валидный ответ", () => {
    const err = new ApiError("сообщение", 422, {
      code: "tvdb_confirmation_required",
      message: "Не найдено",
      candidates: [],
    });
    expect(tvdbConfirmation(err)?.candidates).toEqual([]);
  });

  it("игнорирует другие ошибки", () => {
    expect(tvdbConfirmation(new ApiError("upstream", 502, "upstream"))).toBeNull();
    expect(tvdbConfirmation(new ApiError("x", 422, "строка"))).toBeNull();
    expect(tvdbConfirmation(new Error("network"))).toBeNull();
  });
});
