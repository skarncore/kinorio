/**
 * Выбор плеера перед запуском: свой нативный или Jellyfin (D-071).
 *
 * Мост в WebView пропадает после await/fetch, поэтому выбор не возвращается
 * промисом: подписчик получает колбэк и вызывает его прямо в обработчике
 * клика — тогда запуск остаётся внутри пользовательского действия.
 */

export type PlaybackChoice = "cinepick" | "cinepick-pcm" | "jellyfin";

type Listener = (open: boolean) => void;

let pendingTitle = "";
let pending: ((choice: PlaybackChoice) => void) | null = null;
const listeners = new Set<Listener>();

function notify(open: boolean): void {
  listeners.forEach((listener) => listener(open));
}

/** Открыть диалог. cb вызовется один раз — с выбранным плеером. */
export function askPlaybackChoice(title: string, cb: (choice: PlaybackChoice) => void): void {
  pendingTitle = title;
  pending = cb;
  notify(true);
}

/** Закрыть диалог и отдать выбор. */
export function resolvePlaybackChoice(choice: PlaybackChoice): void {
  const cb = pending;
  pending = null;
  notify(false);
  if (cb) cb(choice);
}

/** Закрыть без выбора (Esc, Back). */
export function cancelPlaybackChoice(): void {
  pending = null;
  notify(false);
}

export function subscribePlaybackChooser(listener: Listener): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export function pendingPlaybackTitle(): string {
  return pendingTitle;
}
