import type { Dispatch, SetStateAction } from "react";
import { formatMoment } from "../../format";
import type { ReleaseCheckState } from "../../types";

interface Props {
  releaseCheck: ReleaseCheckState | null;
  startingCheck: boolean;
  startReleaseCheck: () => void;
  scheduleDraft: string;
  setScheduleDraft: Dispatch<SetStateAction<string>>;
  savingSchedule: boolean;
  saveSchedule: () => void;
}

export default function ReleaseSection({
  releaseCheck,
  startingCheck,
  startReleaseCheck,
  scheduleDraft,
  setScheduleDraft,
  savingSchedule,
  saveSchedule,
}: Props) {
  return (
    <section className="title-section">
      <h2>Переиндексация релизов</h2>
      <p className="muted">
        Проверяет календарь и тренды напрямую в индексаторах: озвучка,
        качество, сеятели и размер. Между запросами пауза 30–45 секунд,
        поэтому проход занимает 20–40 минут.
      </p>
      <div className="settings-row recheck-row">
        <div className="settings-head">
          <strong>
            {releaseCheck?.running
              ? `Идёт проверка · ${releaseCheck.done} из ${releaseCheck.total}`
              : "Сейчас переиндексация не выполняется"}
          </strong>
          {releaseCheck?.running && (
            <span className="badge badge-quality">
              проверено {releaseCheck.checked}
            </span>
          )}
        </div>

        {releaseCheck?.running && (
          <div className="recheck-progress">
            <div className="progress-bar">
              <div
                className="progress-fill"
                style={{
                  width: `${
                    releaseCheck.total
                      ? Math.round((releaseCheck.done / releaseCheck.total) * 100)
                      : 0
                  }%`,
                }}
              />
            </div>
            {releaseCheck.current && (
              <span className="muted">сейчас: {releaseCheck.current}</span>
            )}
          </div>
        )}

        <div className="recheck-dates">
          <span>
            Последний запуск: {formatMoment(releaseCheck?.started_at)}
          </span>
          <span>
            Завершение: {formatMoment(releaseCheck?.finished_at)}
          </span>
        </div>

        <div className="settings-field">
          <span>Время запуска · Москва (UTC+3)</span>
          <div className="schedule-row">
            <input
              className="input"
              type="time"
              value={scheduleDraft}
              onChange={(event) => setScheduleDraft(event.target.value)}
            />
            <button
              className="btn btn-ghost"
              onClick={saveSchedule}
              disabled={savingSchedule || scheduleDraft === releaseCheck?.schedule_time}
            >
              {savingSchedule ? "Сохраняем…" : "Сохранить время"}
            </button>
          </div>
        </div>

        <div className="settings-actions">
          <button
            className="btn btn-primary"
            onClick={startReleaseCheck}
            disabled={startingCheck || !!releaseCheck?.running}
          >
            {releaseCheck?.running
              ? "Переиндексация идёт…"
              : startingCheck
                ? "Запускаем…"
                : "Переиндексировать сейчас"}
          </button>
        </div>
      </div>
    </section>
  );
}
