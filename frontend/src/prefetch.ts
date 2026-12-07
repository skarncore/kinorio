import { api } from "./api";

/** Прогрев карточки при наведении/фокусе — только для результатов поиска. */
const done = new Set<string>();

export function prefetchTitle(tmdbId: number, mediaType: "movie" | "tv"): void {
  const key = `${mediaType}:${tmdbId}`;
  if (done.has(key)) return;
  done.add(key);
  // короткая задержка: прогреваем только если на карточке задержались
  window.setTimeout(() => {
    api.prefetchTitle(tmdbId, mediaType).catch(() => undefined);
  }, 300);
}
