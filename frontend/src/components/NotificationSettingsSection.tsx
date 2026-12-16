import { useEffect, useState } from "react";
import { api } from "../api";
import type { NotificationSettings } from "../types";

export default function NotificationSettingsSection() {
  const [state, setState] = useState<NotificationSettings | null>(null);
  const [token, setToken] = useState("");
  const [adminIds, setAdminIds] = useState("");
  const [myChatId, setMyChatId] = useState("");
  const [enabled, setEnabled] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);

  useEffect(() => {
    api
      .notificationSettings()
      .then((loaded) => {
        setState(loaded);
        setAdminIds(loaded.admin_chat_ids);
        setMyChatId(loaded.my_chat_id);
        setEnabled(loaded.enabled);
      })
      .catch(() => setState(null));
  }, []);

  const save = async () => {
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      const body: {
        token?: string;
        chat_ids?: string;
        my_chat_id?: string;
        enabled?: boolean;
      } = {
        chat_ids: adminIds.trim(),
        my_chat_id: myChatId.trim(),
        enabled,
      };
      if (token.trim()) body.token = token.trim();
      const saved = await api.updateNotificationSettings(body);
      setState(saved);
      setToken("");
      setMessage("Сохранено");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Не удалось сохранить");
    } finally {
      setBusy(false);
    }
  };

  const fetchChatId = async () => {
    setBusy(true);
    setError(null);
    try {
      const result = await api.telegramChatId();
      setMyChatId(result.chat_id);
      setMessage(`chat id: ${result.chat_id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Не удалось получить chat id");
    } finally {
      setBusy(false);
    }
  };

  const test = async () => {
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      const result = await api.testNotifications();
      setMessage(
        result.photo
          ? "Тестовое сообщение с обложкой отправлено"
          : "Тестовое сообщение отправлено (без обложки)",
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : "Telegram недоступен");
    } finally {
      setBusy(false);
    }
  };

  if (!state) return null;

  return (
    <div className="download-card">
      <label className="download-option">
        <input
          type="checkbox"
          checked={enabled}
          onChange={() => setEnabled((value) => !value)}
        />
        присылать уведомления в Telegram
      </label>

      <div className="download-block">
        <span className="muted">Токен бота</span>
        <input
          className="input"
          type="password"
          value={token}
          placeholder={state.token_set ? state.token_masked : "123456:ABC…"}
          onChange={(event) => setToken(event.target.value)}
        />
      </div>

      <div className="download-block">
        <span className="muted">Получатели (админы)</span>
        <input
          className="input"
          value={adminIds}
          placeholder="123456789, -1001234567890"
          onChange={(event) => setAdminIds(event.target.value)}
        />
        <p className="hint">
          Несколько chat id через запятую — сюда уходят все уведомления.
          Для группы id начинается с минуса.
        </p>
      </div>

      <div className="download-block">
        <span className="muted">Мой chat id (личные уведомления)</span>
        <div className="download-options">
          <input
            className="input"
            value={myChatId}
            placeholder="например 123456789"
            onChange={(event) => setMyChatId(event.target.value)}
          />
          <button className="btn btn-ghost" onClick={fetchChatId} disabled={busy}>
            Получить chat id
          </button>
        </div>
        <p className="hint">
          Напишите боту любое сообщение, затем нажмите «Получить chat id».
        </p>
      </div>

      {error && <p className="form-error">{error}</p>}
      <div className="settings-actions">
        <button className="btn btn-primary" onClick={save} disabled={busy}>
          {busy ? "Сохраняем…" : "Сохранить"}
        </button>
        <button className="btn btn-ghost" onClick={test} disabled={busy}>
          Проверить
        </button>
        {message && <span className="muted">{message}</span>}
      </div>
    </div>
  );
}
