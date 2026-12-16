import { useEffect, useMemo, useState } from "react";
import { ApiError, api, getSetupToken, setBasicAuth, setSetupToken } from "../api";
import ConnectivitySection from "../components/ConnectivitySection";
import type {
  JellyfinUsers,
  QbittorrentSetupState,
  ServiceSettings,
  SetupCheckResult,
  SetupReport,
  SetupReportItem,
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
  | "arr-admin"
  | "qbittorrent"
  | "security"
  | "finish";

interface ServiceStep {
  id: StepId;
  title: string;
  hint: string;
  url: boolean;
  keyLabel: string;
  optional: boolean;
}

interface ServiceDraft {
  url: string;
  key: string;
}

const SERVICE_STEPS: ServiceStep[] = [
  {
    id: "tmdb",
    title: "TMDb",
    hint: "Без TMDb CinePick не работает. Подойдёт API Key (v3) или Read Access Token (v4).",
    url: false,
    keyLabel: "Ключ TMDb",
    optional: false,
  },
  {
    id: "jellyfin",
    title: "Jellyfin",
    hint: "Медиатека, история и воспроизведение. Можно вставить готовый API-ключ (Jellyfin → Dashboard → API Keys) или создать его по логину администратора.",
    url: true,
    keyLabel: "API-ключ Jellyfin",
    optional: true,
  },
  {
    id: "prowlarr",
    title: "Prowlarr",
    hint: "Поиск по индексаторам. API-ключ: Prowlarr → Settings → General → API Key.",
    url: true,
    keyLabel: "API-ключ Prowlarr",
    optional: true,
  },
  {
    id: "radarr",
    title: "Radarr",
    hint: "Заявки на фильмы и профили качества. API-ключ: Settings → General → API Key.",
    url: true,
    keyLabel: "API-ключ Radarr",
    optional: true,
  },
  {
    id: "sonarr",
    title: "Sonarr",
    hint: "Заявки на сериалы и эпизоды. API-ключ: Settings → General → API Key.",
    url: true,
    keyLabel: "API-ключ Sonarr",
    optional: true,
  },
];

const STEP_ORDER: StepId[] = [
  "welcome",
  ...SERVICE_STEPS.map((step) => step.id),
  "arr-admin",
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
  };
}

const ARR_SERVICES = new Set(["prowlarr", "radarr", "sonarr"]);

function failureTitle(check: SetupCheckResult): string {
  switch (check.kind) {
    case "auth":
      return "Ключ не принят";
    case "not_found":
      return "Сервис ответил, но API не найден";
    case "rate_limit":
      return "Слишком много запросов";
    case "server":
      return "Ошибка на стороне сервиса";
    case "timeout":
      return "Проверка не завершилась вовремя";
    case "network":
      return "Нет соединения с сервисом";
    case "config":
      return "Не хватает настроек";
    case "proxy":
      return "Прокси или CinePick вернул ошибку";
    case "transport":
      return "Нет связи с CinePick";
    default:
      return "Проверка не пройдена";
  }
}

