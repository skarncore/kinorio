import { useEffect, useState } from "react";
import { api } from "../api";
import type { IndexerDiagnosticEvent } from "../types";

interface Props {
  tmdbId: number;
  mediaType: "movie" | "tv";
}

export default function TitleDiagnostics({ tmdbId, mediaType }: Props) {
  const [events, setEvents] = useState<IndexerDiagnosticEvent[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = () => {
    api
      .titleDiagnostics(tmdbId, mediaType)
      .then((result) => setEvents(result.events))
      .catch(() => setEvents([]));
  };

  useEffect(() => {
    load();
  }, [tmdbId, mediaType]);

  if (events.length === 0 && !error) return null;

  const retry = async () => {
    setBusy(true);
    setError(null);
    try {
      await api.checkTitle(tmdbId, mediaType);
      window.setTimeout(load, 800);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Повторный поиск не удался");
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="title-diagnostics">
      <h2>Почему не скачалось?</h2>
      {events.map((event) => (
        <div className="diagnostic-item" key={event.id}>
          <strong>{event.recommendation.title}</strong>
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
        </div>
      ))}
      {error && <p className="form-error">{error}</p>}
      <div className="settings-actions">
        <button className="btn btn-ghost" type="button" onClick={retry} disabled={busy}>
          {busy ? "Проверяем…" : "Повторить поиск"}
        </button>
      </div>
    </section>
  );
}
