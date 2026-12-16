import { useEffect, useRef, useState } from "react";
import { cardPoster } from "../poster";
import { useNavigate } from "react-router-dom";
import { api } from "../api";
import type { Card } from "../types";
import StatusBadge from "./StatusBadge";
import { prefetchTitle } from "../prefetch";
import { mergeSearchResults } from "../searchResults";

type Scope = "all" | "library";

export default function SearchPanel() {
  const navigate = useNavigate();
  const [query, setQuery] = useState("");
  const [scope, setScope] = useState<Scope>("all");
  const [results, setResults] = useState<Card[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState(false);
  const abort = useRef<AbortController | null>(null);
  const box = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const onClickOutside = (event: MouseEvent) => {
      if (box.current && !box.current.contains(event.target as Node)) setOpen(false);
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", onClickOutside);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onClickOutside);
      document.removeEventListener("keydown", onKey);
    };
  }, []);

  useEffect(() => {
    abort.current?.abort();
    const controller = new AbortController();
    abort.current = controller;
    if (query.trim().length < 2) {
      setResults([]);
      setOpen(false);
      setLoading(false);
      setError(null);
      return () => controller.abort();
    }
    setLoading(true);
    setResults([]);
    setError(null);
    setOpen(true);
    const timer = window.setTimeout(() => {
      const load = async () => {
        try {
          const response = await api.search(query, scope, controller.signal);
          if (controller.signal.aborted) return;
          setResults(response.results);
          setError(response.warning);
          setLoading(false);
          setOpen(true);
        } catch (err) {
          if (controller.signal.aborted || (err instanceof Error && err.name === "AbortError")) return;
          setResults([]);
          setError(err instanceof Error ? err.message : "Поиск недоступен");
          setLoading(false);
          return;
        }
        // уточнение (коллекции, рейтинги) не блокирует выдачу списка
        try {
          const response = await api.search(query, scope, controller.signal, 20, 1, true);
          if (controller.signal.aborted) return;
          setResults((prev) => mergeSearchResults(prev, response.results));
          if (response.warning) setError(response.warning);
          setOpen(true);
        } catch {
          // быстрый список уже показан — ошибка уточнения не критична
        }
      };
      void load();
    }, 350);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [query, scope]);

  const openTitle = (card: Card) => {
    setOpen(false);
    navigate(`/title/${card.tmdb_id}?type=${card.media_type === "tv" ? "tv" : "movie"}`);
  };

  const showAll = () => {
    setOpen(false);
    navigate(`/search?q=${encodeURIComponent(query.trim())}&scope=${scope}`);
  };

  return (
    <div className="search-panel" ref={box}>
      <div className="search-row">
        <input
          className="input search-input"
          type="search"
          value={query}
          placeholder="Найти фильм или сериал"
          onChange={(event) => setQuery(event.target.value)}
          onFocus={() => results.length && setOpen(true)}
          aria-label="Глобальный поиск"
        />
        <div className="scope-toggle" role="group" aria-label="Область поиска">
          <button
            type="button"
            className={scope === "library" ? "active" : ""}
            onClick={() => setScope("library")}
          >
            В медиатеке
          </button>
          <button
            type="button"
            className={scope === "all" ? "active" : ""}
            onClick={() => setScope("all")}
          >
            Везде
          </button>
        </div>
      </div>

      {open && query.trim().length >= 2 && (
        <div className="search-dropdown">
          {loading && <div className="search-state">Ищем…</div>}
          {!loading && error && <div className="search-state search-warning">{error}</div>}
          {!loading && !results.length && <div className="search-state">Ничего не найдено</div>}
          <ul>
            {results.map((card) => (
              <li key={`${card.tmdb_id}-${card.source}`}>
                <button
                  type="button"
                  className="search-result"
                  onClick={() => openTitle(card)}
                  onMouseEnter={() =>
                    prefetchTitle(card.tmdb_id, card.media_type === "tv" ? "tv" : "movie")
                  }
                  onFocus={() =>
                    prefetchTitle(card.tmdb_id, card.media_type === "tv" ? "tv" : "movie")
                  }
                >
                  {cardPoster(card) ? (
                    <img className="thumb" src={cardPoster(card) as string} alt="" loading="lazy" />
                  ) : (
                    <div className="thumb thumb-empty" />
                  )}
                  <div className="result-body">
                    <div className="result-title">
                      <strong>{card.title}</strong>
                      <span className="muted">{card.year ?? ""}</span>
                    </div>
                    <div className="result-meta">
                      <StatusBadge status={card.status} />
                      {card.media_type === "tv" && (
                        <span className="badge badge-quality">сериал</span>
                      )}
                      {card.library_quality && (
                        <span className="badge badge-quality">{card.library_quality}</span>
                      )}
                      {card.rating != null && (
                        <span className="result-rating">★ {card.rating.toFixed(1)}</span>
                      )}
                      <span className="muted">
                        {card.source === "library" ? "медиатека" : "TMDb"}
                      </span>
                    </div>
                  </div>
                  <span className="search-chevron" aria-hidden>
                    ›
                  </span>
                </button>
              </li>
            ))}
          </ul>
          {results.length > 0 && (
            <button type="button" className="search-all" onClick={showAll}>
              Показать все результаты →
            </button>
          )}
        </div>
      )}
    </div>
  );
}