/** Проверка не дошла до CinePick: это не ответ сервиса, а сбой транспорта. */
function checkTransportFailure(err: unknown): SetupCheckResult {
  const status = err instanceof ApiError ? err.status : null;
  const raw = err instanceof Error ? err.message : String(err);
  if (status === 504) {
    return {
      ok: false,
      kind: "timeout",
      status,
      message: "CinePick не дождался ответа на запрос проверки (HTTP 504)",
      hint:
        "Это ответ прокси или самого CinePick, а не сервиса. Повторите проверку; " +
        "если 504 повторяется — проверьте, что сервис доступен с сервера CinePick.",
    };
  }
  if (status === 502 || status === 503) {
    return {
      ok: false,
      kind: "proxy",
      status,
      message: `CinePick вернул HTTP ${status} вместо результата проверки`,
      hint:
        "Обычно это прокси или перезапуск CinePick. Подождите несколько секунд " +
        "и повторите.",
    };
  }
  if (status === 403) {
    return {
      ok: false,
      kind: "config",
      status,
      message: "Нет доступа к проверке (HTTP 403)",
      hint: "Откройте CinePick на самом сервере или обновите SETUP_TOKEN.",
    };
  }
  return {
    ok: false,
    kind: "transport",
    status,
    message: raw || "Браузер не получил ответ от CinePick",
    hint:
      "Проверьте, что CinePick запущен и доступен по этому адресу, затем " +
      "повторите.",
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
  const [logBusy, setLogBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [warning, setWarning] = useState<string | null>(null);
  const [checkFailure, setCheckFailure] = useState<SetupCheckResult | null>(null);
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
  const [arrAdminUser, setArrAdminUser] = useState("cinepick");
  const [arrAdminPass, setArrAdminPass] = useState("");
  const [arrAdminBusy, setArrAdminBusy] = useState(false);
  const [arrAdminItems, setArrAdminItems] = useState<SetupReportItem[] | null>(null);
  const [wireReport, setWireReport] = useState<SetupReport | null>(null);
  const [wireBusy, setWireBusy] = useState(false);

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
    setCheckFailure(null);
  };

  const goNext = () => {
    setError(null);
    setWarning(null);
    setCheckFailure(null);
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
    setCheckFailure(null);
    setJellyfinUsers(null);
    setJellyfinMode("key");
    setJellyfinAdminPass("");
    setStepIndex((index) => Math.max(index - 1, 0));
  };

  const afterPassed = async (serviceId: string) => {
    if (serviceId === "jellyfin") {
      const users = await api.setupJellyfinUsers().catch(() => null);
      if (users && users.users.length > 0) {
        setJellyfinUsers(users);
        return;
      }
    }
    goNext();
  };

  const saveService = async () => {
    if (!service || !serviceStep) return;
    setBusy(true);
    setError(null);
    setWarning(null);
    setCheckFailure(null);
    try {
      const key = draft.key.trim();
      if (!serviceStep.optional && !key && !service.key_set) {
        setError("Укажите ключ — без него CinePick не заработает");
        return;
      }
      const next = await api.setupService(service.id, {
        ...(serviceStep.url ? { url: draft.url.trim() } : {}),
        ...(key ? { api_key: key } : {}),
      });
      setState(next);
      setDrafts((prev) => ({
        ...prev,
        [service.id]: {
          ...draftFor(serviceById(next, service.id)),
          url: serviceById(next, service.id)?.url ?? draft.url,
        },
      }));
      let check: SetupCheckResult;
      try {
        check = await api.setupCheck(service.id);
      } catch (err) {
        check = checkTransportFailure(err);
      }
      if (!check.ok) {
        // Шаг не пропускаем: сначала причина и повторная проверка.
        setCheckFailure(check);
        return;
      }
      await afterPassed(service.id);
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
      const user = authUser.trim() || "cinepick";
      const next = await api.setupWebAuth({
        username: user,
        password: authPassword,
      });
      setState(next);
      if (authPassword) setBasicAuth(user, authPassword);
      setAuthPassword("");
      goNext();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Не удалось сохранить пароль");
    } finally {
      setAuthBusy(false);
    }
  };

  const saveArrAdmin = async () => {
    setArrAdminBusy(true);
    setError(null);
    setWarning(null);
    try {
      const result = await api.setupArrAdmin({
        username: arrAdminUser.trim() || "cinepick",
        password: arrAdminPass,
      });
      setState(result.state);
      setArrAdminItems(result.items);
      if (result.saved) setArrAdminPass("");
      if (!result.saved) {
        setWarning(
          "Вход не включён: проверьте подключённые сервисы и повторите.",
        );
      }
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Не удалось включить вход в сервисы",
      );
    } finally {
      setArrAdminBusy(false);
    }
  };

  const runWiring = async () => {
    setWireBusy(true);
    setError(null);
    try {
      const report = await api.setupWire();
      setWireReport(report);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Не удалось связать сервисы",
      );
    } finally {
      setWireBusy(false);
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

  const downloadLogs = async () => {
    if (logBusy) return;
    setLogBusy(true);
    setError(null);
    try {
      const blob = await api.setupLogs();
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = "cinepick-logs.zip";
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(url);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Не удалось собрать логи");
    } finally {
      setLogBusy(false);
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
  const configuredArr = state.services.filter(
    (item) => ARR_SERVICES.has(item.id) && item.configured,
  );
  const hasConfiguredArr = configuredArr.length > 0;
  const arrAuthReady =
    arrAdminItems !== null &&
    !arrAdminItems.some((item) => item.status === "error");

  return (
    <div className="setup-page">
      <div className="setup-card">
        <div className="setup-card-head">
          <p className="eyebrow">
            Первый запуск · шаг {stepIndex + 1} из {STEP_ORDER.length}
          </p>
          <button
            className="setup-log-button"
            type="button"
            onClick={() => void downloadLogs()}
            disabled={logBusy}
            title="Скачать логи"
            aria-label="Скачать логи"
          >
            {logBusy ? (
              "…"
            ) : (
              <svg
                viewBox="0 0 24 24"
                width="16"
                height="16"
                fill="none"
                stroke="currentColor"
                strokeWidth="1.8"
                strokeLinecap="round"
                strokeLinejoin="round"
                aria-hidden
              >
                <path d="M12 3v12" />
                <path d="M7 10l5 5 5-5" />
                <path d="M4 21h16" />
              </svg>
            )}
          </button>
        </div>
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
            {service.id === "tmdb" && <ConnectivitySection setup />}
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
            {error && <p className="form-error">{error}</p>}
            {warning && <p className="form-warning">{warning}</p>}
            {checkFailure && (
              <div className="setup-check-failure" role="alert">
                <strong>{failureTitle(checkFailure)}</strong>
                {checkFailure.hint && (
                  <p className="hint">{checkFailure.hint}</p>
                )}
                <details className="setup-check-details">
                  <summary>Технические детали</summary>
                  <p>{checkFailure.message}</p>
                </details>
                <button
                  type="button"
                  className="btn btn-ghost setup-check-retry"
                  onClick={saveService}
                  disabled={busy}
                >
                  Проверить снова
                </button>
              </div>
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

        {step === "arr-admin" && (
          <>
            <h1>Вход в сервисы *arr</h1>
            <p className="muted">
              Один логин и пароль для Prowlarr, Radarr и Sonarr. CinePick
              включит вход по логину через API, чтобы интерфейсы не оставались
              открытыми для всей локальной сети.
            </p>
            {!hasConfiguredArr && (
              <>
                <p className="hint">
                  Ни один из Prowlarr, Radarr и Sonarr пока не подключён — шаг
                  можно пропустить. Включить вход позже можно в «Настройки →
                  Сервисы → Вход в *arr».
                </p>
                <div className="settings-actions">
                  <button
                    className="btn btn-ghost"
                    type="button"
                    onClick={goBack}
                    disabled={arrAdminBusy}
                  >
                    Назад
                  </button>
                  <button
                    className="btn btn-primary"
                    type="button"
                    onClick={goNext}
                    disabled={arrAdminBusy}
                  >
                    Пропустить
                  </button>
                </div>
              </>
            )}
            {hasConfiguredArr && (
              <>
                <label className="settings-field">
                  <span>Логин администратора</span>
                  <input
                    className="input"
                    value={arrAdminUser}
                    onChange={(event) => setArrAdminUser(event.target.value)}
                    autoComplete="username"
                  />
                </label>
                <label className="settings-field">
                  <span>Пароль</span>
                  <input
                    className="input"
                    type="password"
                    value={arrAdminPass}
                    onChange={(event) => setArrAdminPass(event.target.value)}
                    placeholder="не короче 8 символов"
                    autoComplete="new-password"
                  />
                </label>
                <p className="hint">
                  Пароль хранится зашифрованным в настройках CinePick и
                  применяется к подключённым сервисам. Если вход в них уже был
                  настроен, пароль будет заменён.
                </p>
                {arrAdminItems && (
                  <div className="setup-list">
                    {arrAdminItems.map((item) => (
                      <div className="setup-check-row" key={item.id}>
                        <span>
                          {item.title}
                          {item.message && (
                            <small className="hint"> {item.message}</small>
                          )}
                        </span>
                        <span
                          className={`badge ${
                            item.status === "ok" ? "badge-ok" : "badge-lang"
                          }`}
                        >
                          {item.status === "ok"
                            ? "готово"
                            : item.status === "skipped"
                              ? "пропущено"
                              : "ошибка"}
                        </span>
                      </div>
                    ))}
                  </div>
                )}
                {error && <p className="form-error">{error}</p>}
                {warning && <p className="form-warning">{warning}</p>}
                <div className="settings-actions">
                  <button
                    className="btn btn-ghost"
                    type="button"
                    onClick={goBack}
                    disabled={arrAdminBusy}
                  >
                    Назад
                  </button>
                  {arrAuthReady ? (
                    <button
                      className="btn btn-primary"
                      type="button"
                      onClick={goNext}
                      disabled={arrAdminBusy}
                    >
                      Продолжить
                    </button>
                  ) : (
                    <button
                      className="btn btn-primary"
                      type="button"
                      onClick={() => void saveArrAdmin()}
                      disabled={arrAdminBusy || arrAdminPass.length < 8}
                    >
                      {arrAdminBusy
                        ? "Включаем…"
                        : arrAdminItems
                          ? "Повторить"
                          : "Включить вход"}
                    </button>
                  )}
                </div>
              </>
            )}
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
            <h2>Автоматическая настройка</h2>
            <p className="hint">
              Создаёт корневые папки медиатеки, клиент загрузки qBittorrent,
              приложения Prowlarr, библиотеки Jellyfin, профили качества и
              вебхуки. Повторный запуск только досоздаёт отсутствующее.
            </p>
            <div className="settings-actions">
              <button
                className="btn btn-ghost"
                type="button"
                onClick={() => void runWiring()}
                disabled={wireBusy}
              >
                {wireBusy
                  ? "Связываем…"
                  : wireReport
                    ? "Повторить настройку"
                    : "Связать сервисы"}
              </button>
            </div>
            {wireReport && (
              <div className="setup-list">
                {wireReport.items.map((item) => (
                  <div className="setup-check-row" key={item.id}>
                    <span>
                      {item.title}
                      {item.message && (
                        <small className="hint"> {item.message}</small>
                      )}
                    </span>
                    <span
                      className={`badge ${
                        item.status === "ok" ? "badge-ok" : "badge-lang"
                      }`}
                    >
                      {item.status === "ok"
                        ? "готово"
                        : item.status === "skipped"
                          ? "пропущено"
                          : "ошибка"}
                    </span>
                  </div>
                ))}
              </div>
            )}
            <p className="muted">
              После завершения браузер один раз спросит логин и пароль — введите
              данные из шага «Доступ по сети».
            </p>
            {error && <p className="form-error">{error}</p>}
            <div className="settings-actions">
              <button className="btn btn-ghost" type="button" onClick={goBack} disabled={busy}>
                Назад
              </button>
              <button
                className="btn btn-primary"
                type="button"
                onClick={finish}
                disabled={busy || !state.configured || wireBusy}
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
