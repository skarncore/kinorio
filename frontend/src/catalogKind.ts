export type CatalogKind = "movies" | "series" | "cartoons" | "anime";

export const CATALOG_KINDS: { id: CatalogKind; label: string }[] = [
  { id: "movies", label: "Фильмы" },
  { id: "series", label: "Сериалы" },
  { id: "cartoons", label: "Мультфильмы" },
  { id: "anime", label: "Аниме" },
];

/** Категория каталога из query-параметра; по умолчанию — фильмы. */
export function catalogKindFrom(value: string | null | undefined): CatalogKind {
  return CATALOG_KINDS.some((item) => item.id === value)
    ? (value as CatalogKind)
    : "movies";
}
