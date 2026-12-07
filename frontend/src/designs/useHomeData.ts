import { useCallback, useEffect, useState } from "react";
import { api } from "../api";
import type { Card } from "../types";

interface HomeSnapshot {
  movies: Card[];
  series: Card[];
  recent: Card[];
  failed: boolean;
}

const HOME_CACHE_MS = 45_000;
let homeCache: { value: HomeSnapshot; storedAt: number } | null = null;
let homePending: Promise<HomeSnapshot> | null = null;

function loadHomeSnapshot(force = false): Promise<HomeSnapshot> {
  if (!force && homeCache && Date.now() - homeCache.storedAt < HOME_CACHE_MS) {
    return Promise.resolve(homeCache.value);
  }
  if (homePending) return homePending;

  homePending = Promise.allSettled([
    api.trending(0, 21, "movie"),
    api.trending(0, 21, "tv"),
    api.libraryRecent(7),
  ]).then(([movieResult, seriesResult, recentResult]) => {
    const value: HomeSnapshot = {
      movies: movieResult.status === "fulfilled" ? movieResult.value : [],
      series: seriesResult.status === "fulfilled" ? seriesResult.value : [],
      recent: recentResult.status === "fulfilled" ? recentResult.value : [],
      failed: movieResult.status === "rejected",
    };
    if (!value.failed) homeCache = { value, storedAt: Date.now() };
    return value;
  }).finally(() => {
    homePending = null;
  });
  return homePending;
}

export interface HomeData {
  movies: Card[];
  series: Card[];
  recent: Card[];
  failed: boolean;
  loading: boolean;
  retry: () => void;
}

/** Общие данные главной: одинаковые для всех дизайнов, различается только подача. */
export function useHomeData(): HomeData {
  const [movies, setMovies] = useState<Card[]>([]);
  const [series, setSeries] = useState<Card[]>([]);
  const [recent, setRecent] = useState<Card[]>([]);
  const [failed, setFailed] = useState(false);
  const [loading, setLoading] = useState(true);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let alive = true;
    setFailed(false);
    setLoading(true);
    loadHomeSnapshot(attempt > 0)
      .then((value) => {
        if (!alive) return;
        setMovies(value.movies);
        setSeries(value.series);
        setRecent(value.recent);
        setFailed(value.failed);
      })
      .catch(() => alive && setFailed(true))
      .finally(() => alive && setLoading(false));
    return () => {
      alive = false;
    };
  }, [attempt]);

  const retry = useCallback(() => {
    homeCache = null;
    setAttempt((n) => n + 1);
  }, []);
  return { movies, series, recent, failed, loading, retry };
}

export function openTitle(card: Card): string {
  const type = card.media_type === "tv" ? "tv" : "movie";
  return `/title/${card.tmdb_id}?type=${type}`;
}
