import { useEffect } from "react";

type Direction = "up" | "down" | "left" | "right";

const ARROWS: Record<string, Direction> = {
  ArrowUp: "up",
  ArrowDown: "down",
  ArrowLeft: "left",
  ArrowRight: "right",
};

const TEXT_TYPES = new Set(["text", "search", "email", "url", "tel", "password"]);

const FIELD_SELECTOR = 'input, textarea, select, [contenteditable="true"]';

const FOCUSABLE_SELECTOR =
  'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), ' +
  'textarea:not([disabled]), summary, [tabindex]:not([tabindex="-1"])';

export type NavIntent = "navigate" | "native";

interface FieldLike {
  tagName: string;
  type?: string | null;
  isContentEditable?: boolean;
}

/**
 * Кто обрабатывает стрелку: списочная навигация или сам контрол.
 *
 * Текстовые поля оставляют Left/Right для каретки, но Up/Down должны
 * выводить фокус наружу — иначе с пульта из поиска не выбраться.
 * Чекбоксы и радио не удерживают стрелки совсем; range и select меняют
 * значение Left/Right, а Up/Down уходят дальше.
 */
export function navigationIntent(
  field: FieldLike | null,
  key: string,
): NavIntent {
  const direction = ARROWS[key];
  if (!direction) return "native";
  if (!field) return "navigate";

  const tag = field.tagName.toUpperCase();
  const type = (field.type ?? "").toLowerCase();

  if (tag === "TEXTAREA" || field.isContentEditable) {
    return direction === "up" || direction === "down" ? "navigate" : "native";
  }
  if (tag === "SELECT") {
    return direction === "up" || direction === "down" ? "navigate" : "native";
  }
  if (tag === "INPUT") {
    if (type === "checkbox" || type === "radio") return "navigate";
    if (type === "range") {
      return direction === "up" || direction === "down" ? "navigate" : "native";
    }
    if (TEXT_TYPES.has(type)) {
      return direction === "up" || direction === "down" ? "navigate" : "native";
    }
    // number, date, color, file и прочее: контрол не должен держать фокус
    return "navigate";
  }
  return "navigate";
}

/** Поле, в котором находится фокус (или его родитель). */
export function fieldOf(target: EventTarget | null): HTMLElement | null {
  if (!(target instanceof HTMLElement)) return null;
  return target.closest<HTMLElement>(FIELD_SELECTOR);
}

function topDialog(): HTMLElement | null {
  const dialogs = document.querySelectorAll<HTMLElement>('[role="dialog"]');
  return dialogs.length ? dialogs[dialogs.length - 1] : null;
}

function isVisible(element: HTMLElement): boolean {
  if (element.closest("[inert]")) return false;
  const rect = element.getBoundingClientRect();
  if (rect.width === 0 || rect.height === 0) return false;
  const style = window.getComputedStyle(element);
  if (style.visibility === "hidden" || style.display === "none") return false;
  return Number(style.opacity || 1) > 0;
}

/** Фокусируемые элементы: только внутри верхнего диалога, если он открыт. */
export function focusables(): HTMLElement[] {
  const scope = topDialog() ?? document;
  return Array.from(scope.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR)).filter(
    isVisible,
  );
}

/**
 * D-pad navigation for TV remotes: arrows move focus to the nearest
 * focusable element in that direction. Enter/Space work natively.
 */
export function useSpatialNavigation(): void {
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      const focused = event.target as HTMLElement | null;
      // на ТВ-пульте Enter не переключает чекбокс — делаем это вручную
      if (
        event.key === "Enter" &&
        focused instanceof HTMLInputElement &&
        focused.type === "checkbox"
      ) {
        focused.click();
        event.preventDefault();
        return;
      }
      const direction = ARROWS[event.key];
      if (!direction) return;
      if (event.metaKey || event.ctrlKey || event.altKey) return;

      const field = fieldOf(event.target);
      if (field && navigationIntent(field, event.key) === "native") {
        return;
      }

      let items = focusables();
      if (!items.length) return;

      const active = document.activeElement as HTMLElement | null;
      const main = document.querySelector("main");
      const inMain = Boolean(active && main && main.contains(active));
      // Пока страница прокручена, не прыгаем из карточек в шапку/логотип:
      // сначала выводим фокус по контенту, а на самом верху уже разрешаем
      // перейти в навигацию.
      if (inMain && main && window.scrollY > 2) {
        const scoped = items.filter((item) => main.contains(item));
        if (scoped.length) items = scoped;
      }
      const current = active && items.includes(active) ? active : null;
      if (!current) {
        // при открытом диалоге фокус ставим в него, а не в фон страницы
        const main = topDialog() ? null : document.querySelector("main");
        const preferred = main
          ? Array.from(main.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR)).filter(
              isVisible,
            )[0]
          : null;
        const target = preferred ?? items[0];
        target.focus();
        target.scrollIntoView({ block: "nearest", inline: "nearest" });
        event.preventDefault();
        return;
      }

      const origin = current.getBoundingClientRect();
      const originX = origin.left + origin.width / 2;
      const originY = origin.top + origin.height / 2;

      let best: HTMLElement | null = null;
      let bestScore = Number.POSITIVE_INFINITY;

      for (const element of items) {
        if (element === current) continue;
        const rect = element.getBoundingClientRect();
        const x = rect.left + rect.width / 2;
        const y = rect.top + rect.height / 2;
        const dx = x - originX;
        const dy = y - originY;

        const inDirection =
          (direction === "left" && dx < -4) ||
          (direction === "right" && dx > 4) ||
          (direction === "up" && dy < -4) ||
          (direction === "down" && dy > 4);
        if (!inDirection) continue;

        const primary =
          direction === "left" || direction === "right"
            ? Math.abs(dx)
            : Math.abs(dy);
        const secondary =
          direction === "left" || direction === "right"
            ? Math.abs(dy)
            : Math.abs(dx);
        const score = primary + secondary * 2.5;
        if (score < bestScore) {
          bestScore = score;
          best = element;
        }
      }

      if (best) {
        best.focus();
        best.scrollIntoView({ block: "nearest", inline: "nearest" });
        event.preventDefault();
      } else if (inMain && direction === "up" && window.scrollY > 2) {
        // в контенте выше ничего нет — сначала докручиваем страницу наверх
        window.scrollTo({ top: 0, behavior: "smooth" });
        event.preventDefault();
      }
    };

    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);
}
