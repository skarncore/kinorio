import { useEffect, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { api } from "../api";
import MiniTitleCard from "../components/MiniTitleCard";
import type { Card } from "../types";
import { mergeSearchResults } from "../searchResults";

export default function SearchPage() {
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const query = (params.get("q") || "").trim();
  const scope = params.get("scope") === "library" ? "library" : "all";
  const [results, setResults] = useState<Card[]>([]);
  const [warning, setWarning] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const [page, setPage] = useState(1);
  const [totalPages, setTotalPages] = useState(1);
  const [totalResults, setTotalResults] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const sentinel = useRef<HTMLDivElement>(null);
  const requestVersion = useRef(0);
  const loadingMoreLock = useRef(false);
  const loadingMoreAbort = useRef<AbortController | null>(null);

  useEffect(() => {
    const version = ++requestVersion.current;
    const controller = new AbortController();
    loadingMoreAbort.current?.abort();
    loadingMoreAbort.current = null;
    loadingMoreLock.current = false;
    setLoadingMore(false);
    if (query.length < 2) {
      setResults([]);
      setWarning(null);
      setError(null);
      setLoading(false);
      setPage(1);
      setTotalPages(1);
      setTotalResults(0);
      return () => {
        controller.abort();
        if (requestVersion.current === version) requestVersion.current += 1;
      };
    }
    setLoading(true);
    setError(null);
    setWarning(null);
    setResults([]);
    setPage(1);
    setTotalPages(1);
    setTotalResults(0);
    api
      .search(query, scope, controller.signal, 20, 1)
      .then((response) => {
        if (version !== requestVersion.current) return;
        setResults(response.results);
        setWarning(response.warning);
        setPage(response.page);
        setTotalPages(response.total_pages);
        setTotalResults(response.total_results);
        // Первая страница уже на экране; коллекции и рейтинги медиатеки
        // дозапрашиваются лениво и аккуратно подмешиваются в список.
        void api
          .search(query, scope, controller.signal, 20, 1, true)
          .then((full) => {
            if (version !== requestVersion.current) return;
            setResults((prev) => mergeSearchResults(prev, full.results));
            setTotalPages(full.total_pages);
            setTotalResults(full.total_results);
            if (full.warning) setWarning(full.warning);
          })
          .catch(() => {
            // уточнение необязательно: быстрый список уже показан
          });
      })
      .catch((err) => {
        if (controller.signal.aborted || version !== requestVersion.current) return;
        setResults([]);
        setError(err.message || "Поиск недоступен");
      })
      .finally(() => {
        if (version === requestVersion.current) setLoading(false);
      });
    return () => {
      controller.abort();
      if (requestVersion.current === version) requestVersion.current += 1;
    };
  }, [query, scope]);

  const loadMore = async () => {
    if (loadingMoreLock.current || loadingMore || page >= totalPages) return;
    loadingMoreLock.current = true;
    const version = requestVersion.current;
    const controller = new AbortController();
    loadingMoreAbort.current = controller;
    setLoadingMore(true);
    try {
      const next = await api.search(query, scope, controller.signal, 20, page + 1);
      if (controller.signal.aborted || version !== requestVersion.current) return;
      setResults((prev) => {
        const seen = new Set(prev.map((card) => `${card.media_type}:${card.tmdb_id}`));
        return [
          ...prev,
          ...next.results.filter(
            (card) => !seen.has(`${card.media_type}:${card.tmdb_id}`),
          ),
        ];
      });
      setPage(next.page);
      setTotalPages(next.total_pages);
      setTotalResults(next.total_results);
    } catch (err) {
      if (!controller.signal.aborted && version === requestVersion.current) {
        setError(err instanceof Error ? err.message : "Не удалось загрузить ещё");
      }
    } finally {
      if (version === requestVersion.current) {
        loadingMoreLock.current = false;
        loadingMoreAbort.current = null;
        setLoadingMore(false);
      }
    }
  };
  const hasMore = page < totalPages;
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
  }, [hasMore, loading, loadingMore, page]);

  const changeScope = (value: "all" | "library") => {
    setParams({ q: query, scope: value });
  };

  return (
    <div className="search-page">
      <button className="btn btn-ghost search-page-back" onClick={() => navigate(-1)}>
        ← Назад
      </button>

      <div className="search-page-head">
        <div>
          <p className="eyebrow">Поиск</p>
          <h1>{query || "Все результаты"}</h1>
          <p className="muted">
            {loading
              ? "Ищем…"
              : `${results.length}${
                  totalResults > results.length ? ` из ${totalResults}` : ""
                } результатов · ${scope === "library" ? "в медиатеке" : "везде"}`}
          </p>
        </div>
        <div className="scope-toggle" role="group" aria-label="Область поиска">
          <button
            type="button"
            className={scope === "library" ? "active" : ""}
            onClick={() => changeScope("library")}
          >
            В медиатеке
          </button>
          <button
            type="button"
            className={scope === "all" ? "active" : ""}
            onClick={() => changeScope("all")}
          >
            Везде
          </button>
        </div>
      </div>

      {warning && <p className="notice">{warning}</p>}
      {error && <p className="form-error">{error}</p>}

      {loading && (
        <div className="page-center">
          <div className="spinner" />
        </div>
      )}

      {!loading && !error && !results.length && query.length >= 2 && (
        <p className="muted">Ничего не найдено.</p>
      )}

      {!query && <p className="muted">Введите запрос в шапке.</p>}

      <div className="person-grid search-grid">
        {results.map((card) => (
          <MiniTitleCard
            key={card.title_id}
            card={card}
            onClick={(id, mediaType) => navigate(`/title/${id}?type=${mediaType}`)}
          />
        ))}
      </div>

      {hasMore && (
        <div className="search-sentinel" ref={sentinel}>
          {loadingMore ? "Загружаем…" : ""}
        </div>
      )}

      {hasMore && (
        <button className="btn btn-ghost search-more" onClick={loadMore} disabled={loadingMore}>
          {loadingMore ? "Загружаем…" : "Показать ещё"}
        </button>
      )}

      {!hasMore && results.length > 0 && (
        <p className="muted">Все результаты загружены.</p>
      )}
    </div>
  );
}
