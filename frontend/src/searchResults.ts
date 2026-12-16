import type { Card } from "./types";

function key(card: Card): string {
  return `${card.media_type}:${card.tmdb_id}`;
}

// Ленивое уточнение поиска: обновляем уже показанные карточки и дописываем
// новые (например, части коллекции), не меняя порядок и позицию прокрутки.
export function mergeSearchResults(prev: Card[], next: Card[]): Card[] {
  const byKey = new Map(next.map((card) => [key(card), card]));
  const seen = new Set<string>();
  const merged: Card[] = [];
  for (const card of prev) {
    const cardKey = key(card);
    if (seen.has(cardKey)) continue;
    seen.add(cardKey);
    merged.push(byKey.get(cardKey) ?? card);
  }
  for (const card of next) {
    const cardKey = key(card);
    if (seen.has(cardKey)) continue;
    seen.add(cardKey);
    merged.push(card);
  }
  return merged;
}
