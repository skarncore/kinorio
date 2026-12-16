import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../api";
import MiniTitleCard from "../components/MiniTitleCard";
import type { Card } from "../types";

type Kind = "all" | "movie" | "tv" | "cartoon" | "anime";
type Sort = "added" | "title" | "year";

const KINDS: { value: Kind; label: string }[] = [
  { value: "all", label: "Все" },
  { value: "movie", label: "Фильмы" },
  { value: "tv", label: "Сериалы" },
  { value: "cartoon", label: "Мультфильмы" },
  { value: "anime", label: "Аниме" },
];

const SORTS: { value: Sort; label: string }[] = [
  { value: "added", label: "По умолчанию" },
  { value: "title", label: "По алфавиту" },
  { value: "year", label: "По дате выхода" },
];

export default function LibraryPage() {
  const navigate = useNavigate();
  const [items, setItems] = useState<Card[]>([]);
  const [query, setQuery] = useState("");
  const [sort, setSort] = useState<Sort>("added");
  const [kind, setKind] = useState<Kind>("all");
  const [year, setYear] = useState(0);
  const [years, setYears] = useState<number[]>([]);
  const [page, setPage] = useState(1);
  const [total, setTotal] = useState(0);
  const [hasMore, setHasMore] = useState(false);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const sentinel = useRef<HTMLDivElement>(null);
  const itemsRef = useRef<Card[]>([]);
  itemsRef.current = items;

  useEffect(() => {
    let cancelled = false;
    // при смене фильтра не убираем сетку: иначе карточки прыгают
    if (itemsRef.current.length === 0) {
      setLoading(true);
    } else {
      setRefreshing(true);
    }
    setError(null);
    const timer = window.setTimeout(() => {
      api
        .library(1, 24, query, sort, kind, year)
        .then((response) => {
          if (cancelled) return;
          setItems(response.items);
          setYears(response.years ?? []);
          setPage(response.page);
          setTotal(response.total);
          setHasMore(response.has_more);
        })
        .catch((err) => {
          if (cancelled) return;
          setItems([]);
          setError(err.message || "Медиатека недоступна");
        })
        .finally(() => {
          if (!cancelled) {
            setLoading(false);
            setRefreshing(false);
          }
        });
    }, 250);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [query, sort, kind, year]);

  const loadMore = async () => {
    if (loadingMore || !hasMore) return;
    setLoadingMore(true);
    try {
      const next = await api.library(page + 1, 24, query, sort, kind, year);
      setItems((prev) => {
        const seen = new Set(prev.map((card) => card.title_id));
        return [...prev, ...next.items.filter((card) => !seen.has(card.title_id))];
      });
      setPage(next.page);
      setHasMore(next.has_more);
      setTotal(next.total);
    } catch {
      /* keep current list */
    } finally {
      setLoadingMore(false);
    }
  };
  const loadMoreRef = useRef(loadMore);
  loadMoreRef.current = loadMore;

  useEffect(() => {
    if (!hasMore || loading || loadingMore) return;
    const element = sentinel.current;
    if (!element) return;
    const observer = new IntersectionObserver(
      (entries) => {
        if (entries[0].isIntersecting) void loadMoreRef.current();
      },
      { rootMargin: "350px" },
    );
    observer.observe(element);
    return () => observer.disconnect();
  }, [hasMore, loading, loadingMore]);

  return (
    <div className="library-page">
      <div className="page-head">
        <div>
          <p className="eyebrow">Уже есть</p>
          <h1>Медиатека</h1>
          <p className="muted">
            {total > 0 ? `${total} фильмов и сериалов в Jellyfin` : "Библиотека Jellyfin"}
          </p>
        </div>
      </div>

      <div className="library-filters">
        <div className="chips library-filter">
          {KINDS.map((option) => (
            <button
              key={option.value}
              type="button"
              className={`chip${kind === option.value ? " selected" : ""}`}
              onClick={() => {
                setKind(option.value);
                setYear(0);
                setPage(1);
              }}
            >
              {option.label}
            </button>
          ))}
        </div>

        <select
          className="input library-year"
          value={year}
          aria-label="Год выхода"
          onChange={(event) => {
            setYear(Number(event.target.value));
            setPage(1);
          }}
        >
          <option value={0}>Любой год</option>
          {years.map((value) => (
            <option key={value} value={value}>
              {value}
            </option>
          ))}
        </select>

        <select
          className="input library-sort"
          value={sort}
          aria-label="Сортировка"
          onChange={(event) => {
            setSort(event.target.value as Sort);
            setPage(1);
          }}
        >
          {SORTS.map((option) => (
            <option key={option.value} value={option.value}>
              {option.label}
            </option>
          ))}
        </select>

        <input
          className="input library-search"
          type="search"
          placeholder="Поиск по медиатеке"
          value={query}
          onChange={(event) => {
            setQuery(event.target.value);
            setPage(1);
          }}
        />
      </div>

      {loading && !items.length && (
        <div className="page-center">
          <div className="spinner" />
        </div>
      )}
      {error && <p className="form-error">{error}</p>}

      {!loading && !error && !items.length && (
        <p className="muted">
          {query || kind !== "all" || year
            ? "Ничего не нашлось в медиатеке."
            : "Медиатека пуста — добавьте фильмы в Jellyfin."}
        </p>
      )}

      <div className={`library-grid${refreshing ? " is-refreshing" : ""}`}>
        {items.map((card) => (
          <MiniTitleCard
            key={card.title_id}
            card={card}
            onClick={(id, mediaType) => navigate(`/title/${id}?type=${mediaType}`)}
            showLibraryMeta
          />
        ))}
      </div>

      {hasMore && <div ref={sentinel} className="scroll-sentinel" />}
      {loadingMore && <p className="muted">Загружаем ещё…</p>}
    </div>
  );
}
