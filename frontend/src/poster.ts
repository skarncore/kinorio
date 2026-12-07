/**
 * Постер для сеток: бэкенд отдаёт уменьшенный w342, страница тайтла
 * продолжает брать полный poster_url (w500).
 */
export function cardPoster(card: {
  poster_url?: string | null;
  poster_url_small?: string | null;
}): string | null {
  return card.poster_url_small ?? card.poster_url ?? null;
}
