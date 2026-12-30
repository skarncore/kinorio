/**
 * Фоновое медиа страницы (превью-клип на карточке тайтла) уступает место
 * полноэкранным окнам: иначе на слабом ТВ-боксе одновременно декодируются
 * два видео и интерфейс с YouTube-трейлером начинают подтормаживать.
 */
type Listener = (paused: boolean) => void;

const listeners = new Set<Listener>();
let paused = false;

export function backgroundMediaPaused(): boolean {
  return paused;
}

export function setBackgroundMediaPaused(value: boolean): void {
  if (paused === value) return;
  paused = value;
  for (const listener of Array.from(listeners)) listener(paused);
}

export function subscribeBackgroundMedia(listener: Listener): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}
