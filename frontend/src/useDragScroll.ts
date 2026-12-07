import { useEffect } from "react";

const IGNORE = 'input, select, textarea, video, [data-drag-scroll="off"]';

/**
 * Прокрутка «схватил и потянул»: зажать OK (кнопка мыши) и вести курсор
 * вверх/вниз. Нужно для пультов с гироскопом, где нет D-pad-прокрутки.
 *
 * Обычный клик не ломается: прокрутка включается только после смещения
 * больше 10 px, а клик после перетаскивания подавляется.
 */
export function useDragScroll(): void {
  useEffect(() => {
    let down = false;
    let moved = false;
    let startY = 0;
    let restoreSelect = "";

    const suppressClick = () => {
      const stop = (event: Event) => {
        event.stopPropagation();
        event.preventDefault();
      };
      window.addEventListener("click", stop, { capture: true, once: true });
      // если клик так и не пришёл — снимаем обработчик
      window.setTimeout(
        () => window.removeEventListener("click", stop, { capture: true }),
        300,
      );
    };

    const onDown = (event: PointerEvent) => {
      if (event.button !== 0) return;
      const target = event.target as HTMLElement | null;
      if (target?.closest(IGNORE)) return;
      down = true;
      moved = false;
      startY = event.clientY;
    };

    const onMove = (event: PointerEvent) => {
      if (!down) return;
      const dy = event.clientY - startY;
      if (!moved && Math.abs(dy) < 10) return;
      if (!moved) {
        moved = true;
        restoreSelect = document.body.style.userSelect;
        document.body.style.userSelect = "none";
      }
      window.scrollBy(0, -dy);
      startY = event.clientY;
      event.preventDefault();
    };

    const onUp = () => {
      if (!down) return;
      down = false;
      if (moved) {
        document.body.style.userSelect = restoreSelect;
        suppressClick();
      }
      moved = false;
    };

    window.addEventListener("pointerdown", onDown, true);
    window.addEventListener("pointermove", onMove, true);
    window.addEventListener("pointerup", onUp, true);
    window.addEventListener("pointercancel", onUp, true);
    return () => {
      window.removeEventListener("pointerdown", onDown, true);
      window.removeEventListener("pointermove", onMove, true);
      window.removeEventListener("pointerup", onUp, true);
      window.removeEventListener("pointercancel", onUp, true);
      document.body.style.userSelect = restoreSelect;
    };
  }, []);
}
