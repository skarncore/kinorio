import { useEffect, useState } from "react";
import { api } from "../api";
import { formatMoment } from "../format";
import type { ServiceChecks } from "../types";

export default function ServiceChecksSection() {
  const [data, setData] = useState<ServiceChecks | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = (force = false) => {
    setBusy(true);
    setError(null);
    (force ? api.runServiceChecks() : api.serviceChecks())
      .then(setData)
      .catch((err) =>
        setError(err instanceof Error ? err.message : "Проверка недоступна"),
      )
      .finally(() => setBusy(false));
  };

  useEffect(() => {
    load();
  }, []);

  const rows: Array<[string, ServiceChecks["qbittorrent"]]> = [
    ["qBittorrent", data?.qbittorrent],
    ["Sonarr · episode", data?.sonarr_episode],
  ];

  const status = (ok: boolean | null | undefined) => {
    if (ok === true) return { text: "ок", className: "service-status-ok" };
    if (ok === false) return { text: "ошибка", className: "service-status-error" };
    if (ok === null) return { text: "не настроен", className: "service-status-muted" };
    return { text: "—", className: "service-status-muted" };
  };

  return (
    <section className="title-section">
      <h2>Проверка сервисов</h2>
      <p className="muted">
        qBittorrent (SID и лимиты) и эндпоинт серий Sonarr. Воркер проверяет
        раз в 30 минут, здесь — по кнопке.
      </p>
      <div className="service-checks">
        {rows.map(([label, check]) => {
          const state = status(check?.ok);
          const detail =
            check?.message ||
            (check?.episode
              ? `${check.episode}${check.latency_ms ? ` · ${check.latency_ms} мс` : ""}`
              : check?.latency_ms
                ? `${check.latency_ms} мс`
                : "");
          return (
            <div className="service-check-row" key={label}>
              <span className="service-check-name">{label}</span>
              <span className={`service-check-status ${state.className}`}>
                {state.text}
              </span>
              <span className="service-check-detail muted">{detail}</span>
            </div>
          );
        })}
      </div>
      <div className="service-check-actions">
        <button
          type="button"
          className="btn btn-ghost"
          onClick={() => load(true)}
          disabled={busy}
        >
          {busy ? "Проверяем…" : "Проверить"}
        </button>
        {data?.checked_at && (
          <span className="muted">проверено {formatMoment(data.checked_at)}</span>
        )}
      </div>
      {error && <p className="form-error">{error}</p>}
    </section>
  );
}
