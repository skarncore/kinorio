export type DesignId = "current" | "cinematic" | "glass" | "bold" | "minimal";

export interface DesignMeta {
  id: DesignId;
  name: string;
  tagline: string;
  /** акцент для карточки выбора в Design Lab */
  swatch: string;
}

export const DESIGN_STORAGE_KEY = "cinepick.design";

export const DESIGNS: DesignMeta[] = [
  {
    id: "current",
    name: "Текущий",
    tagline: "Исходное оформление Kinorio — без изменений",
    swatch: "linear-gradient(135deg,#e7b25f,#7fb4ff)",
  },
  {
    id: "cinematic",
    name: "Cinematic Premium",
    tagline: "Кинематографичный hero, крупные постеры, мягкие градиенты",
    swatch: "linear-gradient(135deg,#ff8a4c,#c2185b)",
  },
  {
    id: "glass",
    name: "Modern Dark / Glass",
    tagline: "Полупрозрачные панели, боковая навигация, blur",
    swatch: "linear-gradient(135deg,#7fd1ff,#a78bfa)",
  },
  {
    id: "bold",
    name: "Ultra Modern / Bold",
    tagline: "Крупная типографика, асимметрия, акцентные градиенты",
    swatch: "linear-gradient(135deg,#c6ff3d,#00d1ff)",
  },
  {
    id: "minimal",
    name: "Minimal Premium",
    tagline: "Много воздуха, спокойная типографика, тонкие линии",
    swatch: "linear-gradient(135deg,#f2efe9,#b8b2a7)",
  },
];

export function designMeta(id: DesignId): DesignMeta {
  return DESIGNS.find((item) => item.id === id) ?? DESIGNS[0];
}

export function isDesignId(value: string | null | undefined): value is DesignId {
  return DESIGNS.some((item) => item.id === value);
}
