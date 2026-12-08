import { useCallback, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../api";
import RatingStars from "../components/RatingStars";
import type { WatchHistoryItem } from "../types";

function formatDate(value: string | null): string {
  if (!value) return "дата неизвестна";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleDateString("ru-RU", {
    day: "2-digit",
    month: "long",
    year: "numeric",
  });
}

function timesLabel(count: number): string {
  const mod10 = count % 10;
  const mod100 = count % 100;
  if (mod10 === 1 && mod100 !== 11) return "раз";
  if (mod10 >= 2 && mod10 <= 4 && (mod100 < 12 || mod100 > 14)) return "раза";
  return "раз";
}

function seasonLabel(item: WatchHistoryItem): string {
  if (item.media_type !== "tv") return "";
  return ` · Сезон ${item.season}`;
}

export default function HistoryPage() {
  const navigate = useNavigate();
  const [items, setItems] = useState<WatchHistoryItem[]>([]);
  const [total, setTotal] = useState(0);
  const [hasMore, setHasMore] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async (offset: number) => {
    setLoading(true);
    setError(null);
    try {
      const page = await api.history(offset);
      setItems((prev) => (offset === 0 ? page.items : [...prev, ...page.items]));
      setTotal(page.total);
      setHasMore(page.has_more);
    } catch (err) {
      setError(err instanceof Error ? err.message : "История недоступна");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load(0);
  }, [load]);

  const rate = async (item: WatchHistoryItem, value: number | null) => {
    setItems((prev) =>
      prev.map((row) =>
        row.tmdb_id === item.tmdb_id &&
        row.media_type === item.media_type &&
        row.season === item.season
          ? { ...row, rating: value }
          : row,
      ),
    );
    try {
      await api.saveRating(item.tmdb_id, item.media_type as "movie" | "tv", item.season, value);
    } catch {
      void load(0);
    }
  };

  return (
    <div className="history-watch">
      <div className="page-head history-watch-head">
        <div>
          <p className="eyebrow">Просмотрено</p>
          <h1>История просмотра</h1>
          <p className="muted">
            Фильмы и сезоны сериалов. Оценки помогают подбирать похожее.
          </p>
        </div>
      </div>

      {error && <p className="form-error">{error}</p>}
      {loading && items.length === 0 && (
        <div className="page-center">
          <div className="spinner" />
        </div>
      )}
      {!loading && items.length === 0 && !error && (
        <p className="muted history-watch-empty">
          Пока ничего не просмотрено. Как только досмотрите фильм или сезон,
          он появится здесь.
        </p>
      )}

      <div className="history-watch-list">
        {items.map((item) => {
          const progress = Math.round(item.progress * 100);
          return (
            <article
              className="history-watch-row"
              key={`${item.tmdb_id}-${item.media_type}-${item.season}`}
            >
              <button
                type="button"
                className="history-watch-poster"
                onClick={() =>
                  navigate(
                    `/title/${item.tmdb_id}?type=${item.media_type === "tv" ? "tv" : "movie"}`,
                  )
                }
              >
                {item.poster_url ? (
                  <img src={item.poster_url} alt="" loading="lazy" />
                ) : (
                  <span className="thumb-empty" />
                )}
              </button>
              <div className="history-watch-body">
                <div>
                  <button
                    type="button"
                    className="history-watch-title"
                    onClick={() =>
                      navigate(
                        `/title/${item.tmdb_id}?type=${item.media_type === "tv" ? "tv" : "movie"}`,
                      )
                    }
                  >
                    {item.title}
                    {seasonLabel(item)}
                  </button>
                  <p className="muted history-watch-meta">
                    {item.year ?? ""}
                    {item.year ? " · " : ""}
                    {item.watched ? "Просмотрено" : "Начато"} ·{" "}
                    {formatDate(
                      item.last_activity_at || item.watched_at || item.last_played_at,
                    )}
                    {item.play_count > 1
                      ? ` · смотрели ${item.play_count} ${timesLabel(item.play_count)}`
                      : ""}
                  </p>
                </div>
                <div className="history-watch-progress">
                  <div className="progress-bar">
                    <div
                      className="progress-fill"
                      style={{ width: `${progress}%` }}
                    />
                  </div>
                  <span className="hint">
                    {item.media_type === "tv" && item.episodes_total
                      ? `${item.episodes_watched ?? 0} из ${item.episodes_total} серий · ${progress}%`
                      : `${progress}%`}
                  </span>
                </div>
              </div>
              <div className="history-watch-rating">
                <RatingStars
                  value={item.rating}
                  onChange={(value) => void rate(item, value)}
                  size="sm"
                />
              </div>
            </article>
          );
        })}
      </div>

      {hasMore && (
        <div className="history-watch-more">
          <button
            className="btn btn-ghost"
            type="button"
            onClick={() => void load(items.length)}
            disabled={loading}
          >
            {loading ? "Загружаем…" : `Показать ещё (${total - items.length})`}
          </button>
        </div>
      )}
    </div>
  );
}
