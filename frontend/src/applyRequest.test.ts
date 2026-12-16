import { describe, expect, it } from "vitest";
import { applyRequest } from "./requests";
import type { Card, RequestOut } from "./types";

function card(overrides: Partial<Card> = {}): Card {
  return {
    jellyfin_url: null,
    status: "requestable",
    action: "request",
    ...overrides,
  } as unknown as Card;
}

function request(status: string): RequestOut {
  return { status, title_id: "t1" } as RequestOut;
}

describe("applyRequest", () => {
  it("провалившаяся загрузка снова предлагает запрос", () => {
    const result = applyRequest(card(), request("failed"));
    expect(result.status).toBe("failed");
    expect(result.action).toBe("request");
  });

  it("провалившаяся загрузка не скрывает скачанный файл", () => {
    const result = applyRequest(
      card({ jellyfin_url: "http://jellyfin/item", status: "in_library", action: "play" }),
      request("failed"),
    );
    expect(result.status).toBe("in_library");
    expect(result.action).toBe("play");
  });

  it("отменённая заявка не меняет карточку", () => {
    const base = card();
    expect(applyRequest(base, request("cancelled"))).toBe(base);
  });

  it("активная заявка показывает «Заявка в работе»", () => {
    const result = applyRequest(card(), request("requested"));
    expect(result.status).toBe("requested");
    expect(result.action).toBe("watch_status");
  });
});

describe("applyRequest: файл ниже запрошенного", () => {
  it("заявка 4K с файлом 1080p не считается выполненной", () => {
    const result = applyRequest(
      card({ status: "in_library", action: "play" }),
      request("upgrading"),
    );
    expect(result.status).toBe("library_low_quality");
    expect(result.action).toBe("watch_status");
    expect(result.request_state).toBe("upgrading");
  });
});
