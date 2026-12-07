import { useEffect, useMemo, useState } from "react";
import { api, getSetupToken, setSetupToken } from "../api";
import type {
  JellyfinUsers,
  QbittorrentSetupState,
  ServiceSettings,
  SetupState,
} from "../types";

interface Props {
  onDone: () => void;
}

type StepId =
  | "welcome"
  | "tmdb"
  | "jellyfin"
  | "prowlarr"
  | "radarr"
  | "sonarr"
  | "jellyseerr"
  | "qbittorrent"
  | "security"
  | "finish";

interface ServiceStep {
  id: StepId;
  title: string;
  hint: string;
  url: boolean;
  web: boolean;
  keyLabel: string;
  optional: boolean;
}

interface ServiceDraft {
  url: string;
  key: string;
  web_username: string;
  web_password: string;
}

const SERVICE_STEPS: ServiceStep[] = [
  {
    id: "tmdb",
    title: "TMDb",
    hint: "Без TMDb CinePick не работает. Подойдёт API Key (v3) или Read Access Token (v4).",
    url: false,
    web: false,
    keyLabel: "Ключ TMDb",
    optional: false,
  },
  {
    id: "jellyfin",
    title: "Jellyfin",
    hint: "Медиатека, история и воспроизведение. Можно вставить готовый API-ключ (Jellyfin → Dashboard → API Keys) или создать его по логину администратора.",
    url: true,
    web: false,
    keyLabel: "API-ключ Jellyfin",
    optional: true,
  },
  {
    id: "prowlarr",
    title: "Prowlarr",
    hint: "Поиск по индексаторам. API-ключ: Prowlarr → Settings → General → API Key.",
    url: true,
    web: true,
    keyLabel: "API-ключ Prowlarr",
    optional: true,
  },
  {
    id: "radarr",
    title: "Radarr",
    hint: "Заявки на фильмы и профили качества. API-ключ: Settings → General → API Key.",
    url: true,
    web: true,
    keyLabel: "API-ключ Radarr",
    optional: true,
  },
  {
    id: "sonarr",
    title: "Sonarr",
    hint: "Заявки на сериалы и эпизоды. API-ключ: Settings → General → API Key.",
    url: true,
    web: true,
    keyLabel: "API-ключ Sonarr",
    optional: true,
  },
];

const STEP_ORDER: StepId[] = [
  "welcome",
  ...SERVICE_STEPS.map((step) => step.id),
  "qbittorrent",
  "security",
  "finish",
];

function serviceById(state: SetupState, id: string): ServiceSettings | undefined {
  return state.services.find((service) => service.id === id);
}

function stepIndexFrom(value: string | null | undefined): number {
  if (!value) return 0;
  const index = STEP_ORDER.indexOf(value as StepId);
  return index >= 0 ? index : 0;
}

function draftFor(service?: ServiceSettings | null): ServiceDraft {
  return {
    url: service?.url ?? "",
    key: "",
    web_username: service?.web_username ?? "",
    web_password: "",
  };
}

