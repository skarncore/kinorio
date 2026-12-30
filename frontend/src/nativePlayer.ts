/**
 * Мост к нативному плееру Android TV (D-071).
 *
 * На приставке интерфейс живёт в WebView, а картинку показывает отдельная
 * Activity на Media3. Мост добавляет MainActivity; в браузере его нет,
 * и вызывающий код остаётся на <video> + hls.js/dashjs.
 */

export interface NativePlayback {
  url: string;
  mime: string;
  title: string;
  startMs: number;
}

interface CinePickNativeBridge {
  play?: (url: string, mime: string, title: string, startMs: number) => boolean;
  playJellyfin?: (
    itemId: string,
    title: string,
    fallbackUrl: string,
  ) => boolean;
  openInside?: (url: string) => boolean;
}

function bridge(): CinePickNativeBridge | undefined {
  if (typeof window === "undefined") return undefined;
  return (window as unknown as { CinePickNative?: CinePickNativeBridge })
    .CinePickNative;
}

/** Есть ли нативный плеер в этой сборке (то есть мы в APK на телевизоре). */
export function nativePlaybackAvailable(): boolean {
  return typeof bridge()?.play === "function";
}

/** MIME для Media3: по нему выбирается HLS- или DASH-источник. */
export function nativeMimeFor(dash: boolean): string {
  return dash ? "application/dash+xml" : "application/x-mpegURL";
}

/**
 * Прокси-адреса CinePick относительные (`/api/iptv/...`), а нативный плеер
 * ходит в сеть сам, поэтому адрес нужен абсолютный.
 */
export function absoluteStreamUrl(url: string, base?: string): string {
  if (/^[a-z][a-z0-9+.-]*:/i.test(url)) return url;
  if (!base && typeof window === "undefined") return url;
  return new URL(url, base ?? window.location.href).toString();
}

/** Запустить нативный плеер. false — моста нет или он отказал. */
export function playNative(request: NativePlayback): boolean {
  const play = bridge()?.play;
  if (typeof play !== "function") return false;
  try {
    return play(
      request.url,
      request.mime,
      request.title,
      Math.max(0, Math.round(request.startMs)),
    );
  } catch {
    return false;
  }
}

/** Есть ли версия моста с Jellyfin item (прогресс и запасная ссылка). */
export function nativeItemPlaybackAvailable(): boolean {
  return typeof bridge()?.playJellyfin === "function";
}

export interface JellyfinPlayback {
  itemId: string;
  title: string;
  fallbackUrl?: string | null;
}

/**
 * Запуск фильма Jellyfin. План запрашивает Java-сторона: мост остаётся
 * синхронным, без fetch/await (иначе Android ругается «non-injected object»).
 */
export function playJellyfinItem(request: JellyfinPlayback): boolean {
  // наличие моста = новая сборка APK, которая перехватывает cinepick://
  if (typeof bridge()?.playJellyfin !== "function") return false;
  try {
    // навигация по схеме: WebView теряет JS-мост после await/fetch
    window.location.href = `cinepick://play/${encodeURIComponent(request.itemId)}`;
    return true;
  } catch {
    return false;
  }
}

/**
 * Запуск через серверный поток Jellyfin в стерео PCM: нативный плеер
 * просит план с `pcm=1`, backend отдаёт HLS-транскод со звуком AAC 2.0.
 * Нужен боксам/усилителям без Dolby Digital (D-071, 1.38.34).
 */
export function playJellyfinStereoItem(itemId: string): boolean {
  if (typeof bridge()?.playJellyfin !== "function") return false;
  try {
    window.location.href = `cinepick://play/${encodeURIComponent(itemId)}?pcm=1`;
    return true;
  } catch {
    return false;
  }
}

/**
 * Абсолютный адрес. Jellyfin отдаётся прокси-путём `/jellyfin/…` того же
 * origin, а нативной стороне (и WebView) нужен полный адрес.
 */
function absoluteUrl(url: string): string {
  if (typeof window === "undefined") return url;
  try {
    return new URL(url, window.location.origin).toString();
  } catch {
    return url;
  }
}

/** Открыть страницу внутри WebView приложения (карточка Jellyfin). */
export function openInsideApp(url: string): boolean {
  const open = bridge()?.openInside;
  if (typeof open !== "function") return false;
  try {
    return open(url);
  } catch {
    return false;
  }
}

/**
 * Выбор «Jellyfin» в диалоге плеера (D-085): в APK — та же WebView,
 * в браузере — та же вкладка. Раньше APK уходил в системный браузер.
 */
export function openJellyfinCard(url: string): void {
  const target = absoluteUrl(url);
  if (openInsideApp(target)) return;
  if (typeof window !== "undefined") window.location.assign(target);
}

/** Запуск с фолбэком: не вышло — открываем карточку Jellyfin в WebView. */
export function playOrOpenJellyfin(
  itemId: string,
  title: string,
  fallbackUrl?: string | null,
): void {
  // Java-сторона открывает запасную ссылку в WebView сама: относительный
  // путь `/jellyfin/…` ей не годится, нужен абсолютный.
  const target = fallbackUrl ? absoluteUrl(fallbackUrl) : null;
  if (playJellyfinItem({ itemId, title, fallbackUrl: target })) return;
  if (target && typeof window !== "undefined") {
    window.location.assign(target);
  }
}
