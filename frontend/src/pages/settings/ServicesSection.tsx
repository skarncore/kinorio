import { useState } from "react";
import { api } from "../../api";
import type { JellyfinUsers, ServiceSettings, SetupReportItem } from "../../types";
import type { Draft } from "./types";

const WEB_SERVICES = new Set(["prowlarr", "radarr", "sonarr", "jellyseerr"]);
const ARR_SERVICES = new Set(["prowlarr", "radarr", "sonarr"]);

interface Props {
  services: ServiceSettings[];
  drafts: Record<string, Draft>;
  saving: string | null;
  update: (service: ServiceSettings, patch: Partial<Draft>) => void;
  save: (service: ServiceSettings) => void;
  jellyfinUsers: JellyfinUsers | null;
  onJellyfinUser: (userId: string) => void;
  onServicesUpdated: (services: ServiceSettings[]) => void;
}

export default function ServicesSection({
  services,
  drafts,
  saving,
  update,
  save,
  jellyfinUsers,
  onJellyfinUser,
  onServicesUpdated,
}: Props) {
  const [revealed, setRevealed] = useState<Record<string, string>>({});
  const [revealError, setRevealError] = useState<string | null>(null);
  const [hooksBusy, setHooksBusy] = useState(false);
  const [hooksMessage, setHooksMessage] = useState<string | null>(null);
  const [arrUser, setArrUser] = useState("cinepick");
  const [arrPass, setArrPass] = useState("");
  const [arrBusy, setArrBusy] = useState(false);
  const [arrItems, setArrItems] = useState<SetupReportItem[] | null>(null);
  const [arrMessage, setArrMessage] = useState<string | null>(null);
  const [arrError, setArrError] = useState<string | null>(null);

  const arrConnected = services.filter(
    (service) => ARR_SERVICES.has(service.id) && service.configured,
  );
  const arrSecured = arrConnected.filter((service) => service.web_auth_enabled);

  const applyArrAuth = async () => {
    setArrBusy(true);
    setArrError(null);
    setArrMessage(null);
    try {
      const result = await api.applyArrAuth({
        username: arrUser.trim() || "cinepick",
        password: arrPass,
      });
      setArrItems(result.items);
      if (result.saved) setArrPass("");
      setArrMessage(
        result.saved
          ? "Вход применён к подключённым *arr."
          : "Вход не включён: проверьте подключённые сервисы.",
      );
      onServicesUpdated(result.services);
    } catch (err) {
      setArrError(
        err instanceof Error ? err.message : "Не удалось включить вход в *arr",
      );
    } finally {
      setArrBusy(false);
    }
  };

  const connectWebhooks = async () => {
    setHooksBusy(true);
    setHooksMessage(null);
    try {
      const { results } = await api.autoWebhooks(window.location.origin);
      const ok = results.filter((item) => item.ok);
      const failed = results.filter((item) => !item.ok);
      const parts: string[] = [];
      if (ok.length) {
        parts.push(`Подключено: ${ok.map((item) => item.service).join(", ")}`);
      }
      if (failed.length) {
        parts.push(
          `Не удалось: ${failed.map((item) => item.service).join(", ")}`,
        );
      }
      setHooksMessage(parts.join(". ") || "Radarr и Sonarr не настроены");
    } catch (err) {
      setHooksMessage(
        err instanceof Error ? err.message : "Не удалось подключить вебхуки",
      );
    } finally {
      setHooksBusy(false);
    }
  };

  const reveal = async (service: ServiceSettings) => {
    setRevealError(null);
    try {
      const { password } = await api.serviceWebPassword(service.id);
      setRevealed((prev) => ({ ...prev, [service.id]: password }));
    } catch (err) {
      setRevealError(
        err instanceof Error ? err.message : "Не удалось показать пароль",
      );
    }
  };

  return (
    <section className="title-section">
      <h2>Сервисы</h2>
      <div className="settings-row">
        <div className="settings-head">
          <strong>Вход в *arr</strong>
          <span
            className={`badge ${
              arrConnected.length > 0 && arrSecured.length === arrConnected.length
                ? "badge-ok"
                : "badge-lang"
            }`}
          >
            {arrConnected.length === 0
              ? "сервисы не подключены"
              : arrSecured.length === arrConnected.length
                ? "вход включён"
                : "вход не включён"}
          </span>
        </div>
        {arrConnected.length === 0 ? (
          <p className="hint">
            Prowlarr, Radarr и Sonarr пока не подключены. После подключения
            отсюда можно включить общий вход для всех сразу.
          </p>
        ) : (
          <>
            <p className="hint">
              Один логин и пароль для Prowlarr, Radarr и Sonarr. Кнопка включает
              Forms-вход через API у подключённых сервисов; пароль хранится
              зашифрованным. Обычное сохранение пароля в карточке сервиса ниже
              вход не меняет.
            </p>
            <p className="hint">
              {arrConnected
                .map(
                  (service) =>
                    `${service.name}: ${
                      service.web_auth_enabled
                        ? "вход включён"
                        : "вход не включён"
                    }`,
                )
                .join(" · ")}
            </p>
            <label className="settings-field">
              <span>Логин администратора</span>
              <input
                className="input"
                value={arrUser}
                onChange={(event) => setArrUser(event.target.value)}
                autoComplete="username"
              />
            </label>
            <label className="settings-field">
              <span>Пароль</span>
              <input
                className="input"
                type="password"
                value={arrPass}
                onChange={(event) => setArrPass(event.target.value)}
                placeholder="не короче 8 символов"
                autoComplete="new-password"
              />
            </label>
            <div className="settings-actions">
              <button
                className="btn btn-primary"
                type="button"
                onClick={() => void applyArrAuth()}
                disabled={arrBusy || arrPass.trim().length < 8}
              >
                {arrBusy ? "Включаем…" : "Включить вход"}
              </button>
            </div>
            {arrItems && (
              <p className="hint">
                {arrItems
                  .map(
                    (item) =>
                      `${item.title}: ${
                        item.status === "ok"
                          ? "готово"
                          : item.status === "skipped"
                            ? "пропущено"
                            : `ошибка${item.message ? ` — ${item.message}` : ""}`
                      }`,
                  )
                  .join(" · ")}
              </p>
            )}
            {arrMessage && <p className="hint">{arrMessage}</p>}
            {arrError && <p className="form-error">{arrError}</p>}
          </>
        )}
      </div>
      <div className="settings-actions">
        <button
          className="btn btn-ghost"
          type="button"
          onClick={() => void connectWebhooks()}
          disabled={hooksBusy}
        >
          {hooksBusy ? "Подключаем…" : "Подключить вебхуки"}
        </button>
      </div>
      <p className="hint">
        Создаёт подключения Radarr и Sonarr к CinePick, чтобы импорт и сбои
        были видны сразу. Необязательно: без них статусы обновляются опросом.
      </p>
      {hooksMessage && <p className="hint">{hooksMessage}</p>}
      <div className="settings-list">
        {services.map((service) => {
          const draft = drafts[service.id] || {
            url: service.url,
            key: "",
            web_username: service.web_username,
            web_password: "",
          };
          const isWeb = WEB_SERVICES.has(service.id);
          const dirty =
            draft.url !== service.url ||
            draft.key.trim().length > 0 ||
            draft.web_username !== service.web_username ||
            draft.web_password.trim().length > 0;
          return (
            <div className="settings-row" key={service.id}>
              <div className="settings-head">
                <strong>{service.name}</strong>
                <span
                  className={`badge ${service.configured ? "badge-ok" : "badge-lang"}`}
                >
                  {service.configured ? "подключён" : "не настроен"}
                </span>
              </div>
              <label className="settings-field">
                <span>Адрес</span>
                <input
                  className="input"
                  value={draft.url}
                  placeholder="http://127.0.0.1:7878"
                  onChange={(event) => update(service, { url: event.target.value })}
                />
              </label>
              <label className="settings-field">
                <span>Ключ</span>
                <input
                  className="input"
                  type="password"
                  value={draft.key}
                  placeholder={
                    service.key_set
                      ? `${service.key_masked} — оставьте пустым, чтобы не менять`
                      : "не задан"
                  }
                  onChange={(event) => update(service, { key: event.target.value })}
                  autoComplete="new-password"
                />
              </label>
              {isWeb && (
                <>
                  <label className="settings-field">
                    <span>Логин веб-интерфейса</span>
                    <input
                      className="input"
                      value={draft.web_username}
                      placeholder="логин для входа в сам сервис"
                      onChange={(event) =>
                        update(service, { web_username: event.target.value })
                      }
                      autoComplete="username"
                    />
                  </label>
                  <label className="settings-field">
                    <span>Пароль веб-интерфейса</span>
                    <input
                      className="input"
                      type="password"
                      value={draft.web_password}
                      placeholder={
                        service.web_password_set
                          ? "•••••••• — оставьте пустым, чтобы не менять"
                          : "не задан"
                      }
                      onChange={(event) =>
                        update(service, { web_password: event.target.value })
                      }
                      autoComplete="new-password"
                    />
                  </label>
                  {service.web_password_set && (
                    <p className="hint">
                      Сохранённый пароль:{" "}
                      <code>
                        {revealed[service.id] ?? service.web_password_masked}
                      </code>{" "}
                      <button
                        className="btn btn-ghost btn-small"
                        type="button"
                        onClick={() =>
                          revealed[service.id]
                            ? setRevealed((prev) => {
                                const next = { ...prev };
                                delete next[service.id];
                                return next;
                              })
                            : reveal(service)
                        }
                      >
                        {revealed[service.id] ? "Скрыть" : "Показать"}
                      </button>
                    </p>
                  )}
                  <p className="hint">
                    {ARR_SERVICES.has(service.id)
                      ? `Логин и пароль хранятся зашифрованными для входа в ${service.name}. Вход через API включается кнопкой в блоке «Вход в *arr» выше.`
                      : `Логин и пароль нужны только для входа в ${service.name}. CinePick хранит их зашифрованными и не использует в API.`}
                    {service.url && (
                      <>
                        {" "}
                        <a href={service.url} target="_blank" rel="noreferrer">
                          Открыть {service.name}
                        </a>
                      </>
                    )}
                  </p>
                </>
              )}
              {service.id === "jellyfin" && (
                <label className="settings-field">
                  <span>Пользователь для статусов просмотра</span>
                  <select
                    className="input"
                    value={jellyfinUsers?.selected ?? ""}
                    onChange={(event) => onJellyfinUser(event.target.value)}
                  >
                    <option value="">Автоматически (администратор)</option>
                    {(jellyfinUsers?.users ?? []).map((user) => (
                      <option key={user.id} value={user.id}>
                        {user.name}
                        {user.is_admin ? " · админ" : ""}
                      </option>
                    ))}
                  </select>
                  <span className="muted">
                    Кружки просмотра и «просмотрено» берутся из этого аккаунта
                    Jellyfin.
                  </span>
                </label>
              )}
              <div className="settings-actions">
                <button
                  className="btn btn-primary"
                  onClick={() => save(service)}
                  disabled={!dirty || saving === service.id}
                >
                  {saving === service.id ? "Сохраняем…" : "Сохранить"}
                </button>
              </div>
            </div>
          );
        })}
      </div>
      {revealError && <p className="form-error">{revealError}</p>}
    </section>
  );
}
