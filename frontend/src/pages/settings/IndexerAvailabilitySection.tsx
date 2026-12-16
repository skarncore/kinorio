import type { Dispatch, SetStateAction } from "react";
import type { IndexerWatch } from "../../types";

interface Props {
  watch: IndexerWatch | null;
  setWatch: Dispatch<SetStateAction<IndexerWatch | null>>;
  watchBusy: boolean;
  onCheck: () => void;
  onSaveSchedule: () => void;
}

export default function IndexerAvailabilitySection({
  watch,
  setWatch,
  watchBusy,
  onCheck,
  onSaveSchedule,
}: Props) {
  return (
    <section className="title-section">
      <h2>
        Доступность
        {watch?.label ? `: ${watch.label}` : " индексатора"}
      </h2>
      <div className="settings-row">
        <div className="settings-head">
          <strong>Проверка раз в 30 минут</strong>
          <span
            className={`badge ${
              watch?.last?.ok ? "badge-ok" : "badge-danger"
            }`}
          >
            {watch?.last
              ? watch.last.ok
                ? "доступен"
                : "недоступен"
              : "нет данных"}
          </span>
        </div>
        <p className="muted">
          {watch?.last
            ? `Последняя проверка: ${new Date(watch.last.checked_at).toLocaleString("ru-RU")}`
            : "Проверок ещё не было — первая запустится в течение получаса."}
          {watch?.last?.message ? ` · ${watch.last.message}` : ""}
        </p>
        <p className="muted">
          Доступность за 24 часа:{" "}
          {watch?.uptime_24h == null
            ? "—"
            : `${Math.round(watch.uptime_24h * 100)}%`}
          {" · "}за период:{" "}
          {watch?.uptime_period == null
            ? "—"
            : `${Math.round(watch.uptime_period * 100)}%`}
          {watch ? ` (${watch.checks_period} проверок)` : ""}
          {" · "}в Prowlarr:{" "}
          {watch?.enabled == null ? "—" : watch.enabled ? "включён" : "выключен"}
        </p>

        <div className="watch-grid">
          {(watch?.days ?? []).map((day) => (
            <div className="watch-day" key={day.date}>
              <span className="watch-date">
                {new Date(`${day.date}T00:00:00`).toLocaleDateString("ru-RU", {
                  day: "2-digit",
                  month: "2-digit",
                })}
              </span>
              <div className="watch-hours">
                {day.hours.map(([ok, total], hour) => (
                  <span
                    key={hour}
                    className={`watch-cell${
                      total === 0
                        ? ""
                        : ok === total
                          ? " up"
                          : ok > 0
                            ? " partial"
                            : " down"
                    }`}
                    title={`${day.date} ${String(hour).padStart(2, "0")}:00 — ${ok}/${total}`}
                  />
                ))}
              </div>
            </div>
          ))}
        </div>
        <p className="hint">
          Часы слева направо: 00–23. Зелёный — все проверки успешны, красный —
          ни одной, жёлтый — часть.
        </p>

        <div className="watch-schedule">
          <label className="download-option">
            <input
              type="checkbox"
              checked={watch?.schedule.enabled ?? false}
              onChange={(event) =>
                setWatch((prev) =>
                  prev
                    ? {
                        ...prev,
                        schedule: { ...prev.schedule, enabled: event.target.checked },
                      }
                    : prev,
                )
              }
            />
            включать индексатор только в заданные часы
          </label>
          <label className="download-option">
            с
            <select
              className="input"
              value={watch?.schedule.start ?? 0}
              onChange={(event) =>
                setWatch((prev) =>
                  prev
                    ? {
                        ...prev,
                        schedule: {
                          ...prev.schedule,
                          start: Number(event.target.value),
                        },
                      }
                    : prev,
                )
              }
            >
              {Array.from({ length: 24 }, (_, hour) => (
                <option key={hour} value={hour}>
                  {String(hour).padStart(2, "0")}:00
                </option>
              ))}
            </select>
          </label>
          <label className="download-option">
            до
            <select
              className="input"
              value={watch?.schedule.end ?? 24}
              onChange={(event) =>
                setWatch((prev) =>
                  prev
                    ? {
                        ...prev,
                        schedule: {
                          ...prev.schedule,
                          end: Number(event.target.value),
                        },
                      }
                    : prev,
                )
              }
            >
              {Array.from({ length: 24 }, (_, index) => index + 1).map((hour) => (
                <option key={hour} value={hour}>
                  {String(hour).padStart(2, "0")}:00
                </option>
              ))}
            </select>
          </label>
          <span className="muted">
            если «до» меньше «с» — окно через полночь
          </span>
        </div>

        <div className="settings-actions">
          <button
            className="btn btn-ghost"
            onClick={onCheck}
            disabled={watchBusy}
          >
            {watchBusy ? "Проверяем…" : "Проверить сейчас"}
          </button>
          <button
            className="btn btn-primary"
            onClick={onSaveSchedule}
            disabled={watchBusy}
          >
            Сохранить расписание
          </button>
        </div>
      </div>
    </section>
  );
}
