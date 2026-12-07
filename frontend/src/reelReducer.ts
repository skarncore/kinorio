export type ReelPhase = "idle" | "playing" | "paused" | "placeholder" | "finished";

export interface ReelState {
  index: number;
  total: number;
  phase: ReelPhase;
  muted: boolean;
  errors: number;
}

export type ReelAction =
  | { type: "start" }
  | { type: "pause" }
  | { type: "resume" }
  | { type: "toggleMute" }
  | { type: "repeat" }
  | { type: "ended" }
  | { type: "error"; code?: number }
  | { type: "next" }
  | { type: "placeholder" }
  | { type: "skipTo"; index: number };

export function initReel(total: number, start = 0): ReelState {
  const index = Math.max(0, Math.min(start, Math.max(0, total - 1)));
  return { index, total, phase: "idle", muted: false, errors: 0 };
}

export interface TrailerErrorDecision {
  trailerIndex: number;
  advanceCandidate: boolean;
}

/** On YouTube embed error, try the next trailer of the same film first. */
export function nextTrailerAfterError(
  trailerIndex: number,
  trailerCount: number,
): TrailerErrorDecision {
  if (trailerIndex + 1 < trailerCount) {
    return { trailerIndex: trailerIndex + 1, advanceCandidate: false };
  }
  return { trailerIndex: 0, advanceCandidate: true };
}

export function reelReducer(state: ReelState, action: ReelAction): ReelState {
  switch (action.type) {
    case "start":
    case "resume":
    case "repeat":
      return { ...state, phase: "playing" };
    case "pause":
      return state.phase === "playing" ? { ...state, phase: "paused" } : state;
    case "toggleMute":
      return { ...state, muted: !state.muted };
    case "placeholder":
      return { ...state, phase: "placeholder" };
    case "skipTo":
      if (action.index < 0 || action.index >= state.total) return state;
      return { ...state, index: action.index };
    case "ended":
      return advance(state);
    case "next":
      return advance(state);
    case "error":
      return advance({ ...state, errors: state.errors + 1 });
    default:
      return state;
  }
}

function advance(state: ReelState): ReelState {
  if (state.index + 1 >= state.total) {
    return { ...state, phase: "finished" };
  }
  return { ...state, index: state.index + 1, phase: "playing" };
}
