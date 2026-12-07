import { useEffect, useState } from "react";
import { cardPoster } from "../poster";
import { useNavigate } from "react-router-dom";
import { api } from "../api";
import type { CatalogItem } from "../types";

export type CatalogKind = "movies" | "series" | "cartoons" | "anime";

const META: Record<CatalogKind, { eyebrow: string; title: string; text: string }> = {
  movies: {
    eyebrow: "Популярное",
    title: "Фильмы",
    text: "Популярные фильмы, которые уже вышли и которых нет в медиатеке.",
  },
  series: {
    eyebrow: "Популярное",
    title: "Сериалы",
    text: "Популярные сериалы, которые уже вышли и которых нет в медиатеке.",
  },
  cartoons: {
    eyebrow: "Популярное",
    title: "Мультфильмы",
    text: "Популярная анимация, кроме аниме: уже вышла и доступна для запроса.",
  },
  anime: {
    eyebrow: "Популярное",
    title: "Аниме",
    text: "Популярное аниме — фильмы и сериалы, которых нет в медиатеке.",
  },
};

const PAGE_SIZE = 42;

export default function CatalogPage({ kind }: { kind: CatalogKind }) {
  const navigate = useNavigate();
  const meta = META[kind];
  const [items, setItems] = useState<CatalogItem[]>([]);
  const [hasMore, setHasMore] = useState(false);
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    setLoading(true);
    setError(null);
    setItems([]);
    setHasMore(false);
    api
      .catalog(kind, 0, PAGE_SIZE)
      .then((page) => {
        if (!alive) return;
        setItems(page.items);
        setHasMore(page.has_more);
      })
      .catch((err) => {
        if (alive) setError(err.message || "Каталог недоступен");
      })
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [kind]);

  const loadMore = () => {
    if (loadingMore) return;
    setLoadingMore(true);
    setError(null);
    api
      .catalog(kind, items.length, PAGE_SIZE)
      .then((page) => {
        setItems((prev) => [...prev, ...page.items]);
        setHasMore(page.has_more);
      })
      .catch((err) => setError(err.message || "Не удалось загрузить ещё"))
      .finally(() => setLoadingMore(false));
  };

  return (
    <div className="catalog-page">
      <div className="page-head">
        <div>
          <p className="eyebrow">{meta.eyebrow}</p>
          <h1>{meta.title}</h1>
          <p className="muted">{meta.text}</p>
        </div>
      </div>

      {loading && (
        <div className="page-center">
          <div className="spinner" />
          <p>Собираем подборку…</p>
        </div>
      )}
      {error && <p className="form-error">{error}</p>}

      {!loading && !error && !items.length && (
        <p className="muted">
          Пока нечего показать — всё популярное уже есть в медиатеке.
        </p>
      )}

      {items.length > 0 && (
        <div className="catalog-cards">
          {items.map((item) => (
            <button
              key={`${item.media_type}-${item.tmdb_id}`}
              type="button"
              className={`calendar-tile catalog-tile calendar-tile-${item.media_type}`}
              title={item.overview || undefined}
              onClick={() =>
                navigate(`/title/${item.tmdb_id}?type=${item.media_type}`)
              }
            >
              <span className="calendar-tile-head">
                <span className={`badge badge-type badge-type-${item.media_type}`}>
                  {item.media_type === "tv" ? "Сериал" : "Фильм"}
                </span>
              </span>
              <span className="calendar-tile-poster">
                {cardPoster(item) ? (
                  <img src={cardPoster(item) as string} alt="" loading="lazy" />
                ) : (
                  <span className="thumb-empty" />
                )}
              </span>
              <span className="calendar-tile-body">
                <strong>{item.title}</strong>
                <span className="muted">
                  {item.year ?? ""}
                  {item.rating != null ? ` · ★ ${item.rating.toFixed(1)}` : ""}
                </span>
                {item.genres && item.genres.length > 0 && (
                  <span className="catalog-genres">{item.genres.join(" · ")}</span>
                )}
              </span>
            </button>
          ))}
        </div>
      )}

      {hasMore && !loading && (
        <button
          type="button"
          className="btn btn-ghost catalog-more"
          onClick={loadMore}
          disabled={loadingMore}
        >
          {loadingMore ? "Загружаем…" : "Показать ещё"}
        </button>
      )}
    </div>
  );
}
