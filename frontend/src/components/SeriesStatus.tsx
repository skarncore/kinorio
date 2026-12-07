import type { SeriesSeasons } from "../types";

const STATE_LABELS: Record<string, string> = {
  requested: "в очереди",
  searching: "ищем релизы",
  downloading: "скачивается",
  available: "в библиотеке",
};

function humanSize(bytes: number): string {
  if (!bytes) return "0 ГБ";
  const gb = bytes / 1_000_000_000;
  return gb >= 1 ? `${gb.toFixed(1)} ГБ` : `${Math.round(bytes / 1_000_000)} МБ`;
}

function humanSpeed(bytes: number | null): string | null {
  if (!bytes) return null;
  return `${(bytes / 1_000_000).toFixed(1)} МБ/с`;
}

function humanEta(seconds: number | null): string | null {
  if (!seconds) return null;
  if (seconds < 60) return `${seconds} с`;
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `${minutes} мин`;
  const hours = Math.floor(minutes / 60);
  return `${hours} ч ${minutes % 60} мин`;
}

/** Статус загрузки сериала — та же модель, что у фильма. */
export default function SeriesStatus({ view }: { view: SeriesSeasons }) {
  const { totals, queue, state } = view;
  const percent = totals.episodes
    ? Math.round((totals.with_file / totals.episodes) * 100)
    : 0;
  const steps: [string, boolean][] = [
    ["Запрошено", true],
    [
      "Поиск",
      ["searching", "downloading", "available"].includes(state),
    ],
    ["Скачивание", ["downloading", "available"].includes(state)],
    ["В библиотеке", state === "available"],
  ];
  const speed = humanSpeed(queue.speed);
  const eta = humanEta(queue.eta_seconds);

  return (
    <div className="request-progress title-progress">
      <div className="workflow">
        {steps.map(([label, active]) => (
          <span key={label} className={`workflow-step ${active ? "active" : ""}`}>
            {label}
          </span>
        ))}
      </div>
      <div className="progress-bar">
        <div className="progress-fill" style={{ width: `${percent}%` }} />
      </div>
      <div className="request-progress-meta">
        <span>{percent}%</span>
        <span>
          {totals.with_file} из {totals.episodes || "?"} серий
        </span>
        {totals.size_bytes > 0 && <span>{humanSize(totals.size_bytes)}</span>}
        {speed && <span>{speed}</span>}
        {eta && <span>осталось {eta}</span>}
        {!queue.count && <span>{STATE_LABELS[state] ?? state}</span>}
        {queue.count > 0 && <span>загрузок: {queue.count}</span>}
      </div>
    </div>
  );
}
