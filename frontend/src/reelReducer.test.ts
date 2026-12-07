import { describe, expect, it } from "vitest";
import { initReel, nextTrailerAfterError, reelReducer } from "./reelReducer";

describe("reel reducer", () => {
  it("starts from idle and plays", () => {
    const state = reelReducer(initReel(3), { type: "start" });
    expect(state.phase).toBe("playing");
    expect(state.index).toBe(0);
  });

  it("advances on end and finishes after the third clip", () => {
    let state = reelReducer(initReel(3), { type: "start" });
    state = reelReducer(state, { type: "ended" });
    expect(state.index).toBe(1);
    expect(state.phase).toBe("playing");
    state = reelReducer(state, { type: "ended" });
    expect(state.index).toBe(2);
    state = reelReducer(state, { type: "ended" });
    expect(state.phase).toBe("finished");
    expect(state.index).toBe(2);
  });

  it("advances candidate on player error and counts errors", () => {
    let state = reelReducer(initReel(3), { type: "start" });
    state = reelReducer(state, { type: "error", code: 150 });
    expect(state.index).toBe(1);
    expect(state.errors).toBe(1);
    expect(state.phase).toBe("playing");
  });

  it("finishes on error of the last clip", () => {
    let state = reelReducer(initReel(1), { type: "start" });
    state = reelReducer(state, { type: "error", code: 101 });
    expect(state.phase).toBe("finished");
  });

  it("repeats the current clip and toggles mute", () => {
    let state = reelReducer(initReel(3), { type: "start" });
    state = reelReducer(state, { type: "pause" });
    state = reelReducer(state, { type: "repeat" });
    expect(state.phase).toBe("playing");
    expect(state.index).toBe(0);
    state = reelReducer(state, { type: "toggleMute" });
    expect(state.muted).toBe(true);
  });

  it("manual next behaves like end", () => {
    let state = reelReducer(initReel(2), { type: "start" });
    state = reelReducer(state, { type: "next" });
    expect(state.index).toBe(1);
    state = reelReducer(state, { type: "next" });
    expect(state.phase).toBe("finished");
  });

  it("ignores out-of-range skipTo", () => {
    const state = reelReducer(initReel(3), { type: "skipTo", index: 9 });
    expect(state.index).toBe(0);
  });

  it("skips candidates while staying idle before start", () => {
    let state = reelReducer(initReel(3), { type: "skipTo", index: 1 });
    expect(state.index).toBe(1);
    expect(state.phase).toBe("idle");
    state = reelReducer(state, { type: "start" });
    expect(state.phase).toBe("playing");
  });
});

describe("trailer fallback", () => {
  it("tries the next trailer of the same film first", () => {
    expect(nextTrailerAfterError(0, 8)).toEqual({
      trailerIndex: 1,
      advanceCandidate: false,
    });
  });

  it("moves to the next candidate after the last trailer", () => {
    expect(nextTrailerAfterError(7, 8)).toEqual({
      trailerIndex: 0,
      advanceCandidate: true,
    });
  });

  it("moves on when a film has no trailers", () => {
    expect(nextTrailerAfterError(0, 0)).toEqual({
      trailerIndex: 0,
      advanceCandidate: true,
    });
  });
});
