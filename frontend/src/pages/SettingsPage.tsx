import { useEffect, useState } from "react";
import { api } from "../api";
import ConnectivitySection from "../components/ConnectivitySection";
import DownloadSettingsSection from "../components/DownloadSettingsSection";
import NotificationSettingsSection from "../components/NotificationSettingsSection";
import ScreenDiagnostics from "../components/ScreenDiagnostics";
import ServiceChecksSection from "../components/ServiceChecksSection";
import { formatMoment } from "../format";
import {
  SETTINGS_SECTIONS,
  sectionFromHash,
  type SettingsSection,
} from "../settingsSections";
import type {
  IndexerAuth,
  IndexerWatch,
  WebAuth,
  IptvCheckState,
  IptvSettings,
  JellyfinUsers,
  ReleaseCheckState,
  ServiceSettings,
  SettingsOut,
} from "../types";
import AboutSection from "./settings/AboutSection";
import AppearanceSection from "./settings/AppearanceSection";
import IndexerAvailabilitySection from "./settings/IndexerAvailabilitySection";
import IndexerManager from "./settings/IndexerManager";
import IptvSection from "./settings/IptvSection";
import LibrarySection from "./settings/LibrarySection";
import NetworkSection from "./settings/NetworkSection";
import QbittorrentSection from "./settings/QbittorrentSection";
import OverviewSection from "./settings/OverviewSection";
import PreviewSection from "./settings/PreviewSection";
import ReleaseSection from "./settings/ReleaseSection";
import ServicesSection from "./settings/ServicesSection";
import TvSection from "./settings/TvSection";
import type { Draft, IndexerDraft, IptvDraft } from "./settings/types";

