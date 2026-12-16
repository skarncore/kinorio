import { ApiError } from "./api";
import type { TvdbCandidate, TvdbConfirmationDetail } from "./types";

function candidate(raw: unknown): TvdbCandidate | null {
  if (!raw || typeof raw !== "object") return null;
  const item = raw as Record<string, unknown>;
  const tvdbId = Number(item.tvdb_id);
  if (!Number.isFinite(tvdbId) || tvdbId <= 0) return null;
  return {
    tvdb_id: tvdbId,
    title: typeof item.title === "string" ? item.title : "",
    year: typeof item.year === "number" ? item.year : null,
    tmdb_id: typeof item.tmdb_id === "number" ? item.tmdb_id : null,
  };
}

export function tvdbConfirmation(err: unknown): TvdbConfirmationDetail | null {
  if (!(err instanceof ApiError) || err.status !== 422) return null;
  const detail = err.detail;
  if (!detail || typeof detail !== "object") return null;
  const data = detail as Record<string, unknown>;
  if (data.code !== "tvdb_confirmation_required") return null;
  const rawCandidates = Array.isArray(data.candidates) ? data.candidates : [];
  const candidates = rawCandidates
    .map(candidate)
    .filter((item): item is TvdbCandidate => item !== null);
  return {
    code: "tvdb_confirmation_required",
    message: typeof data.message === "string" ? data.message : err.message,
    candidates,
  };
}
