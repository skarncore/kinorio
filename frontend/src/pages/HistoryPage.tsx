import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api";
import StatusBadge from "../components/StatusBadge";
import type { HistoryItem } from "../types";

function formatDate(value: string): string {
  try {
    return new Date(value).toLocaleString("ru-RU", {
      day: "2-digit",
      month: "short",
      hour: "2-digit",
      minute: "2-digit",
    });
  } catch {
    return value;
  }
}

const MODE_LABEL: Record<string, string> = {
  genre: "по жанру",
  similar: "похоже на",
};

export default function HistoryPage() {
  const [items, setItems] = useState<HistoryItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api
      .history()
      .then(setItems)
      .catch((err) => setError(err.message || "История недоступна"))
      .finally(() => setLoading(false));
  }, []);

  return (
    <div className="history">
      <div className="page-head">
        <div>
          <p className="eyebrow">Ваши вечера</p>
          <h1>История сессий</h1>
        </div>
        <Link className="btn btn-primary" to="/pick">
          Новый подбор
        </Link>
      </div>

      {loading && (
        <div className="page-center">
          <div className="spinner" />
        </div>
      )}
      {error && <p className="form-error">{error}</p>}

      {!loading && !items.length && (
        <p className="muted">Пока ни одной сессии. Соберите первую тройку на главной.</p>
      )}

      <div className="history-list">
        {items.map((item) => (
          <article key={item.id} className="history-item">
            <div className="history-date">
              <span>{formatDate(item.created_at)}</span>
              <span className="muted">{MODE_LABEL[item.mode] ?? item.mode}</span>
            </div>
            <div className="history-main">
              {item.selected?.poster_url ? (
                <img src={item.selected.poster_url} alt="" />
              ) : (
                <div className="thumb thumb-empty" />
              )}
              <div>
                <h3>{item.selected?.title ?? "Без выбора"}</h3>
                <p className="muted">
                  {item.selected?.year ?? ""} · профиль {item.quality_profile}
                </p>
                <div className="history-badges">
                  <StatusBadge status={item.selected?.status ?? "no_release"} />
                  {item.selected?.library_quality && (
                    <span className="badge badge-quality">{item.selected.library_quality}</span>
                  )}
                  {item.selected?.rating != null && (
                    <span className="result-rating">★ {item.selected.rating.toFixed(1)}</span>
                  )}
                  <span className="muted">{item.cards.length} карточки</span>
                </div>
              </div>
            </div>
            <Link className="btn btn-ghost" to={`/session/${item.id}`}>
              Открыть
            </Link>
          </article>
        ))}
      </div>
    </div>
  );
}
