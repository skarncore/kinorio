import type { Card } from "./types";

export type TrendBadgeTone = "ok" | "warn" | "muted";

export interface TrendBadge {
  text: string;
  tone: TrendBadgeTone;
}

/**
 * Отметка проверки озвучки на трендовой карточке.
 *
 * «озвучка не проверена» — только когда проверка не дала ответа
 * (индексатор недоступен или её не запускали). «Нет релиза» — проверка
 * прошла и ничего не нашла. «Источник есть» — релиз найден, но русская
 * дорожка в нём не подтверждена.
 */
export function trendBadge(
  card: Pick<Card, "audio_verified" | "source_found" | "release_state">,
): TrendBadge | null {
  if (card.audio_verified === true) return { text: "RU", tone: "ok" };
  if (card.source_found) return { text: "источник есть", tone: "warn" };
  if (card.release_state === "no_release") {
    return { text: "нет релиза", tone: "muted" };
  }
  if (card.audio_verified === false) {
    return { text: "озвучка не проверена", tone: "warn" };
  }
  return null;
}
