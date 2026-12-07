import { useEffect, useState } from "react";
import { api } from "../api";
import {
  applyScale,
  applyTextSize,
  localScale,
  localTextSize,
  rememberLocally,
} from "../uiScale";
import type { TextSize, UiScale } from "../uiScale";
import DownloadSettingsSection from "../components/DownloadSettingsSection";
import NotificationSettingsSection from "../components/NotificationSettingsSection";
import { DESIGNS } from "../designs/registry";
import { useDesign } from "../designs/DesignProvider";
import type {
  IndexerAuth,
  IndexerWatch,
  WebAuth,
  IptvCheckState,
  IptvSettings,
  JellyfinUsers,
  ReleaseCheckState,
  ServiceChecks,
  ServiceSettings,
  SettingsOut,
} from "../types";

interface Draft {
  url: string;
  key: string;
}

function formatMoment(value: string | null | undefined): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return date.toLocaleString("ru-RU", {
    day: "numeric",
    month: "long",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export default function SettingsPage() {
  const { design, setDesign } = useDesign();
  const [data, setData] = useState<SettingsOut | null>(null);
  const [indexers, setIndexers] = useState<IndexerAuth[]>([]);
  const [indexerDrafts, setIndexerDrafts] = useState<
    Record<number, { username: string; password: string; enable: boolean }>
  >({});
  const [savingIndexer, setSavingIndexer] = useState<number | null>(null);
  const [releaseCheck, setReleaseCheck] = useState<ReleaseCheckState | null>(null);
  const [startingCheck, setStartingCheck] = useState(false);
  const [scheduleDraft, setScheduleDraft] = useState("");
  const [savingSchedule, setSavingSchedule] = useState(false);
  const [iptv, setIptv] = useState<IptvSettings | null>(null);
  const [iptvDraft, setIptvDraft] = useState({
    playlist_url: "",
    epg_url: "",
    catalog_enabled: true,
  });
  const [savingIptv, setSavingIptv] = useState(false);
  const [iptvCheck, setIptvCheck] = useState<IptvCheckState | null>(null);
  const [startingIptvCheck, setStartingIptvCheck] = useState(false);
  const [confirmLibrary, setConfirmLibrary] = useState(false);
  const [refreshingLibrary, setRefreshingLibrary] = useState(false);
  const [drafts, setDrafts] = useState<Record<string, Draft>>({});
  const [saving, setSaving] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [toast, setToast] = useState<string | null>(null);
  const [jellyfinUsers, setJellyfinUsers] = useState<JellyfinUsers | null>(null);
  const [webAuth, setWebAuthState] = useState<WebAuth | null>(null);
  const [watch, setWatch] = useState<IndexerWatch | null>(null);
  const [watchBusy, setWatchBusy] = useState(false);
  const [watchDays, setWatchDays] = useState(7);
  const [authUser, setAuthUser] = useState("");
  const [authPassword, setAuthPassword] = useState("");
  const [authBusy, setAuthBusy] = useState(false);

  useEffect(() => {
    api
      .indexerWatch(7)
      .then(setWatch)
      .catch(() => setWatch(null));
    api
      .webAuth()
      .then((data) => {
        setWebAuthState(data);
        setAuthUser(data.username);
      })
      .catch(() => setWebAuthState(null));
    api
      .jellyfinUsers()
      .then(setJellyfinUsers)
      .catch(() => setJellyfinUsers(null));
  }, []);

  const refreshWatch = async (days = watchDays) => {
    try {
      setWatch(await api.indexerWatch(days));
    } catch {
      /* ignore */
    }
  };

  const checkIndexerNow = async () => {
    setWatchBusy(true);
    setError(null);
    try {
      const result = await api.checkIndexer();
      setToast(
        result.ok
          ? "Индексатор доступен"
          : `Индексатор недоступен: ${result.message || "ошибка"}`,
      );
      await refreshWatch();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Проверка не удалась");
    } finally {
      setWatchBusy(false);
    }
  };

  const saveWatchSchedule = async () => {
    if (!watch) return;
    setWatchBusy(true);
    setError(null);
    try {
      setWatch(
        await api.setIndexerSchedule({
          enabled: watch.schedule.enabled,
          start: watch.schedule.start,
          end: watch.schedule.end,
        }),
      );
      setToast("Расписание сохранено");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Не удалось сохранить расписание");
    } finally {
      setWatchBusy(false);
    }
  };

  const saveWebAuth = async (password?: string) => {
    setAuthBusy(true);
    setError(null);
    try {
      const updated = await api.setWebAuth({
        username: authUser.trim(),
        ...(password !== undefined ? { password } : {}),
      });
      setWebAuthState(updated);
      setAuthPassword("");
      setToast(
        updated.enabled
          ? "Пароль включён: при доступе по сети браузер попросит логин"
          : "Пароль отключён",
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : "Не удалось сохранить пароль");
    } finally {
      setAuthBusy(false);
    }
  };

  const changeJellyfinUser = async (userId: string) => {
    try {
      setJellyfinUsers(await api.setJellyfinUser(userId));
      setToast("Пользователь Jellyfin для статусов сохранён");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Не удалось сохранить пользователя");
    }
  };

  const apply = (payload: SettingsOut) => {
    setData(payload);
    setDrafts(
      Object.fromEntries(
        payload.services.map((service) => [service.id, { url: service.url, key: "" }]),
      ),
    );
  };

  // PATCH больше не возвращает media: обновляем сервисы сразу, пути — отдельно
  const applyPatched = (payload: { services: SettingsOut["services"] }) => {
    setData((prev) => (prev ? { ...prev, services: payload.services } : prev));
    setDrafts(
      Object.fromEntries(
        payload.services.map((service) => [service.id, { url: service.url, key: "" }]),
      ),
    );
  };

  const applyIndexers = (items: IndexerAuth[]) => {
    setIndexers(items);
    setIndexerDrafts(
      Object.fromEntries(
        items.map((item) => [
          item.id,
          { username: item.username, password: "", enable: item.enable },
        ]),
      ),
    );
  };

  useEffect(() => {
    api
      .settings()
      .then(apply)
      .catch((err) => setError(err.message || "Настройки недоступны"));
    api
      .indexers()
      .then(applyIndexers)
      .catch(() => setIndexers([]));
    api
      .iptvSettings()
      .then((payload) => {
        setIptv(payload);
        setIptvDraft({
          playlist_url: payload.playlist_url,
          epg_url: payload.epg_url,
          catalog_enabled: payload.catalog_enabled,
        });
      })
      .catch(() => setIptv(null));
    void loadReleaseCheck();
    void loadIptvCheck();
    const timer = window.setInterval(() => void loadReleaseCheck(), 4000);
    return () => window.clearInterval(timer);
  }, []);

  const loadReleaseCheck = async () => {
    try {
      const next = await api.releaseCheck();
      setReleaseCheck(next);
      setScheduleDraft((prev) => prev || next.schedule_time);
    } catch {
      /* состояние покажем как «неизвестно» */
    }
  };

  const saveSchedule = async () => {
    if (!scheduleDraft) return;
    setSavingSchedule(true);
    setError(null);
    try {
      const next = await api.updateReleaseSchedule(scheduleDraft);
      setReleaseCheck(next);
      setScheduleDraft(next.schedule_time);
      setToast(`Время запуска: ${next.schedule_time} (Москва)`);
      window.setTimeout(() => setToast(null), 2500);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Не удалось сохранить время");
    } finally {
      setSavingSchedule(false);
    }
  };

  const refreshLibrary = async () => {
    setRefreshingLibrary(true);
    setError(null);
    try {
      await api.refreshLibrary();
      setConfirmLibrary(false);
      setToast("Jellyfin запустил сканирование библиотеки");
      window.setTimeout(() => setToast(null), 3000);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Не удалось запустить сканирование");
    } finally {
      setRefreshingLibrary(false);
    }
  };

  const loadIptvCheck = async () => {
    try {
      setIptvCheck(await api.iptvCheck());
    } catch {
      /* ignore */
    }
  };

  const startIptvCheck = async () => {
    setStartingIptvCheck(true);
    setError(null);
    try {
      setIptvCheck(await api.startIptvCheck());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Не удалось запустить проверку");
    } finally {
      setStartingIptvCheck(false);
    }
  };

  const saveIptv = async () => {
    setSavingIptv(true);
    setError(null);
    try {
      const payload = await api.updateIptvSettings(iptvDraft);
      setIptv(payload);
      setToast("Телевидение: сохранено");
      window.setTimeout(() => setToast(null), 2500);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Не удалось сохранить IPTV");
    } finally {
      setSavingIptv(false);
    }
  };

  const startReleaseCheck = async () => {
    setStartingCheck(true);
    setError(null);
    try {
      setReleaseCheck(await api.startReleaseCheck());
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Не удалось запустить переиндексацию",
      );
    } finally {
      setStartingCheck(false);
    }
  };

  const update = (service: ServiceSettings, patch: Partial<Draft>) => {
    setDrafts((prev) => ({
      ...prev,
      [service.id]: { ...(prev[service.id] || { url: service.url, key: "" }), ...patch },
    }));
  };

  const saveIndexer = async (indexer: IndexerAuth) => {
    const draft = indexerDrafts[indexer.id];
    if (!draft) return;
    setSavingIndexer(indexer.id);
    setError(null);
    try {
      const updated = await api.updateIndexer(indexer.id, {
        username: draft.username,
        password: draft.password || undefined,
        enable: draft.enable,
      });
      setIndexers((prev) =>
        prev.map((item) => (item.id === updated.id ? updated : item)),
      );
      setIndexerDrafts((prev) => ({
        ...prev,
        [updated.id]: { username: updated.username, password: "", enable: updated.enable },
      }));
      setToast(`${indexer.name}: сохранено`);
      window.setTimeout(() => setToast(null), 2500);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Не удалось сохранить индексатор");
    } finally {
      setSavingIndexer(null);
    }
  };

  const save = async (service: ServiceSettings) => {
    const draft = drafts[service.id];
    if (!draft) return;
    setSaving(service.id);
    setError(null);
    try {
      const payload = await api.updateService(service.id, {
        url: draft.url.trim() || undefined,
        api_key: draft.key.trim() || undefined,
      });
      applyPatched(payload);
      setToast(`${service.name}: сохранено`);
      window.setTimeout(() => setToast(null), 2500);
      api
        .settingsMedia()
        .then((media) => setData((prev) => (prev ? { ...prev, media } : prev)))
        .catch(() => undefined);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Не удалось сохранить");
    } finally {
      setSaving(null);
    }
  };

  return (
    <div className="settings-page">
      <div className="page-head">
        <div>
          <p className="eyebrow">Конфигурация</p>
          <h1>Настройки</h1>
          <p className="muted">
            Ключи хранятся локально в базе Kinorio и перекрывают значения из `.env`.
          </p>
        </div>
        <div className="head-actions">
          <a className="btn btn-primary" href="/api/app/android" download>
            Скачать APK для ТВ
          </a>
        </div>
      </div>

      <ScreenDiagnostics />

      <section className="title-section">
        <h2>Оформление</h2>
        <p className="muted">
          Вариант интерфейса сохраняется в браузере и не влияет на данные и логику.
        </p>
        <div className="design-pick">
          {DESIGNS.map((item) => (
            <button
              key={item.id}
              type="button"
              className={`design-pick-item${item.id === design ? " is-active" : ""}`}
              onClick={() => setDesign(item.id)}
            >
              <span className="design-pick-swatch" style={{ background: item.swatch }} />
              <span>
                <strong>{item.name}</strong>
                <small>{item.tagline}</small>
              </span>
            </button>
          ))}
        </div>
        <p className="muted">
          <a href="/design-lab">Открыть Design Lab</a> — сравнение вариантов и компонентов.
        </p>
      </section>

      <ServiceChecks />

      {error && <p className="form-error">{error}</p>}
      {!data && !error && (
        <div className="page-center">
          <div className="spinner" />
        </div>
      )}

      {data && (
        <>
          <section className="title-section">
            <h2>Сервисы</h2>
            <div className="settings-list">
              {data.services.map((service) => {
                const draft = drafts[service.id] || { url: service.url, key: "" };
                const dirty = draft.url !== service.url || draft.key.trim().length > 0;
                return (
                  <div className="settings-row" key={service.id}>
                    <div className="settings-head">
                      <strong>{service.name}</strong>
                      <span
                        className={`badge ${service.configured ? "badge-quality" : "badge-lang"}`}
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
                    {service.id === "jellyfin" && (
                      <label className="settings-field">
                        <span>Пользователь для статусов просмотра</span>
                        <select
                          className="input"
                          value={jellyfinUsers?.selected ?? ""}
                          onChange={(event) => changeJellyfinUser(event.target.value)}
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
          </section>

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
                    watch?.last?.ok ? "badge-quality" : "badge-danger"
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
                  onClick={checkIndexerNow}
                  disabled={watchBusy}
                >
                  {watchBusy ? "Проверяем…" : "Проверить сейчас"}
                </button>
                <button
                  className="btn btn-primary"
                  onClick={saveWatchSchedule}
                  disabled={watchBusy}
                >
                  Сохранить расписание
                </button>
              </div>
            </div>
          </section>

          <section className="title-section">
            <h2>Доступ по сети</h2>
            <div className="settings-row">
              <div className="settings-head">
                <strong>Пароль</strong>
                <span
                  className={`badge ${webAuth?.enabled ? "badge-quality" : "badge-lang"}`}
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
                    onClick={() => saveWebAuth("")}
                    disabled={authBusy}
                  >
                    Отключить пароль
                  </button>
                )}
                <button
                  className="btn btn-primary"
                  onClick={() => saveWebAuth(authPassword || undefined)}
                  disabled={authBusy}
                >
                  {authBusy ? "Сохраняем…" : "Сохранить"}
                </button>
              </div>
            </div>
          </section>

          {indexers.length > 0 && (
            <section className="title-section">
              <h2>Индексаторы</h2>
              <p className="muted">
                Логины и пароли приватных трекеров. Пароли хранятся в Prowlarr и не
                показываются здесь.
              </p>
              <div className="settings-list">
                {indexers.map((indexer) => {
                  const draft = indexerDrafts[indexer.id] || {
                    username: indexer.username,
                    password: "",
                    enable: indexer.enable,
                  };
                  return (
                    <div className="settings-row" key={indexer.id}>
                      <div className="settings-head">
                        <strong>{indexer.name}</strong>
                        <span className={`badge ${indexer.enable ? "badge-quality" : "badge-lang"}`}>
                          {indexer.enable ? "включён" : "выключен"}
                        </span>
                      </div>
                      <label className="settings-field">
                        <span>Логин</span>
                        <input
                          className="input"
                          value={draft.username}
                          onChange={(event) =>
                            setIndexerDrafts((prev) => ({
                              ...prev,
                              [indexer.id]: { ...draft, username: event.target.value },
                            }))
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
                            indexer.password_set
                              ? "•••••••• — оставьте пустым, чтобы не менять"
                              : "не задан"
                          }
                          onChange={(event) =>
                            setIndexerDrafts((prev) => ({
                              ...prev,
                              [indexer.id]: { ...draft, password: event.target.value },
                            }))
                          }
                          autoComplete="new-password"
                        />
                      </label>
                      <label className="settings-check">
                        <input
                          type="checkbox"
                          checked={draft.enable}
                          onChange={(event) =>
                            setIndexerDrafts((prev) => ({
                              ...prev,
                              [indexer.id]: { ...draft, enable: event.target.checked },
                            }))
                          }
                        />
                        Включить индексатор
                      </label>
                      <div className="settings-actions">
                        <button
                          className="btn btn-primary"
                          onClick={() => saveIndexer(indexer)}
                          disabled={savingIndexer === indexer.id}
                        >
                          {savingIndexer === indexer.id ? "Сохраняем…" : "Сохранить"}
                        </button>
                      </div>
                    </div>
                  );
                })}
              </div>
            </section>
          )}

          <section className="title-section">
            <h2>Телевидение (IPTV)</h2>
            <p className="muted">
              Плейлист провайдера (M3U) и программа передач (XMLTV). Каналы
              играют напрямую в браузере, сервер видео не проксирует.
            </p>
            <div className="settings-row">
              <label className="settings-field">
                <span>Плейлист M3U</span>
                <input
                  className="input"
                  value={iptvDraft.playlist_url}
                  placeholder="https://provider.example/playlist.m3u"
                  onChange={(event) =>
                    setIptvDraft((prev) => ({ ...prev, playlist_url: event.target.value }))
                  }
                />
              </label>
              <label className="settings-field">
                <span>Программа передач (XMLTV)</span>
                <input
                  className="input"
                  value={iptvDraft.epg_url}
                  placeholder="https://provider.example/epg.xml"
                  onChange={(event) =>
                    setIptvDraft((prev) => ({ ...prev, epg_url: event.target.value }))
                  }
                />
              </label>
              <label className="settings-check">
                <input
                  type="checkbox"
                  checked={iptvDraft.catalog_enabled}
                  onChange={(event) =>
                    setIptvDraft((prev) => ({
                      ...prev,
                      catalog_enabled: event.target.checked,
                    }))
                  }
                />
                Показывать каталог iptv-org (открытые ссылки, не проверены)
              </label>
              <div className="settings-actions">
                <button
                  className="btn btn-primary"
                  onClick={saveIptv}
                  disabled={savingIptv}
                >
                  {savingIptv ? "Сохраняем…" : "Сохранить"}
                </button>
              </div>
            </div>
            <p className="hint">
              {iptv?.configured
                ? "Плейлист настроен. Каналы доступны в разделе «ТВ»."
                : "Без плейлиста раздел «ТВ» покажет только подсказку."}
            </p>

            <div className="settings-row recheck-row">
              <div className="settings-head">
                <strong>
                  {iptvCheck?.running
                    ? `Проверка потоков · ${iptvCheck.done} из ${iptvCheck.total}`
                    : "Проверка потоков не выполняется"}
                </strong>
                {iptvCheck?.running && (
                  <span className="badge badge-quality">
                    ок {iptvCheck.ok} · сбоев {iptvCheck.failed}
                  </span>
                )}
              </div>
              {iptvCheck?.running && (
                <div className="recheck-progress">
                  <div className="progress-bar">
                    <div
                      className="progress-fill"
                      style={{
                        width: `${
                          iptvCheck.total
                            ? Math.round((iptvCheck.done / iptvCheck.total) * 100)
                            : 0
                        }%`,
                      }}
                    />
                  </div>
                  {iptvCheck.current && (
                    <span className="muted">сейчас: {iptvCheck.current}</span>
                  )}
                </div>
              )}
              <div className="recheck-dates">
                <span>Запуск: {formatMoment(iptvCheck?.started_at)}</span>
                <span>Завершение: {formatMoment(iptvCheck?.finished_at)}</span>
              </div>
              <p className="hint">
                Проверяет доступность и реальное качество каждого потока раз в
                6 часов. Пауза 3–6 секунд между запросами, проход занимает
                около 35–40 минут. Поток скрывается после двух неудач подряд,
                каналы остаются в источнике.
              </p>
              <div className="settings-actions">
                <button
                  className="btn btn-ghost"
                  onClick={startIptvCheck}
                  disabled={startingIptvCheck || !!iptvCheck?.running}
                >
                  {iptvCheck?.running
                    ? "Проверка идёт…"
                    : startingIptvCheck
                      ? "Запускаем…"
                      : "Проверить потоки"}
                </button>
              </div>
            </div>
          </section>

          <section className="title-section">
            <h2>Загрузки</h2>
            <p className="muted">
              Что считать подходящим релизом и сколько он может весить.
              Размер считается по выбранным чекбоксам.
            </p>
            <DownloadSettingsSection />
          </section>

          <section className="title-section">
            <h2>Уведомления</h2>
            <p className="muted">
              «Новая серия», «добавлено в медиатеку» и «ошибка» — в приложении и
              в Telegram.
            </p>
            <NotificationSettingsSection />
          </section>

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

          <section className="title-section">
            <h2>Приложение для телевизора</h2>
            <div className="settings-row">
              <div className="settings-head">
                <strong>Android TV</strong>
                <span className="badge badge-quality">APK</span>
              </div>
              <p className="muted">
                Обёртка открывает CinePick на приставке без браузера: иконка в
                лаунчере, полный экран, управление пультом.
              </p>
              <ol className="muted tv-app-steps">
                <li>Скачайте APK на приставке (или на компьютере и передайте на неё).</li>
                <li>Разрешите установку из неизвестных источников и установите.</li>
                <li>
                  При первом запуске укажите адрес сервера — например,{" "}
                  <code>http://server.local:8000</code>.
                </li>
                <li>Адрес можно сменить клавишей <strong>MENU</strong> на пульте.</li>
              </ol>
              <div className="settings-actions">
                <a className="btn btn-primary" href="/api/app/android">
                  Скачать APK
                </a>
              </div>
            </div>
          </section>

          <section className="title-section">
            <h2>Медиатека</h2>
            <div className="settings-media">
              <div>
                <h3>Jellyfin</h3>
                {data.media.jellyfin.length ? (
                  <ul>
                    {data.media.jellyfin.map((library) => (
                      <li key={`${library.name}-${library.path}`}>
                        <strong>{library.name}</strong>
                        <code>{library.path}</code>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="muted">Библиотеки не найдены.</p>
                )}
              </div>
              <div>
                <h3>Radarr</h3>
                {data.media.radarr_roots.length ? (
                  <ul>
                    {data.media.radarr_roots.map((root) => (
                      <li key={root}>
                        <code>{root}</code>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="muted">Пути не заданы.</p>
                )}
              </div>
              <div>
                <h3>Sonarr</h3>
                {data.media.sonarr_roots.length ? (
                  <ul>
                    {data.media.sonarr_roots.map((root) => (
                      <li key={root}>
                        <code>{root}</code>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="muted">Пути не заданы.</p>
                )}
              </div>
            </div>
            <p className="muted">
              Пути задаются в Radarr, Sonarr и Jellyfin; здесь они только показываются.
            </p>
            <div className="library-refresh">
              <div>
                <strong>Обновление медиатеки</strong>
                <p className="muted">
                  Jellyfin сам сканирует папки раз в 12 часов; CinePick держит
                  список 5 минут. Если удалили фильм — запустите проверку вручную.
                </p>
              </div>
              {confirmLibrary ? (
                <div className="library-refresh-confirm">
                  <span>Пересканировать библиотеку сейчас?</span>
                  <button
                    className="btn btn-primary"
                    onClick={refreshLibrary}
                    disabled={refreshingLibrary}
                  >
                    {refreshingLibrary ? "Запускаем…" : "Да, обновить"}
                  </button>
                  <button
                    className="btn btn-ghost"
                    onClick={() => setConfirmLibrary(false)}
                    disabled={refreshingLibrary}
                  >
                    Отмена
                  </button>
                </div>
              ) : (
                <button
                  className="btn btn-ghost"
                  onClick={() => setConfirmLibrary(true)}
                >
                  Обновить медиатеку
                </button>
              )}
            </div>
          </section>

        </>
      )}

      {toast && <div className="toast">{toast}</div>}
    </div>
  );
}

/** Параметры экрана: нужны, чтобы проверить масштаб и WebView на ТВ. */
const UI_SCALES = [
  { id: "compact", label: "Компактный", factor: "0.5" },
  { id: "normal", label: "Обычный", factor: "1" },
  { id: "medium", label: "Средний", factor: "0.75" },
] as const;


const TEXT_SIZES = [
  { id: "small", label: "Мелкий", factor: "22" },
  { id: "normal", label: "Обычный", factor: "24" },
  { id: "large", label: "Крупный", factor: "26" },
  { id: "xlarge", label: "Очень крупный", factor: "28" },
  { id: "xxlarge", label: "Максимальный", factor: "30" },
] as const;


function ServiceChecks() {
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

function ScreenDiagnostics() {
  const [scale, setScale] = useState<UiScale>(
    () =>
      localScale() ??
      (document.documentElement.dataset.scale as UiScale) ??
      "normal",
  );

  useEffect(() => {
    // серверное значение — общее для устройств; локальный выбор важнее
    api
      .uiSettings()
      .then((value) => {
        if (!localScale()) {
          applyScale(value.scale);
          setScale(value.scale);
        }
        if (!localTextSize()) {
          applyTextSize(value.text_size);
          setTextSize(value.text_size);
        }
      })
      .catch(() => undefined);
  }, []);

  // выбор применяется только на этом устройстве; «для всех» — отдельно
  const persist = (nextScale: UiScale, nextText: TextSize) => {
    applyScale(nextScale);
    applyTextSize(nextText);
    rememberLocally(nextScale, nextText);
  };

  const shareForAll = () => {
    api
      .setUiSettings({ scale, text_size: textSize })
      .then(() => setShared(true))
      .catch(() => undefined);
  };

  const chooseScale = (value: UiScale) => {
    setScale(value);
    persist(value, textSize);
  };
  const [textSize, setTextSize] = useState<TextSize>(
    () =>
      localTextSize() ??
      (document.documentElement.dataset.text as TextSize) ??
      "normal",
  );
  const chooseTextSize = (value: TextSize) => {
    setTextSize(value);
    persist(scale, value);
  };
  const [shared, setShared] = useState(false);
  const [db, setDb] = useState<{
    queries: number;
    slow: number;
    locked: number;
    max_ms: number;
    file_bytes?: number | null;
  } | null>(null);
  useEffect(() => {
    api.dbStats().then(setDb).catch(() => setDb(null));
  }, []);
  const [size, setSize] = useState({
    width: window.innerWidth,
    height: window.innerHeight,
  });
  useEffect(() => {
    const onResize = () =>
      setSize({ width: window.innerWidth, height: window.innerHeight });
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, []);
  const ua = navigator.userAgent;
  const chrome = /Chrome\/(\d+)/.exec(ua)?.[1] ?? "неизвестно";
  const dvh =
    typeof CSS !== "undefined" && CSS.supports
      ? CSS.supports("height", "100dvh")
      : false;
  return (
    <section className="title-section">
      <h2>Диагностика экрана</h2>
      <p className="muted">
        Значения этого окна: по ним настраивается масштаб интерфейса для 4K и
        проверяется поддержка WebView.
      </p>
      <div className="quality-choice">
        <span className="field-label">Масштаб интерфейса</span>
        <div className="chips">
          {UI_SCALES.map((item) => (
            <button
              key={item.id}
              type="button"
              className={`chip ${scale === item.id ? "selected" : ""}`}
              onClick={() => chooseScale(item.id)}
            >
              {item.label}
              <span className="muted"> {item.factor}</span>
            </button>
          ))}
        </div>
        <p className="muted">
          Сохраняется в этом браузере. «Компактный» — самый плотный,
          «Средний» — промежуточный между обычным и компактным.
        </p>
      </div>
      <div className="quality-choice">
        <span className="field-label">Размер текста</span>
        <div className="chips">
          {TEXT_SIZES.map((item) => (
            <button
              key={item.id}
              type="button"
              className={`chip ${textSize === item.id ? "selected" : ""}`}
              onClick={() => chooseTextSize(item.id)}
            >
              {item.label}
              <span className="muted"> {item.factor}px</span>
            </button>
          ))}
        </div>
        <p className="muted">
          Корневой размер шрифта. Не зависит от плотности: можно выбрать
          плотную сетку и крупный текст одновременно.
        </p>
        <button type="button" className="btn btn-ghost btn-small" onClick={shareForAll}>
          {shared ? "Сохранено для всех устройств" : "Применить для всех устройств"}
        </button>
        <p className="muted">
          По умолчанию выбор действует только в этом браузере. Кнопка выше
          делает его общим для устройств, где ещё не выбирали вручную.
        </p>
      </div>
      <dl className="release-grid">
        <div>
          <dt>Корневой шрифт</dt>
          <dd>
            {getComputedStyle(document.documentElement).fontSize}
            {scale !== "normal" && (
              <span className="muted">
                {" "}
                (на экране{" "}
                {Math.round(
                  parseFloat(
                    getComputedStyle(document.documentElement).fontSize,
                  ) *
                    (parseFloat(getComputedStyle(document.documentElement).zoom) || 1),
                )}
                px)
              </span>
            )}
          </dd>
        </div>
        <div>
          <dt>Viewport</dt>
          <dd>
            {size.width} × {size.height}
          </dd>
        </div>
        <div>
          <dt>Device pixel ratio</dt>
          <dd>{window.devicePixelRatio}</dd>
        </div>
        <div>
          <dt>WebView / Chrome</dt>
          <dd>{chrome}</dd>
        </div>
        <div>
          <dt>100dvh</dt>
          <dd>{dvh ? "поддерживается" : "нет"}</dd>
        </div>
        <div>
          <dt>База данных</dt>
          <dd>
            {db
              ? `${db.queries} запросов · медленных ${db.slow} · locked ${db.locked} · макс ${Math.round(db.max_ms)} мс`
              : "—"}
          </dd>
        </div>
        <div>
          <dt>User-Agent</dt>
          <dd className="diag-ua">{ua}</dd>
        </div>
      </dl>
    </section>
  );
}
