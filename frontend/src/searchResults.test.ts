import { describe, expect, it } from "vitest";
import { mergeSearchResults } from "./searchResults";
import type { Card } from "./types";

function card(id: number, extra: Partial<Card> = {}): Card {
  return {
    title_id: `movie:${id}`,
    tmdb_id: id,
    title: `Фильм ${id}`,
    original_title: null,
    media_type: "movie",
    year: 2020,
    poster_url: null,
    overview: null,
    reason: "",
    in_library: false,
    library_quality: null,
    audio_tracks: [],
    quality_matches_profile: null,
    release_status: "released",
    request_state: null,
    status: "requestable",
    action: "request",
    warning: null,
    source: "tmdb",
    jellyfin_url: null,
    jellyfin_item_id: null,
    score: null,
    rating: null,
    trailer_candidates: [],
    ...extra,
  };
}

describe("ленивое слияние результатов поиска", () => {
  it("обновляет карточки, сохраняя порядок и позиции", () => {
    const prev = [card(1), card(2, { rating: null })];
    const next = [card(2, { rating: 8.1 }), card(1), card(3)];
    const merged = mergeSearchResults(prev, next);
    expect(merged.map((item) => item.tmdb_id)).toEqual([1, 2, 3]);
    expect(merged[1].rating).toBe(8.1);
  });

  it("добавляет части коллекции в конец без дублей", () => {
    const prev = [card(1)];
    const next = [card(10), card(1, { rating: 7.5 }), card(10)];
    const merged = mergeSearchResults(prev, next);
    expect(merged.map((item) => item.tmdb_id)).toEqual([1, 10]);
    expect(merged[0].rating).toBe(7.5);
  });

  it("различает фильм и сериал с одинаковым tmdb_id", () => {
    const prev = [card(5)];
    const next = [card(5, { media_type: "tv", title_id: "tv:5", rating: 9 })];
    const merged = mergeSearchResults(prev, next);
    expect(merged).toHaveLength(2);
    expect(merged[0].media_type).toBe("movie");
    expect(merged[1].rating).toBe(9);
  });
});
