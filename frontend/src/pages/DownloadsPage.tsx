import { Fragment, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api";
import DownloadsDiagnostics from "../components/DownloadsDiagnostics";
import type { DownloadItem, PendingDownload } from "../types";

/** Ссылка на карточку: tmdb_id есть у фильмов и сериалов из Radarr/Sonarr. */
function titleHref(item: { tmdb_id?: number | null; media_type: string }): string | null {
  if (!item.tmdb_id) return null;
  return `/title/${item.tmdb_id}?type=${item.media_type === "tv" ? "tv" : "movie"}`;
}

/** «3 файла» — чтобы заголовок пакета не врал про количество серий. */
function pluralFiles(count: number): string {
  const mod10 = count % 10;
  const mod100 = count % 100;
  if (mod10 === 1 && mod100 !== 11) return `${count} файл`;
  if (mod10 >= 2 && mod10 <= 4 && (mod100 < 12 || mod100 > 14)) {
    return `${count} файла`;
  }
  return `${count} файлов`;
}

function episodeLabel(season: number, episode: number): string {
  const seasonText = season ? `S${String(season).padStart(2, "0")}` : "S—";
  if (!episode) return `${seasonText} · пакет`;
  return `${seasonText}E${String(episode).padStart(2, "0")}`;
}

export default function DownloadsPage() {
  const [items, setItems] = useState<DownloadItem[]>([]);
  const [pending, setPending] = useState<PendingDownload[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [openEpisodes, setOpenEpisodes] = useState<Record<string, boolean>>({});
  const inFlight = useRef(0);

  const load = async (force = false) => {
    if (inFlight.current > 0 && !force) return;
    inFlight.current += 1;
    try {
      // Активные загрузки и «Ожидают релиза» запрашиваются параллельно,
      // но показываются независимо: pending ходит в Radarr за датами
      // релиза и не должен держать спиннер над уже готовым списком.
      const active = api
        .downloads()
        .then((next) => {
          setItems(next);
          setError(null);
        })
        .catch((err) => {
          setError(err instanceof Error ? err.message : "Загрузки недоступны");
        })
        .finally(() => setLoading(false));
      const waiting = api
        .pendingDownloads()
        .then(setPending)
        .catch(() => undefined);
      await Promise.all([active, waiting]);
    } finally {
      inFlight.current -= 1;
    }
  };

  useEffect(() => {
    const tick = () => {
      if (!document.hidden) void load();
    };
    void load();
    const timer = window.setInterval(tick, 10000);
    document.addEventListener("visibilitychange", tick);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", tick);
    };
  }, []);

  const cancelPending = async (item: PendingDownload) => {
    setBusy(item.id);
    try {
      await api.cancelRequest(item.id);
      await load(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Не удалось отменить заявку");
    } finally {
      setBusy(null);
    }
  };

  const toggle = async (item: DownloadItem) => {
    setBusy(item.id);
    try {
      if (item.paused) await api.startDownload(item.id);
      else await api.stopDownload(item.id);
      await load(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Не удалось изменить загрузку");
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="downloads-page">
      <div className="page-head">
        <div>
          <p className="eyebrow">Очередь</p>
          <h1>Загрузки</h1>
          <p className="muted">
            Активные загрузки Radarr, Sonarr и фильмов из паков. Обновляется
            каждые 10 секунд.
          </p>
        </div>
      </div>

      {loading && (
        <div className="page-center">
          <div className="spinner" />
        </div>
      )}
      {error && <p className="form-error">{error}</p>}

      <DownloadsDiagnostics />

      {pending.length > 0 && (
        <section className="pending-block">
          <div className="pending-head">
            <h2>Ожидают релиза</h2>
            <span className="muted">
              заявки созданы, но в очереди ещё ничего нет
            </span>
          </div>
          <div className="pending-list">
            {pending.map((item) => {
              const cinemas = item.in_cinemas
                ? new Date(item.in_cinemas).toLocaleDateString("ru-RU", {
                    day: "numeric",
                    month: "long",
                  })
                : null;
              const digital = item.digital_release
                ? new Date(item.digital_release).toLocaleDateString("ru-RU", {
                    day: "numeric",
                    month: "long",
                    year: "numeric",
                  })
                : null;
              const note = item.waiting_release
                ? cinemas
                  ? `ждём цифровой релиз · в прокате с ${cinemas}`
                  : "ждём цифровой релиз"
                : item.target === "sonarr"
                  ? "Sonarr ищет релиз серий"
                  : "Radarr ищет релиз";
              return (
                <div className="pending-row" key={item.id}>
                  <span className="download-title">
                    <strong>{titleHref(item) ? <Link to={titleHref(item)!}>{item.title}</Link> : item.title}</strong>
                    <span className="muted">
                      {item.media_type === "tv" ? "сериал" : "фильм"} · {note}
                      {digital ? ` · релиз ${digital}` : ""}
                    </span>
                  </span>
                  <span className="pending-side">
                    <span className="muted">
                      с {new Date(item.since).toLocaleDateString("ru-RU")}
                    </span>
                    <button
                      className="btn btn-ghost btn-small"
                      onClick={() => void cancelPending(item)}
                      disabled={busy === item.id}
                    >
                      {busy === item.id ? "Отменяем…" : "Отменить"}
                    </button>
                  </span>
                </div>
              );
            })}
          </div>
        </section>
      )}

      {!loading && !error && !items.length && !pending.length && (
        <p className="muted">Сейчас ничего не скачивается и не ожидает релиза.</p>
      )}

      {items.length > 0 && (
        <section className="downloads-block">
          <div className="pending-head">
            <h2>Текущие загрузки</h2>
          </div>
          <div className="downloads-list">
          <div className="download-row download-head">
            <span>Название</span>
            <span>Прогресс</span>
            <span>Скачано</span>
            <span>Источник</span>
            <span>Скорость</span>
            <span>Осталось</span>
            <span />
          </div>
          {items.map((item) => {
            const episodes = item.episodes ?? [];
            const expanded = Boolean(openEpisodes[item.id]);
            const label =
              episodes.length > 1
                ? pluralFiles(episodes.length)
                : episodes.length === 1 && episodes[0].episode
                  ? episodeLabel(episodes[0].season, episodes[0].episode)
                  : null;
            return (
            <Fragment key={item.id}>
            <div className="download-row">
              <span className="download-title">
                <strong>{titleHref(item) ? <Link to={titleHref(item)!}>{item.title}</Link> : item.title}</strong>
                <span className="muted">
                  {item.media_type === "tv" ? "сериал" : "фильм"}
                  {item.client ? ` · ${item.client}` : ""}
                  {item.media_type === "tv" && item.season
                    ? ` · S${String(item.season).padStart(2, "0")}`
                    : ""}
                  {item.status === "completed"
                    ? ` · завершено${item.completed_at ? ` ${new Date(item.completed_at).toLocaleDateString("ru-RU")}` : ""}`
                    : item.status === "manual"
                      ? " · нужен ручной импорт"
                      : item.paused
                        ? " · пауза"
                        : ""}
                </span>
                {label && (
                  <button
                    type="button"
                    className="download-episodes-toggle"
                    onClick={() =>
                      setOpenEpisodes((prev) => ({
                        ...prev,
                        [item.id]: !prev[item.id],
                      }))
                    }
                    disabled={episodes.length < 2}
                  >
                    {label}
                    {episodes.length > 1 ? (expanded ? " ▴" : " ▾") : ""}
                  </button>
                )}
              </span>
              <span className="download-progress">
                <span className="progress-bar">
                  <span
                    className="progress-fill"
                    style={{ width: `${Math.round(item.progress * 100)}%` }}
                  />
                </span>
                <span className="muted">{Math.round(item.progress * 100)}%</span>
              </span>
              <span className="muted">
                {item.done_human} из {item.size_human}
              </span>
              <span className="muted">{item.source || "—"}</span>
              <span className="muted">
                {item.paused ? "на паузе" : item.speed_human || "—"}
              </span>
              <span className="muted">
                {item.paused ? "—" : item.eta_human || "—"}
              </span>
              <span className="download-actions">
                {item.status !== "completed" && item.status !== "manual" && (
                  <button
                    type="button"
                    className="btn btn-ghost btn-small"
                    onClick={() => toggle(item)}
                    disabled={busy === item.id}
                  >
                    {busy === item.id ? "…" : item.paused ? "Продолжить" : "Пауза"}
                  </button>
                )}
              </span>
            </div>
            {expanded && episodes.length > 1 && (
              <div className="download-episodes-row">
                {episodes.map((episode, index) => {
                  const percent = Math.round((episode.progress ?? 1) * 100);
                  return (
                    <div
                      className="download-row download-episode-row"
                      key={`${item.id}-${episode.season}-${episode.episode}-${index}`}
                    >
                      <span className="download-title">
                        <strong>
                          {episodeLabel(episode.season, episode.episode)}
                        </strong>
                        <span className="muted">
                          {episode.status === "completed"
                            ? "завершено"
                            : episode.paused
                              ? "на паузе"
                              : ""}
                        </span>
                      </span>
                      <span className="download-progress">
                        <span className="progress-bar">
                          <span
                            className="progress-fill"
                            style={{ width: `${percent}%` }}
                          />
                        </span>
                        <span className="muted">{percent}%</span>
                      </span>
                      <span className="muted">
                        {episode.done_human || episode.size_human || "—"} из{" "}
                        {episode.size_human || "—"}
                      </span>
                      <span className="muted">{episode.source || "—"}</span>
                      <span className="muted">
                        {episode.paused ? "на паузе" : episode.speed_human || "—"}
                      </span>
                      <span className="muted">
                        {episode.paused ? "—" : episode.eta_human || "—"}
                      </span>
                      <span />
                    </div>
                  );
                })}
              </div>
            )}
            </Fragment>
            );
          })}
          </div>
        </section>
      )}
    </div>
  );
}
