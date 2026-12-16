import { useEffect, useState } from "react";
import { api } from "../../api";
import type { PreviewSettingsState } from "../../types";

function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return "0 Б";
  if (bytes < 1024) return `${Math.round(bytes)} Б`;
  const mb = bytes / (1024 * 1024);
  if (mb < 1024) return `${mb.toFixed(1)} МБ`;
  return `${(mb / 1024).toFixed(2)} ГБ`;
}

export default function PreviewSection() {
  const [state, setState] = useState<PreviewSettingsState | null>(null);
  const [enabled, setEnabled] = useState(true);
  const [maxGb, setMaxGb] = useState("24");
  const [buildTime, setBuildTime] = useState("02:30");
  const [busy, setBusy] = useState(false);
  const [clearing, setClearing] = useState(false);
  const [confirmClear, setConfirmClear] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);

  const apply = (loaded: PreviewSettingsState) => {
    setState(loaded);
    setEnabled(loaded.enabled);
    setMaxGb(String(loaded.max_total_gb));
    setBuildTime(loaded.build_time);
  };

  useEffect(() => {
    api
      .previewSettings()
      .then(apply)
      .catch(() => setState(null));
  }, []);

  const save = async () => {
    setError(null);
    setMessage(null);
    const gb = Number(maxGb.replace(",", "."));
    if (!maxGb.trim() || !Number.isFinite(gb) || gb < 0) {
      setError("Укажите лимит хранения в ГБ (0 — без ограничения)");
      return;
    }
    setBusy(true);
    try {
      const saved = await api.updatePreviewSettings({
        enabled,
        max_total_gb: gb,
        build_time: buildTime,
      });
      apply(saved);
      setMessage("Сохранено");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Не удалось сохранить");
    } finally {
      setBusy(false);
    }
  };

  const clearAll = async () => {
    setClearing(true);
    setError(null);
    setMessage(null);
    try {
      const updated = await api.clearPreviews();
      apply(updated);
      setConfirmClear(false);
      setMessage("Все превью удалены");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Не удалось удалить превью");
    } finally {
      setClearing(false);
    }
  };

  if (!state) {
    return (
      <section className="title-section">
        <h2>Превью</h2>
        <div className="page-center">
          <div className="spinner" />
        </div>
      </section>
    );
  }

  return (
    <section className="title-section">
      <h2>Превью</h2>
      <p className="muted">
        Короткие клипы на странице тайтла. Формируются только для тайтлов
        медиатеки в отдельном preview-контейнере; файлы лежат в
        <code> /data/previews</code>.
      </p>
      <div className="download-card">
        <label className="download-option">
          <input
            type="checkbox"
            checked={enabled}
            onChange={() => setEnabled((value) => !value)}
          />
          формировать превью-клипы
        </label>
        <p className="hint">
          Если выключить, новые клипы не нарезаются, а готовые не показываются
          на страницах тайтлов.
        </p>

        <div className="download-block">
          <span className="muted">Лимит хранения, ГБ (0 — без ограничения)</span>
          <input
            className="input"
            type="number"
            min="0"
            step="1"
            value={maxGb}
            onChange={(event) => setMaxGb(event.target.value)}
          />
          <p className="hint">
            При превышении лимита удаляются самые старые клипы. По умолчанию —
            24 ГБ.
          </p>
        </div>

        <div className="download-block">
          <span className="muted">
            Время ночной сборки · Москва (UTC+3)
          </span>
          <input
            className="input"
            type="time"
            value={buildTime}
            onChange={(event) => setBuildTime(event.target.value)}
          />
          <p className="hint">
            В это время проверяется медиатека и обновляется очередь клипов.
          </p>
        </div>

        <div className="download-block">
          <span className="muted">Занято сейчас</span>
          <strong>
            {formatBytes(state.used_bytes)} · клипов: {state.clips}
          </strong>
        </div>

        {error && <p className="form-error">{error}</p>}
        <div className="settings-actions">
          <button
            className="btn btn-primary"
            onClick={save}
            disabled={busy || clearing}
          >
            {busy ? "Сохраняем…" : "Сохранить"}
          </button>
          {confirmClear ? (
            <>
              <span>
                Удалить все превью? Если формирование включено, они соберутся
                заново в следующую ночную сборку.
              </span>
              <button
                className="btn btn-primary"
                onClick={clearAll}
                disabled={clearing || busy}
              >
                {clearing ? "Удаляем…" : "Да, удалить"}
              </button>
              <button
                className="btn btn-ghost"
                onClick={() => setConfirmClear(false)}
                disabled={clearing}
              >
                Отмена
              </button>
            </>
          ) : (
            <button
              className="btn btn-ghost"
              onClick={() => setConfirmClear(true)}
              disabled={
                clearing || busy || (state.used_bytes === 0 && state.clips === 0)
              }
            >
              Удалить все превью
            </button>
          )}
          {message && <span className="muted">{message}</span>}
        </div>
      </div>
    </section>
  );
}
