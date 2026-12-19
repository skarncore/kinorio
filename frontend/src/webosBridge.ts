/**
 * Мост для webOS-оболочки (альтернатива Android APK).
 *
 * Оболочка открывает веб-интерфейс CinePick во встроенном фрейме с именем
 * `cinepick-webos`. Внутри фрейма мост синхронно отвечает на вызовы
 * CinePickNative, а план воспроизведения и прогресс передаёт родителю через
 * postMessage: сам родитель — локальная страница webOS и не может ходить в API
 * сервера из-за CORS, а дочерний фрейм находится на origin сервера.
 */

export const WEBOS_FRAME_NAME = "cinepick-webos";

const ITEM_ID = /^[0-9a-zA-Z_-]{4,64}$/;

interface WebosPlaybackPlan {
  item_id?: string;
  title?: string;
  url?: string;
  mime?: string | null;
  position_ms?: number;
  duration_ms?: number | null;
  fallback_url?: string | null;
}

interface WebosHostProgress {
  source?: string;
  type?: string;
  itemId?: string;
  positionMs?: number;
  played?: boolean;
}

interface WebosHostWindow {
  CinePickNative?: unknown;
  parent: Window;
  name: string;
  location: {
    href: string;
    search?: string;
    assign: (url: string) => void;
  };
  addEventListener: (
    type: string,
    listener: (event: MessageEvent) => void,
  ) => void;
}

function host(): WebosHostWindow | null {
  if (typeof window === "undefined") return null;
  return window as unknown as WebosHostWindow;
}

export function isWebosFrame(): boolean {
  const w = host();
  if (!w) return false;
  try {
    if (w.parent === (w as unknown as Window)) return false;
    if (w.name === WEBOS_FRAME_NAME) return true;
    const search = w.location.search || "";
    return new URLSearchParams(search).get("webos") === "1";
  } catch {
    return false;
  }
}

function absoluteHttpUrl(value: string | null | undefined): string | null {
  if (!value) return null;
  try {
    const url = new URL(String(value), window.location.href);
    if (url.protocol !== "http:" && url.protocol !== "https:") return null;
    return url.toString();
  } catch {
    return null;
  }
}

function postToHost(message: Record<string, unknown>): void {
  try {
    window.parent.postMessage(message, "*");
  } catch {
    /* родитель недоступен — плеер не запустится, страница продолжит работу */
  }
}

async function sendProgress(
  itemId: string,
  positionMs: number,
  played: boolean,
): Promise<void> {
  if (!ITEM_ID.test(itemId)) return;
  try {
    await fetch("/api/play/progress", {
      method: "POST",
      credentials: "same-origin",
      keepalive: true,
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        item_id: itemId,
        position_ms: Math.max(0, Math.round(Number(positionMs) || 0)),
        played: Boolean(played),
      }),
    });
  } catch {
    /* прогресс не должен ломать просмотр */
  }
}

async function requestPlan(
  itemId: string,
  title: string,
  fallbackUrl?: string | null,
): Promise<void> {
  try {
    const response = await fetch(`/api/play/${encodeURIComponent(itemId)}`, {
      credentials: "same-origin",
    });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const plan = (await response.json()) as WebosPlaybackPlan;
    const streamUrl = absoluteHttpUrl(plan.url);
    if (!streamUrl) throw new Error("play plan has no stream url");
    const fallback =
      absoluteHttpUrl(plan.fallback_url) || absoluteHttpUrl(fallbackUrl);
    postToHost({
      source: "cinepick-webos",
      type: "play",
      itemId: String(plan.item_id || itemId),
      title: String(plan.title || title || "CinePick"),
      url: streamUrl,
      mime: String(plan.mime || ""),
      startMs: Math.max(0, Number(plan.position_ms) || 0),
      durationMs:
        plan.duration_ms == null ? null : Math.max(0, Number(plan.duration_ms)),
      fallbackUrl: fallback,
    });
  } catch {
    const fallback = absoluteHttpUrl(fallbackUrl);
    if (fallback) {
      try {
        window.location.assign(fallback);
      } catch {
        /* ignore */
      }
    }
  }
}

/** Установить мост, если страница открыта внутри webOS-оболочки. */
export function installWebosBridge(): boolean {
  if (!isWebosFrame()) return false;
  const w = host();
  if (!w || w.CinePickNative) return false;

  w.CinePickNative = {
    playJellyfin: (itemId: string, title: string, fallbackUrl?: string | null) => {
      const id = String(itemId || "");
      if (!ITEM_ID.test(id)) return false;
      void requestPlan(id, title, fallbackUrl);
      return true;
    },
    openInside: (url: string) => {
      const target = absoluteHttpUrl(url);
      if (!target) return false;
      try {
        w.location.assign(target);
        return true;
      } catch {
        return false;
      }
    },
  };

  w.addEventListener("message", (event: MessageEvent) => {
    if (event.source !== w.parent) return;
    const data = (event.data || {}) as WebosHostProgress;
    if (!data || data.source !== "cinepick-webos-host") return;
    if (data.type !== "progress") return;
    const itemId = String(data.itemId || "");
    if (!itemId) return;
    void sendProgress(
      itemId,
      Number(data.positionMs) || 0,
      Boolean(data.played),
    );
  });

  return true;
}