export default function SetupPage({ onDone }: Props) {
  const [state, setState] = useState<SetupState | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [token, setToken] = useState(getSetupToken());
  const [tokenBusy, setTokenBusy] = useState(false);
  const [stepIndex, setStepIndex] = useState(0);
  const [drafts, setDrafts] = useState<Record<string, ServiceDraft>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [warning, setWarning] = useState<string | null>(null);
  const [authUser, setAuthUser] = useState("cinepick");
  const [authPassword, setAuthPassword] = useState("");
  const [authBusy, setAuthBusy] = useState(false);
  const [jellyfinUsers, setJellyfinUsers] = useState<JellyfinUsers | null>(null);
  const [jellyfinBusy, setJellyfinBusy] = useState(false);
  const [jellyfinMode, setJellyfinMode] = useState<"key" | "new">("key");
  const [jellyfinAdminUser, setJellyfinAdminUser] = useState("admin");
  const [jellyfinAdminPass, setJellyfinAdminPass] = useState("");
  const [qbit, setQbit] = useState<QbittorrentSetupState | null>(null);
  const [qbitBusy, setQbitBusy] = useState(false);
  const [qbitDraft, setQbitDraft] = useState({
    url: "",
    username: "",
    password: "",
    download: 0,
    upload: 0,
  });

  const load = () => {
    setLoading(true);
    setLoadError(null);
    api
      .setupState()
      .then((next) => {
        setState(next);
        setStepIndex(stepIndexFrom(next.last_step));
        setDrafts((prev) => {
          const merged = { ...prev };
          for (const service of next.services) {
            merged[service.id] ??= draftFor(service);
          }
          return merged;
        });
      })
      .catch((err) => {
        const message = err instanceof Error ? err.message : String(err);
        setLoadError(message);
      })
      .finally(() => setLoading(false));
  };

  useEffect(() => {
    load();
  }, []);

  const step = STEP_ORDER[stepIndex];
  const serviceStep = SERVICE_STEPS.find((item) => item.id === step);

  useEffect(() => {
    if (step !== "qbittorrent" || qbit) return;
    api
      .setupQbittorrentState()
      .then((state) => {
        setQbit(state);
        setQbitDraft({
          url: state.url,
          username: state.username,
          password: "",
          download: Math.round(state.download / 1024),
          upload: Math.round(state.upload / 1024),
        });
      })
      .catch((err) =>
        setError(err instanceof Error ? err.message : "qBittorrent недоступен"),
      );
  }, [step, qbit]);
  const service = state ? serviceById(state, step) : undefined;

  const draft = useMemo(() => {
    if (!service) return draftFor(null);
    return drafts[service.id] ?? draftFor(service);
  }, [drafts, service]);

  const setDraft = (id: string, patch: Partial<ServiceDraft>) => {
    setDrafts((prev) => ({
      ...prev,
      [id]: { ...(prev[id] ?? draftFor(service)), ...patch },
    }));
    setError(null);
  };

  const goNext = () => {
    setError(null);
    setWarning(null);
    setJellyfinUsers(null);
    setJellyfinMode("key");
    setJellyfinAdminPass("");
    const nextIndex = Math.min(stepIndex + 1, STEP_ORDER.length - 1);
    void api.setupProgress(STEP_ORDER[nextIndex]).catch(() => undefined);
    setStepIndex(nextIndex);
  };
  const goBack = () => {
    setError(null);
    setWarning(null);
    setJellyfinUsers(null);
    setJellyfinMode("key");
    setJellyfinAdminPass("");
    setStepIndex((index) => Math.max(index - 1, 0));
  };

  const saveService = async () => {
    if (!service || !serviceStep) return;
    setBusy(true);
    setError(null);
    setWarning(null);
    try {
      const key = draft.key.trim();
      if (!serviceStep.optional && !key && !service.key_set) {
        setError("Укажите ключ — без него CinePick не заработает");
        return;
      }
      const next = await api.setupService(service.id, {
        ...(serviceStep.url ? { url: draft.url.trim() } : {}),
        ...(key ? { api_key: key } : {}),
        ...(serviceStep.web
          ? {
              web_username: draft.web_username.trim(),
              ...(draft.web_password ? { web_password: draft.web_password } : {}),
            }
          : {}),
      });
      setState(next);
      setDrafts((prev) => ({
        ...prev,
        [service.id]: {
          ...draftFor(serviceById(next, service.id)),
          url: serviceById(next, service.id)?.url ?? draft.url,
        },
      }));
      const check = await api.setupCheck(service.id);
      if (!check.ok) {
        setWarning(`Сервис не ответил: ${check.message}. Сохранить можно, но проверьте адрес и ключ.`);
        return;
      }
      if (service.id === "jellyfin") {
        const users = await api.setupJellyfinUsers().catch(() => null);
        if (users && users.users.length > 0) {
          setJellyfinUsers(users);
          return;
        }
      }
      goNext();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Не удалось сохранить");
    } finally {
      setBusy(false);
    }
  };

  const selectJellyfinUser = async (userId: string) => {
    setJellyfinBusy(true);
    setError(null);
    try {
      setJellyfinUsers(await api.setupJellyfinUser(userId));
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Не удалось сохранить пользователя",
      );
    } finally {
      setJellyfinBusy(false);
    }
  };

  const provisionJellyfin = async () => {
    if (!draft.url.trim()) {
      setError("Укажите адрес Jellyfin");
      return;
    }
    setBusy(true);
    setError(null);
    setWarning(null);
    try {
      const users = await api.setupJellyfinProvision({
        url: draft.url.trim(),
        username: jellyfinAdminUser.trim() || "admin",
        password: jellyfinAdminPass,
      });
      setState(await api.setupState());
      setJellyfinAdminPass("");
      if (users.users.length > 0) {
        setJellyfinUsers(users);
      } else {
        goNext();
      }
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Не удалось создать API-ключ Jellyfin",
      );
    } finally {
      setBusy(false);
    }
  };

  const saveQbittorrent = async () => {
    setQbitBusy(true);
    setError(null);
    setWarning(null);
    try {
      const next = await api.setupQbittorrent({
        url: qbitDraft.url.trim(),
        username: qbitDraft.username.trim(),
        ...(qbitDraft.password ? { password: qbitDraft.password } : {}),
        download_limit: Math.max(0, Number(qbitDraft.download) || 0) * 1024,
        upload_limit: Math.max(0, Number(qbitDraft.upload) || 0) * 1024,
      });
      setQbit(next);
      setQbitDraft({
        url: next.url,
        username: next.username,
        password: "",
        download: Math.round(next.download / 1024),
        upload: Math.round(next.upload / 1024),
      });
      if (!next.reachable) {
        setWarning(
          `qBittorrent не ответил: ${next.message || "проверьте адрес и логин"}`,
        );
        return;
      }
      goNext();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Не удалось сохранить qBittorrent");
    } finally {
      setQbitBusy(false);
    }
  };

  const saveWebAuth = async () => {
    setAuthBusy(true);
    setError(null);
    try {
      const next = await api.setupWebAuth({
        username: authUser.trim() || "cinepick",
        password: authPassword,
      });
      setState(next);
      setAuthPassword("");
      goNext();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Не удалось сохранить пароль");
    } finally {
      setAuthBusy(false);
    }
  };

  const finish = async () => {
    setBusy(true);
    setError(null);
    try {
      const next = await api.completeSetup();
      setState(next);
      setSetupToken("");
      onDone();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Не удалось завершить настройку");
    } finally {
      setBusy(false);
    }
  };

  const applyToken = async () => {
    setTokenBusy(true);
    setLoadError(null);
    setSetupToken(token.trim());
    try {
      const next = await api.setupState();
      setState(next);
      setStepIndex(stepIndexFrom(next.last_step));
      setDrafts((prev) => {
        const merged = { ...prev };
        for (const service of next.services) {
          merged[service.id] ??= draftFor(service);
        }
        return merged;
      });
      setLoadError(null);
    } catch (err) {
      setLoadError(err instanceof Error ? err.message : "Ключ не подошёл");
      setSetupToken("");
    } finally {
      setTokenBusy(false);
    }
  };

  if (loading) {
    return (
      <div className="setup-page">
        <div className="setup-card">
          <div className="page-center">
            <div className="spinner" />
          </div>
        </div>
      </div>
    );
  }

  if (!state) {
    const forbidden = loadError?.includes("Setup") || loadError?.includes("403");
    return (
      <div className="setup-page">
        <div className="setup-card">
          <p className="eyebrow">Первый запуск</p>
          <h1>Подключение к серверу</h1>
          <p className="muted">
            {forbidden
              ? "Сервер закрыт для настройки по сети. Введите bootstrap-ключ из SETUP_TOKEN (.env) или откройте CinePick на самом сервере."
              : loadError || "Сервер не отвечает."}
          </p>
          {forbidden && (
            <>
              <label className="settings-field">
                <span>SETUP_TOKEN</span>
                <input
                  className="input"
                  type="password"
                  value={token}
                  onChange={(event) => setToken(event.target.value)}
                  autoComplete="off"
                />
              </label>
              <div className="settings-actions">
                <button
                  className="btn btn-primary"
                  type="button"
                  onClick={applyToken}
                  disabled={tokenBusy || !token.trim()}
                >
                  {tokenBusy ? "Проверяем…" : "Открыть настройку"}
                </button>
              </div>
            </>
          )}
        </div>
      </div>
    );
  }

  const progress = Math.round(((stepIndex + 1) / STEP_ORDER.length) * 100);
  const isFlowStep = Boolean(serviceStep);
  const currentKeySet = Boolean(service?.key_set);
  const canSave = serviceStep?.optional
    ? true
    : Boolean(draft.key.trim()) || currentKeySet;
  const jellyfinNew =
    service?.id === "jellyfin" && jellyfinMode === "new" && !jellyfinUsers;
  const jellyfinReady = service?.id === "jellyfin" && Boolean(jellyfinUsers);

  return (
    <div className="setup-page">
      <div className="setup-card">
        <p className="eyebrow">Первый запуск · шаг {stepIndex + 1} из {STEP_ORDER.length}</p>
        <div className="setup-progress" aria-hidden="true">
          <span style={{ width: `${progress}%` }} />
        </div>

        {step === "welcome" && (
          <>
            <h1>Настроим CinePick</h1>
            <p className="muted">
              Пять минут — и можно выбирать фильм. Обязателен только ключ TMDb;
              остальные сервисы можно пропустить и подключить позже в настройках.
            </p>
            <ul className="setup-list">
              <li>TMDb — постеры, описания, трейлеры.</li>
              <li>Jellyfin — медиатека и воспроизведение.</li>
              <li>Prowlarr, Radarr, Sonarr — поиск и заявки.</li>
              <li>Пароль — доступ по локальной сети.</li>
            </ul>
            <div className="settings-actions">
              <button className="btn btn-primary" type="button" onClick={goNext}>
                Начать
              </button>
            </div>
          </>
        )}

        {isFlowStep && serviceStep && service && (
          <>
            <h1>{serviceStep.title}</h1>
            <p className="muted">{serviceStep.hint}</p>
            {service.id === "tmdb" && (
              <div className="setup-instructions">
                <ol>
                  <li>
                    Откройте{" "}
                    <a
                      href="https://www.themoviedb.org/settings/api"
                      target="_blank"
                      rel="noreferrer"
                    >
                      themoviedb.org → Settings → API
                    </a>
                    .
                  </li>
                  <li>Скопируйте API Key (v3) или Read Access Token (v4).</li>
                  <li>Ключ бесплатный; новый аккаунт иногда активируется пару минут.</li>
                </ol>
              </div>
            )}
            {service.configured && (
              <div>
                <span className="badge badge-ok">уже подключён</span>
              </div>
            )}
            {serviceStep.url && (
              <label className="settings-field">
                <span>Адрес</span>
                <input
                  className="input"
                  value={draft.url}
                  placeholder="http://192.0.2.10:8080"
                  onChange={(event) => setDraft(service.id, { url: event.target.value })}
                />
              </label>
            )}
            {service.id === "jellyfin" && (
              <div className="settings-actions setup-mode-switch">
                <button
                  className={`btn ${jellyfinMode === "key" ? "btn-primary" : "btn-ghost"}`}
                  type="button"
                  onClick={() => {
                    setJellyfinMode("key");
                    setError(null);
                  }}
                >
                  У меня есть API-ключ
                </button>
                <button
                  className={`btn ${jellyfinMode === "new" ? "btn-primary" : "btn-ghost"}`}
                  type="button"
                  onClick={() => {
                    setJellyfinMode("new");
                    setError(null);
                  }}
                >
                  Jellyfin ещё не настроен
                </button>
              </div>
            )}
            {!(service.id === "jellyfin" && jellyfinMode === "new") && (
              <label className="settings-field">
                <span>{serviceStep.keyLabel}</span>
                <input
                  className="input"
                  type="password"
                  value={draft.key}
                  placeholder={
                    service.key_set
                      ? `${service.key_masked} — оставьте пустым, чтобы не менять`
                      : "вставьте ключ"
                  }
                  onChange={(event) => setDraft(service.id, { key: event.target.value })}
                  autoComplete="off"
                />
              </label>
            )}
            {service.id === "jellyfin" && jellyfinMode === "new" && (
              <>
                <label className="settings-field">
                  <span>Логин администратора Jellyfin</span>
                  <input
                    className="input"
                    value={jellyfinAdminUser}
                    onChange={(event) => setJellyfinAdminUser(event.target.value)}
                    autoComplete="username"
                  />
                </label>
                <label className="settings-field">
                  <span>Пароль администратора</span>
                  <input
                    className="input"
                    type="password"
                    value={jellyfinAdminPass}
                    onChange={(event) => setJellyfinAdminPass(event.target.value)}
                    placeholder="не сохраняется"
                    autoComplete="current-password"
                  />
                </label>
                <p className="hint">
                  Если Jellyfin ещё не запускался, CinePick создаст администратора
                  и завершит первичную настройку. Пароль используется один раз и
                  не сохраняется.
                </p>
              </>
            )}
            {service.id === "jellyfin" && jellyfinUsers && (
              <label className="settings-field">
                <span>Пользователь Jellyfin для истории и статусов</span>
                <select
                  className="input"
                  value={jellyfinUsers.selected}
                  onChange={(event) => void selectJellyfinUser(event.target.value)}
                  disabled={jellyfinBusy}
                >
                  <option value="">Автоматически (администратор)</option>
                  {jellyfinUsers.users.map((user) => (
                    <option key={user.id} value={user.id}>
                      {user.name}
                      {user.is_admin ? " · админ" : ""}
                    </option>
                  ))}
                </select>
                <small className="hint">
                  На телевизоре не придётся входить в Jellyfin отдельно: история
                  и статусы будут от этого пользователя.
                </small>
              </label>
            )}
            {serviceStep.web && (
              <>
                <label className="settings-field">
                  <span>Логин веб-интерфейса</span>
                  <input
                    className="input"
                    value={draft.web_username}
                    placeholder="логин для входа в сам сервис"
                    onChange={(event) =>
                      setDraft(service.id, { web_username: event.target.value })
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
                      setDraft(service.id, { web_password: event.target.value })
                    }
                    autoComplete="new-password"
                  />
                </label>
                <p className="hint">
                  Нужен только для входа в {service.name}. CinePick хранит его
                  зашифрованным и не использует в API-запросах.
                  {draft.url.trim() && (
                    <>
                      {" "}
                      <a href={draft.url.trim()} target="_blank" rel="noreferrer">
                        Открыть {service.name}
                      </a>
                    </>
                  )}
                </p>
              </>
            )}
            {error && <p className="form-error">{error}</p>}
            {warning && (
              <p className="form-warning">
                {warning}
              </p>
            )}
            <div className="settings-actions">
              <button className="btn btn-ghost" type="button" onClick={goBack} disabled={busy}>
                Назад
              </button>
              {serviceStep.optional && (
                <button className="btn btn-ghost" type="button" onClick={goNext} disabled={busy}>
                  Пропустить
                </button>
              )}
              {service.id === "tmdb" && state.mock_mode && (
                <button className="btn btn-ghost" type="button" onClick={finish} disabled={busy}>
                  Продолжить в mock-режиме
                </button>
              )}
              {warning && (
                <button className="btn btn-ghost" type="button" onClick={goNext} disabled={busy}>
                  Продолжить всё равно
                </button>
              )}
              <button
                className="btn btn-primary"
                type="button"
                onClick={
                  jellyfinReady
                    ? goNext
                    : jellyfinNew
                      ? provisionJellyfin
                      : saveService
                }
                disabled={
                  busy ||
                  jellyfinBusy ||
                  (jellyfinNew
                    ? !draft.url.trim() ||
                      !jellyfinAdminUser.trim() ||
                      !jellyfinAdminPass
                    : !canSave && !jellyfinReady)
                }
              >
                {jellyfinReady
                  ? "Продолжить"
                  : jellyfinNew
                    ? busy
                      ? "Создаём ключ…"
                      : "Создать ключ и проверить"
                    : busy
                      ? "Проверяем…"
                      : "Сохранить и продолжить"}
              </button>
            </div>
          </>
        )}

        {step === "qbittorrent" && (
          <>
            <h1>qBittorrent</h1>
            <p className="muted">
              Скачивание и раздача. Логин и пароль — от веб-интерфейса
              qBittorrent (по умолчанию admin / adminadmin).
            </p>
            <label className="settings-field">
              <span>Адрес</span>
              <input
                className="input"
                value={qbitDraft.url}
                placeholder="http://192.0.2.10:8080"
                onChange={(event) =>
                  setQbitDraft((prev) => ({ ...prev, url: event.target.value }))
                }
              />
            </label>
            <label className="settings-field">
              <span>Логин</span>
              <input
                className="input"
                value={qbitDraft.username}
                onChange={(event) =>
                  setQbitDraft((prev) => ({ ...prev, username: event.target.value }))
                }
                autoComplete="username"
              />
            </label>
            <label className="settings-field">
              <span>Пароль</span>
              <input
                className="input"
                type="password"
                value={qbitDraft.password}
                placeholder={
                  qbit?.password_set
                    ? "•••••••• — оставьте пустым, чтобы не менять"
                    : "пароль qBittorrent"
                }
                onChange={(event) =>
                  setQbitDraft((prev) => ({ ...prev, password: event.target.value }))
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
                  value={qbitDraft.download}
                  onChange={(event) =>
                    setQbitDraft((prev) => ({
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
                  value={qbitDraft.upload}
                  onChange={(event) =>
                    setQbitDraft((prev) => ({
                      ...prev,
                      upload: Number(event.target.value),
                    }))
                  }
                />
              </label>
            </div>
            <p className="hint">
              0 — без ограничения. Лимиты применяются сразу в qBittorrent.
            </p>
            <p className="hint">
              Чтобы раздачи были доступны извне, включите в qBittorrent
              «Использовать проброс порта» (UPnP/NAT-PMP) или пробросьте
              listen-порт (по умолчанию 6881) на роутере на IP сервера.
            </p>
            {error && <p className="form-error">{error}</p>}
            {warning && <p className="form-warning">{warning}</p>}
            <div className="settings-actions">
              <button className="btn btn-ghost" type="button" onClick={goBack} disabled={qbitBusy}>
                Назад
              </button>
              <button className="btn btn-ghost" type="button" onClick={goNext} disabled={qbitBusy}>
                Пропустить
              </button>
              {warning && (
                <button className="btn btn-ghost" type="button" onClick={goNext} disabled={qbitBusy}>
                  Продолжить всё равно
                </button>
              )}
              <button
                className="btn btn-primary"
                type="button"
                onClick={saveQbittorrent}
                disabled={
                  qbitBusy ||
                  !qbitDraft.url.trim() ||
                  !qbitDraft.username.trim() ||
                  (!qbitDraft.password && !qbit?.password_set)
                }
              >
                {qbitBusy ? "Сохраняем…" : "Сохранить и продолжить"}
              </button>
            </div>
          </>
        )}

        {step === "security" && (
          <>
            <h1>Доступ по сети</h1>
            <p className="muted">
              По умолчанию CinePick доступен только с самого сервера. Чтобы
              открыть интерфейс с телевизора и других устройств, задайте пароль.
            </p>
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
                onChange={(event) => setAuthPassword(event.target.value)}
                placeholder="пусто — оставить доступ только с сервера"
                autoComplete="new-password"
              />
            </label>
            <p className="hint">
              Это Basic-авторизация: защита от случайных соседей, не шифрование.
              Локально (127.0.0.1) пароль не требуется.
            </p>
            {error && <p className="form-error">{error}</p>}
            <div className="settings-actions">
              <button className="btn btn-ghost" type="button" onClick={goBack} disabled={authBusy}>
                Назад
              </button>
              <button className="btn btn-ghost" type="button" onClick={goNext} disabled={authBusy}>
                Пропустить
              </button>
              <button
                className="btn btn-primary"
                type="button"
                onClick={saveWebAuth}
                disabled={authBusy || !authPassword.trim()}
              >
                {authBusy ? "Сохраняем…" : "Сохранить и продолжить"}
              </button>
            </div>
          </>
        )}

        {step === "finish" && (
          <>
            <h1>Готово</h1>
            <p className="muted">
              Проверьте список. Подключённые сервисы отмечены зелёным; пропущенные
              можно добавить позже в разделе «Настройки».
            </p>
            <div className="setup-list">
              {state.services
                .filter((item) => item.id !== "jellyseerr")
                .map((item) => (
                <div className="setup-check-row" key={item.id}>
                  <span>{item.name}</span>
                  <span className={`badge ${item.configured ? "badge-ok" : "badge-lang"}`}>
                    {item.configured ? "подключён" : "не настроен"}
                  </span>
                </div>
              ))}
              <div className="setup-check-row">
                <span>qBittorrent</span>
                <span className={`badge ${qbit?.password_set ? "badge-ok" : "badge-lang"}`}>
                  {qbit?.password_set ? "подключён" : "не настроен"}
                </span>
              </div>
            </div>
            {!state.configured && (
              <p className="form-error">
                TMDb не настроен. Вернитесь на шаг TMDb и укажите ключ.
              </p>
            )}
            {error && <p className="form-error">{error}</p>}
            <div className="settings-actions">
              <button className="btn btn-ghost" type="button" onClick={goBack} disabled={busy}>
                Назад
              </button>
              <button
                className="btn btn-primary"
                type="button"
                onClick={finish}
                disabled={busy || !state.configured}
              >
                {busy ? "Завершаем…" : "Завершить настройку"}
              </button>
            </div>
          </>
        )}

        {step === "welcome" && loadError && <p className="form-error">{loadError}</p>}
      </div>
    </div>
  );
}
