export type UiScale = "compact" | "normal" | "medium";
export type TextSize = "small" | "normal" | "large" | "xlarge" | "xxlarge";

const SCALE_KEY = "kinorio.uiScale";
const TEXT_KEY = "kinorio.textSize";

/** Применяет масштаб к документу (zoom и корневой шрифт — в CSS). */
export function applyScale(scale: UiScale): void {
  document.documentElement.dataset.scale = scale;
}

export function applyTextSize(size: TextSize): void {
  document.documentElement.dataset.text = size;
}

export function localScale(): UiScale | null {
  try {
    const value = localStorage.getItem(SCALE_KEY);
    return value === "compact" || value === "normal" || value === "medium"
      ? value
      : null;
  } catch {
    return null;
  }
}

export function localTextSize(): TextSize | null {
  try {
    const value = localStorage.getItem(TEXT_KEY);
    return value === "small" ||
      value === "normal" ||
      value === "large" ||
      value === "xlarge" ||
      value === "xxlarge"
      ? value
      : null;
  } catch {
    return null;
  }
}

/** Локальный выбор важнее серверного: он действует только на этом устройстве. */
export function rememberLocally(scale: UiScale, textSize: TextSize): void {
  try {
    localStorage.setItem(SCALE_KEY, scale);
    localStorage.setItem(TEXT_KEY, textSize);
  } catch {
    /* приватный режим — просто не запоминаем */
  }
}