export default function SettingsPage() {
  const [section, setSection] = useState<SettingsSection>(() => sectionFromHash(window.location.hash));
  const [navOpen, setNavOpen] = useState(false);
  const [data, setData] = useState<SettingsOut | null>(null);
  const [indexers, setIndexers] = useState<IndexerAuth[]>([]);
  const [indexerDrafts, setIndexerDrafts] = useState<
    Record<number, IndexerDraft>
  >({});
  const [releaseCheck, setReleaseCheck] = useState<ReleaseCheckState | null>(null);
  const [startingCheck, setStartingCheck] = useState(false);
  const [scheduleDraft, setScheduleDraft] = useState("");
  const [savingSchedule, setSavingSchedule] = useState(false);
  const [iptv, setIptv] = useState<IptvSettings | null>(null);
  const [iptvDraft, setIptvDraft] = useState<IptvDraft>({
    playlist_url: "",
    epg_url: "",
    catalog_enabled: false,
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
    const onHash = () => setSection(sectionFromHash(window.location.hash));
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  const selectSection = (id: SettingsSection) => {
    setSection(id);
    setNavOpen(false);
    window.history.replaceState(null, "", `#${id}`);
    window.scrollTo({ top: 0, behavior: "smooth" });
  };

  const pendingInput =
    authPassword.trim().length > 0 ||
    authUser.trim() !== (webAuth?.username ?? "") ||
    Object.entries(drafts).some(([id, draft]) => {
      const service = data?.services.find((item) => item.id === id);
      return (
        !service ||
        draft.url !== service.url ||
        draft.key.trim().length > 0 ||
        draft.web_username !== service.web_username ||
        draft.web_password.trim().length > 0
      );
    }) ||
    Object.entries(indexerDrafts).some(([id, draft]) => {
      const indexer = indexers.find((item) => item.id === Number(id));
      if (!indexer) {
        return draft.username.trim().length > 0 || draft.password.trim().length > 0;
      }
      return (
        draft.username !== indexer.username ||
        draft.password.trim().length > 0 ||
        draft.enable !== indexer.enable
      );
    }) ||
    (iptv !== null &&
      (iptvDraft.playlist_url !== iptv.playlist_url ||
        iptvDraft.epg_url !== iptv.epg_url));

  useEffect(() => {
    if (!pendingInput) return;
    const onBeforeUnload = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", onBeforeUnload);
    return () => window.removeEventListener("beforeunload", onBeforeUnload);
  }, [pendingInput]);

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
        payload.services.map((service) => [
          service.id,
          {
            url: service.url,
            key: "",
            web_username: service.web_username,
            web_password: "",
          },
        ]),
      ),
    );
  };

  // PATCH больше не возвращает media: обновляем сервисы сразу, пути — отдельно
  const applyPatched = (payload: { services: SettingsOut["services"] }) => {
    setData((prev) => (prev ? { ...prev, services: payload.services } : prev));
    setDrafts(
      Object.fromEntries(
        payload.services.map((service) => [
          service.id,
          {
            url: service.url,
            key: "",
            web_username: service.web_username,
            web_password: "",
          },
        ]),
      ),
    );
  };

  const updateServices = (services: SettingsOut["services"]) => {
    setData((prev) => (prev ? { ...prev, services } : prev));
    setDrafts((prev) => {
      const next = { ...prev };
      for (const service of services) {
        const current = next[service.id];
        if (current) {
          next[service.id] = {
            ...current,
            web_username: service.web_username,
            web_password: "",
          };
        }
      }
      return next;
    });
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
      [service.id]: {
        ...(prev[service.id] || {
          url: service.url,
          key: "",
          web_username: service.web_username,
          web_password: "",
        }),
        ...patch,
      },
    }));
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
        web_username:
          draft.web_username !== service.web_username
            ? draft.web_username.trim()
            : undefined,
        web_password: draft.web_password.trim() || undefined,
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

      <div className="settings-layout">
        <div className="settings-sidebar">
          <button
            type="button"
            className="settings-nav-toggle"
            aria-expanded={navOpen}
            aria-controls="settings-nav"
            onClick={() => setNavOpen((value) => !value)}
          >
            <span>Раздел</span>
            <strong>
              {SETTINGS_SECTIONS.find((item) => item.id === section)?.label}
            </strong>
          </button>
          <nav
            id="settings-nav"
            className={`settings-nav${navOpen ? " is-open" : ""}`}
            aria-label="Разделы настроек"
          >
            {SETTINGS_SECTIONS.map((item) => (
              <button
                key={item.id}
                type="button"
                className={`settings-nav-item${item.id === section ? " is-active" : ""}`}
                onClick={() => selectSection(item.id)}
              >
                {item.label}
              </button>
            ))}
          </nav>
        </div>

        <div className="settings-content">
          {section === "diagnostics" && <ScreenDiagnostics />}

          {section === "appearance" && <AppearanceSection />}

          {section === "about" && <AboutSection />}

          {section === "qbittorrent" && <QbittorrentSection />}

          {section === "services" && (
            <>
              <ServiceChecksSection />
              <ConnectivitySection />
            </>
          )}

          {error && <p className="form-error">{error}</p>}
          {!data && !error && (
            <div className="page-center">
              <div className="spinner" />
            </div>
          )}

          {data && (
            <>
              {section === "overview" && (
                <OverviewSection
                  services={data.services}
                  watch={watch}
                  indexers={indexers}
                  webAuth={webAuth}
                  iptv={iptv}
                  libraryCount={data.media.jellyfin.length}
                  onGo={selectSection}
                />
              )}

              {section === "services" && (
                <ServicesSection
                  services={data.services}
                  drafts={drafts}
                  saving={saving}
                  update={update}
                  save={save}
                  jellyfinUsers={jellyfinUsers}
                  onJellyfinUser={changeJellyfinUser}
                  onServicesUpdated={updateServices}
                />
              )}

              {section === "indexers" && (
                <IndexerAvailabilitySection
                  watch={watch}
                  setWatch={setWatch}
                  watchBusy={watchBusy}
                  onCheck={checkIndexerNow}
                  onSaveSchedule={saveWatchSchedule}
                />
              )}

              {section === "network" && (
                <NetworkSection
                  webAuth={webAuth}
                  authUser={authUser}
                  setAuthUser={setAuthUser}
                  authPassword={authPassword}
                  setAuthPassword={setAuthPassword}
                  authBusy={authBusy}
                  onSave={saveWebAuth}
                />
              )}

              {section === "indexers" && <IndexerManager />}

              {section === "iptv" && (
                <IptvSection
                  iptv={iptv}
                  iptvDraft={iptvDraft}
                  setIptvDraft={setIptvDraft}
                  savingIptv={savingIptv}
                  saveIptv={saveIptv}
                  iptvCheck={iptvCheck}
                  startingIptvCheck={startingIptvCheck}
                  startIptvCheck={startIptvCheck}
                />
              )}

              <div hidden={section !== "downloads"}>
                <section className="title-section">
                  <h2>Загрузки</h2>
                  <p className="muted">
                    Что считать подходящим релизом и сколько он может весить.
                    Размер считается по выбранным чекбоксам.
                  </p>
                  <DownloadSettingsSection />
                </section>
              </div>

              <div hidden={section !== "notifications"}>
                <section className="title-section">
                  <h2>Уведомления</h2>
                  <p className="muted">
                    «Новая серия», «добавлено в медиатеку» и «ошибка» — в приложении и
                    в Telegram.
                  </p>
                  <NotificationSettingsSection />
                </section>
              </div>

              {section === "release" && (
                <ReleaseSection
                  releaseCheck={releaseCheck}
                  startingCheck={startingCheck}
                  startReleaseCheck={startReleaseCheck}
                  scheduleDraft={scheduleDraft}
                  setScheduleDraft={setScheduleDraft}
                  savingSchedule={savingSchedule}
                  saveSchedule={saveSchedule}
                />
              )}

              {section === "tv" && <TvSection />}

              {section === "library" && (
                <LibrarySection
                  media={data.media}
                  confirmLibrary={confirmLibrary}
                  setConfirmLibrary={setConfirmLibrary}
                  refreshingLibrary={refreshingLibrary}
                  refreshLibrary={refreshLibrary}
                />
              )}

              {section === "previews" && <PreviewSection />}
            </>
          )}
        </div>
      </div>

      {toast && <div className="toast">{toast}</div>}
    </div>
  );
}
