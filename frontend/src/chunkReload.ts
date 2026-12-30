/**
 * Автоперезагрузка после деплоя.
 *
 * Если вкладка или WebView открыты со старой версией интерфейса, а сервер
 * уже отдаёт новые хеши чанков, первое открытие ленивой страницы получает
 * 404 на старый чанк и страница остаётся чёрной. Vite сообщает об этом
 * событием `vite:preloadError` — один раз перезагружаем страницу, чтобы
 * взять свежий index.html.
 */

const RELOAD_KEY = "kinorio.chunkReloadAt";
const RELOAD_GUARD_MS = 30_000;

export function installChunkReload(): void {
  if (typeof window === "undefined") return;
  window.addEventListener("vite:preloadError", (event) => {
    event.preventDefault();
    try {
      const last = Number(window.sessionStorage.getItem(RELOAD_KEY) || 0);
      if (Date.now() - last < RELOAD_GUARD_MS) return;
      window.sessionStorage.setItem(RELOAD_KEY, String(Date.now()));
    } catch {
      /* sessionStorage может быть недоступен — всё равно пробуем один раз */
    }
    window.location.reload();
  });
}
