import { useEffect, useState } from "react";
import { api } from "../api";
import type { IndexerDiagnosticEvent } from "../types";

export default function DownloadsDiagnostics() {
  const [events, setEvents] = useState<IndexerDiagnosticEvent[]>([]);
  const [busy, setBusy] = useState<string | null>(null);

  const load = () => {
    api
      .indexerDiagnostics()
      .then((result) =>
        setEvents(result.events.filter((event) => event.stage !== "search")),
      )
      .catch(() => setEvents([]));
  };

  useEffect(() => {
    load();
  }, []);

  const resolve = async (event: IndexerDiagnosticEvent) => {
    setBusy(event.id);
    try {
      await api.resolveIndexerDiagnostic(event.id);
      setEvents((prev) => prev.filter((item) => item.id !== event.id));
    } finally {
      setBusy(null);
    }
  };

  if (events.length === 0) return null;

  return (
    <section className="title-section downloads-diagnostics">
      <h2>Почему не скачалось?</h2>
      {events.map((event) => (
        <div className="diagnostic-item" key={event.id}>
          <div className="settings-head">
            <strong>
              {event.title_name || `TMDb ${event.tmdb_id}`} ·{" "}
              {event.recommendation.title}
            </strong>
            <span className="badge badge-danger">
              {event.stage === "download" ? "скачивание" : "импорт"}
            </span>
          </div>
          <p>{event.recommendation.why}</p>
          {event.message && <p className="hint">{event.message}</p>}
          <ul className="diagnostic-actions">
            {event.recommendation.actions.map((action) => (
              <li key={action}>{action}</li>
            ))}
          </ul>
          {event.recommendation.settings.length > 0 && (
            <div className="diagnostic-settings">
              {event.recommendation.settings.map((setting) => (
                <span
                  className="diagnostic-setting"
                  key={`${setting.where}-${setting.name}`}
                >
                  <strong>{setting.where}</strong> · {setting.name} = {setting.value}
                </span>
              ))}
            </div>
          )}
          <div className="settings-actions">
            <button
              className="btn btn-ghost"
              type="button"
              onClick={() => void resolve(event)}
              disabled={busy === event.id}
            >
              Пометить решённым
            </button>
          </div>
        </div>
      ))}
    </section>
  );
}
