import { useEffect, useState } from "react";
import { api } from "../../api";
import type { QbittorrentSetupState } from "../../types";

export default function QbittorrentSection() {
  const [state, setState] = useState<QbittorrentSetupState | null>(null);
  const [draft, setDraft] = useState({
    url: "",
    username: "",
    password: "",
    download: 0,
    upload: 0,
  });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [warning, setWarning] = useState<string | null>(null);

  const apply = (next: QbittorrentSetupState) => {
    setState(next);
    setDraft({
      url: next.url,
      username: next.username,
      password: "",
      download: Math.round(next.download / 1024),
      upload: Math.round(next.upload / 1024),
    });
  };

  useEffect(() => {
    api
      .qbittorrentSettings()
      .then(apply)
      .catch((err) =>
        setError(err instanceof Error ? err.message : "qBittorrent недоступен"),
      );
  }, []);

  const save = async () => {
    setBusy(true);
    setError(null);
    setWarning(null);
    try {
      const next = await api.updateQbittorrentSettings({
        url: draft.url.trim(),
        username: draft.username.trim(),
        ...(draft.password ? { password: draft.password } : {}),
        download_limit: Math.max(0, Number(draft.download) || 0) * 1024,
        upload_limit: Math.max(0, Number(draft.upload) || 0) * 1024,
      });
      apply(next);
      if (!next.reachable) {
        setWarning(
          `qBittorrent не ответил: ${next.message || "проверьте адрес и логин"}`,
        );
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Не удалось сохранить");
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="title-section">
      <h2>qBittorrent</h2>
      <p className="muted">
        Подключение к торрент-клиенту и глобальные лимиты скорости.
      </p>
      <div className="settings-row">
        <div className="settings-head">
          <strong>Торрент-клиент</strong>
          <span
            className={`badge ${state?.reachable ? "badge-ok" : "badge-lang"}`}
          >
            {state?.reachable ? "на связи" : "нет данных"}
          </span>
        </div>
        <label className="settings-field">
          <span>Адрес</span>
          <input
            className="input"
            value={draft.url}
            placeholder="http://192.0.2.10:8080"
            onChange={(event) =>
              setDraft((prev) => ({ ...prev, url: event.target.value }))
            }
          />
        </label>
        <label className="settings-field">
          <span>Логин</span>
          <input
            className="input"
            value={draft.username}
            onChange={(event) =>
              setDraft((prev) => ({ ...prev, username: event.target.value }))
            }
            autoComplete="username"
          />
        </label>
        <label className="settings-field">
          <span>Пароль</span>
          <input
            className="input"
            type="password"
            value={draft.password}
            placeholder={
              state?.password_set
                ? "•••••••• — оставьте пустым, чтобы не менять"
                : "пароль qBittorrent"
            }
            onChange={(event) =>
              setDraft((prev) => ({ ...prev, password: event.target.value }))
            }
            autoComplete="new-password"
          />
        </label>
        <div className="setup-limits">
          <label className="settings-field">
            <span>Лимит скачивания, КБ/с</span>
            <input
              className="input"
              type="number"
              min={0}
              value={draft.download}
              onChange={(event) =>
                setDraft((prev) => ({
                  ...prev,
                  download: Number(event.target.value),
                }))
              }
            />
          </label>
          <label className="settings-field">
            <span>Лимит отдачи, КБ/с</span>
            <input
              className="input"
              type="number"
              min={0}
              value={draft.upload}
              onChange={(event) =>
                setDraft((prev) => ({
                  ...prev,
                  upload: Number(event.target.value),
                }))
              }
            />
          </label>
        </div>
        <p className="hint">0 — без ограничения. Лимиты применяются сразу.</p>
        <p className="hint">
          Чтобы раздачи были доступны извне, включите в qBittorrent
          «Использовать проброс порта» (UPnP/NAT-PMP) или пробросьте listen-порт
          (по умолчанию 6881) на роутере на IP сервера.
        </p>
        {error && <p className="form-error">{error}</p>}
        {warning && <p className="form-warning">{warning}</p>}
        <div className="settings-actions">
          <button
            className="btn btn-primary"
            type="button"
            onClick={save}
            disabled={
              busy ||
              !draft.url.trim() ||
              !draft.username.trim() ||
              (!draft.password && !state?.password_set)
            }
          >
            {busy ? "Сохраняем…" : "Сохранить"}
          </button>
        </div>
      </div>
    </section>
  );
}
