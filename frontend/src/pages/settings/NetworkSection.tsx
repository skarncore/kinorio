import type { Dispatch, SetStateAction } from "react";
import type { WebAuth } from "../../types";

interface Props {
  webAuth: WebAuth | null;
  authUser: string;
  setAuthUser: Dispatch<SetStateAction<string>>;
  authPassword: string;
  setAuthPassword: Dispatch<SetStateAction<string>>;
  authBusy: boolean;
  onSave: (password?: string) => void;
}

export default function NetworkSection({
  webAuth,
  authUser,
  setAuthUser,
  authPassword,
  setAuthPassword,
  authBusy,
  onSave,
}: Props) {
  return (
    <section className="title-section">
      <h2>Доступ по сети</h2>
      <div className="settings-row">
        <div className="settings-head">
          <strong>Пароль</strong>
          <span
            className={`badge ${webAuth?.enabled ? "badge-ok" : "badge-lang"}`}
          >
            {webAuth?.enabled ? "включён" : "выключен"}
          </span>
        </div>
        <label className="settings-field">
          <span>Логин</span>
          <input
            className="input"
            value={authUser}
            onChange={(event) => setAuthUser(event.target.value)}
            autoComplete="username"
          />
        </label>
        <label className="settings-field">
          <span>Пароль</span>
          <input
            className="input"
            type="password"
            value={authPassword}
            placeholder={
              webAuth?.password_set
                ? `${webAuth.password_masked} — оставьте пустым, чтобы не менять`
                : "пусто — доступ без пароля"
            }
            onChange={(event) => setAuthPassword(event.target.value)}
            autoComplete="new-password"
          />
        </label>
        <p className="hint">
          Защищает вход по сети. Локально (127.0.0.1), Torznab-прокси и
          скачивание APK пароль не требуют. Это Basic-авторизация: пароль
          идёт в base64, то есть защита от случайных соседей, а не
          шифрование.
        </p>
        <div className="settings-actions">
          {webAuth?.enabled && (
            <button
              className="btn btn-ghost"
              onClick={() => onSave("")}
              disabled={authBusy}
            >
              Отключить пароль
            </button>
          )}
          <button
            className="btn btn-primary"
            onClick={() => onSave(authPassword || undefined)}
            disabled={authBusy}
          >
            {authBusy ? "Сохраняем…" : "Сохранить"}
          </button>
        </div>
      </div>
    </section>
  );
}
