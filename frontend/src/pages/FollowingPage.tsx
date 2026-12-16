import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api";
import type { SeriesFollow } from "../types";

const STATE_LABELS: Record<string, string> = {
  selected: "выбран",
  downloading: "качается",
  downloaded: "скачан",
  deleted: "удалён",
  missing: "не найден",
};

export default function FollowingPage() {
  const [items, setItems] = useState<SeriesFollow[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = async () => {
    try {
      setItems(await api.seriesFollows());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Не удалось загрузить список");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void load();
  }, []);

  const toggle = async (item: SeriesFollow) => {
    try {
      const updated = await api.setSeriesFollow(item.tmdb_id, !item.follow);
      setItems((prev) => prev.map((row) => (row.tmdb_id === updated.tmdb_id ? updated : row)));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Не удалось изменить слежение");
    }
  };

  return (
    <div className="following-page">
      <div className="page-head">
        <div>
          <p className="eyebrow">Сериалы</p>
          <h1>Слежу</h1>
          <p className="muted">
            Новые серии приходят автоматически, старые сезоны можно удалять.
          </p>
        </div>
      </div>

      {loading && (
        <div className="page-center">
          <div className="spinner" />
        </div>
      )}
      {error && <p className="form-error">{error}</p>}

      {!loading && !items.length && (
        <p className="muted">
          Пока пусто — откройте сериал и выберите «Запросить».
        </p>
      )}

      <div className="following-grid">
        {items.map((item) => (
          <div key={item.tmdb_id} className="following-card">
            <strong>{item.title}</strong>
            <span className="muted">
              {item.year ?? ""} · {item.quality === "4k" ? "4K" : item.quality}
              {item.upgrade && item.library_quality
                ? ` · в медиатеке ${item.library_quality}`
                : ""}{" "}
              · {item.follow ? "слежу за новыми" : "слежение выключено"}
            </span>
            <span className="muted">
              {item.seasons.length
                ? item.seasons
                    .map(
                      (season) =>
                        `S${season.season} — ${STATE_LABELS[season.state] ?? season.state}`,
                    )
                    .join(" · ")
                : "сезоны не выбраны"}
            </span>
            <div className="settings-actions">
              <Link className="btn btn-ghost" to={`/title/${item.tmdb_id}?type=tv`}>
                Открыть
              </Link>
              <button className="btn btn-ghost" onClick={() => toggle(item)}>
                {item.follow ? "Не следить" : "Следить"}
              </button>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
