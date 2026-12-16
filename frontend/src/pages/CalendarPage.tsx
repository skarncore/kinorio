import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../api";
import type { CalendarItem } from "../types";

const MONTHS = [
  "Январь",
  "Февраль",
  "Март",
  "Апрель",
  "Май",
  "Июнь",
  "Июль",
  "Август",
  "Сентябрь",
  "Октябрь",
  "Ноябрь",
  "Декабрь",
];

const MONTHS_SHORT = [
  "янв",
  "фев",
  "мар",
  "апр",
  "мая",
  "июн",
  "июл",
  "авг",
  "сен",
  "окт",
  "ноя",
  "дек",
];

type Filter = "all" | "movie" | "tv";

const FILTERS: { id: Filter; label: string }[] = [
  { id: "all", label: "Всё" },
  { id: "movie", label: "Фильмы" },
  { id: "tv", label: "Сериалы" },
];

function parseDate(value: string): Date {
  return new Date(`${value}T00:00:00`);
}



export default function CalendarPage() {
  const navigate = useNavigate();
  const [filter, setFilter] = useState<Filter>("all");
  const [items, setItems] = useState<CalendarItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setLoading(true);
    setError(null);
    api
      .calendar(filter, 365, 60)
      .then(setItems)
      .catch((err) => setError(err.message || "Календарь недоступен"))
      .finally(() => setLoading(false));
  }, [filter]);

  const groups = useMemo(() => {
    const map = new Map<string, { label: string; items: CalendarItem[] }>();
    for (const item of items) {
      const date = parseDate(item.release_date);
      if (Number.isNaN(date.getTime())) continue;
      const key = `${date.getFullYear()}-${date.getMonth()}`;
      const group = map.get(key) ?? {
        label: `${MONTHS[date.getMonth()]} ${date.getFullYear()}`,
        items: [],
      };
      group.items.push(item);
      map.set(key, group);
    }
    return [...map.values()];
  }, [items]);

  return (
    <div className="calendar-page">
      <div className="page-head">
        <div>
          <p className="eyebrow">Что скоро выйдет</p>
          <h1>Календарь релизов</h1>
          <p className="muted">
            Премьеры с прошлой недели и вперёд — фильмы и сериалы по датам выхода.
          </p>
        </div>
        <div className="head-actions">
          <div className="segmented" role="group" aria-label="Тип">
            {FILTERS.map((option) => (
              <button
                key={option.id}
                type="button"
                className={filter === option.id ? "selected" : ""}
                aria-pressed={filter === option.id}
                onClick={() => setFilter(option.id)}
              >
                {option.label}
              </button>
            ))}
          </div>
        </div>
      </div>

      {loading && (
        <div className="page-center">
          <div className="spinner" />
          <p>Загружаем премьеры…</p>
        </div>
      )}
      {error && <p className="form-error">{error}</p>}

      {!loading && !error && !groups.length && (
        <p className="muted">Ближайших премьер не нашлось.</p>
      )}

      {groups.map((group) => (
        <section className="calendar-month" key={group.label}>
          <div className="calendar-month-head">
            <h2>{group.label}</h2>
            <span className="muted">
              {group.items.length}{" "}
              {group.items.length === 1 ? "премьера" : "премьер"}
            </span>
          </div>
          <div className="calendar-cards">
            {group.items.map((item) => {
              const date = parseDate(item.release_date);
              const typeLabel = item.media_type === "tv" ? "Сериал" : "Фильм";
              return (
                <button
                  key={`${item.media_type}-${item.tmdb_id}`}
                  type="button"
                  className={`calendar-tile calendar-tile-${item.media_type}`}
                  title={item.overview || undefined}
                  onClick={() => navigate(`/title/${item.tmdb_id}?type=${item.media_type}`)}
                >
                  <span className="calendar-tile-head">
                    <span className="calendar-tile-date">
                      {date.getDate()} {MONTHS_SHORT[date.getMonth()]}
                    </span>
                    <span className={`badge badge-type badge-type-${item.media_type}`}>
                      {typeLabel}
                    </span>
                  </span>
                  <span className="calendar-tile-poster">
                    {item.poster_url ? (
                      <img src={item.poster_url} alt="" loading="lazy" />
                    ) : (
                      <span className="thumb-empty" />
                    )}
                    {item.can_request && (
                      <span className="calendar-released">Уже вышел</span>
                    )}
                  </span>
                  <span className="calendar-tile-body">
                    <strong>{item.title}</strong>
                    <span className="muted">
                      {item.year ?? ""}
                      {item.rating != null ? ` · ★ ${item.rating.toFixed(1)}` : ""}
                    </span>
                  </span>
                </button>
              );
            })}
          </div>
        </section>
      ))}
    </div>
  );
}
