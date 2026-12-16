import { useEffect } from "react";

type BackHandler = () => boolean;

let current: BackHandler | null = null;

/**
 * Обработчик системной кнопки Back из Android-обёртки.
 *
 * WebView не умеет спрашивать страницу «есть ли открытая модалка»,
 * поэтому обёртка вызывает `window.__cinepickBack()` и уходит по
 * истории только если страница ответила `false`.
 */
export function useBackHandler(handler: BackHandler): void {
  useEffect(() => {
    current = handler;
    return () => {
      if (current === handler) current = null;
    };
  }, [handler]);
}

declare global {
  interface Window {
    __cinepickBack?: () => boolean;
  }
}

if (typeof window !== "undefined") {
  window.__cinepickBack = () => {
    try {
      return current?.() === true;
    } catch {
      return false;
    }
  };
}
