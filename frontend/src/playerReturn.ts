/**
 * Возврат к странице после просмотра.
 *
 * Android-обёртка после закрытия нативного плеера шлёт событие
 * `cinepick:player-closed` (MainActivity.onResume). В браузере страница
 * возвращается из Jellyfin или другой вкладки через focus,
 * visibilitychange или pageshow из bfcache.
 */

type Listener = () => void;

const PLAYER_CLOSED_EVENT = "cinepick:player-closed";

function invoke(listener: Listener): void {
  try {
    listener();
  } catch {
    /* подписчик не должен ломать остальных */
  }
}

export function subscribePlayerReturn(listener: Listener): () => void {
  if (typeof window === "undefined") return () => undefined;

  const onNativeClosed = () => invoke(listener);
  const onFocus = () => invoke(listener);
  const onVisibility = () => {
    if (typeof document === "undefined" || document.hidden) return;
    invoke(listener);
  };
  const onPageShow = (event: Event) => {
    if ((event as PageTransitionEvent).persisted) invoke(listener);
  };

  window.addEventListener(PLAYER_CLOSED_EVENT, onNativeClosed);
  window.addEventListener("focus", onFocus);
  if (typeof document !== "undefined") {
    document.addEventListener("visibilitychange", onVisibility);
  }
  window.addEventListener("pageshow", onPageShow);

  return () => {
    window.removeEventListener(PLAYER_CLOSED_EVENT, onNativeClosed);
    window.removeEventListener("focus", onFocus);
    if (typeof document !== "undefined") {
      document.removeEventListener("visibilitychange", onVisibility);
    }
    window.removeEventListener("pageshow", onPageShow);
  };
}
