import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "../../api";
import type {
  IndexerDiagnosticEvent,
  IndexerEdit,
  IndexerField,
  IndexerProxy,
  IndexerSchemaDetail,
  IndexerSchemaSummary,
  IndexerStatus,
  InstalledIndexer,
} from "../../types";

const FIELD_LABELS: Record<string, string> = {
  baseUrl: "Адрес сайта",
  username: "Логин",
  password: "Пароль",
  cookie: "Cookie",
  freeleech: "Искать только freeleech",
  freeleechOnly: "Только freeleech",
  stripcyrillic: "Убирать кириллицу из названий",
  russianLetters: "Убирать русские буквы из названий",
  addrussian: "Добавлять RUSSIAN в конец названий",
  addrussiantotitle: "Добавлять RUS в конец названий",
  addRussianToTitle: "Добавлять RUS в названия",
  useMagnetLinks: "Использовать magnet-ссылки",
  prefer_magnet_links: "Предпочитать magnet-ссылки",
  preferMagnetUrl: "Предпочитать magnet-ссылки",
  noMagnet: "Только .torrent, без magnet",
  moveFirstTagsToEndOfReleaseTitle: "Переносить первые теги в конец названия",
  moveAllTagsToEndOfReleaseTitle: "Переносить все теги в конец названия",
  sort: "Сортировка запроса",
  type: "Порядок сортировки",
  "baseSettings.queryLimit": "Лимит запросов",
  "baseSettings.grabLimit": "Лимит скачиваний",
  "baseSettings.limitsUnit": "Период лимита",
  "torrentBaseSettings.appMinimumSeeders": "Минимум сидов для приложений",
  "torrentBaseSettings.seedRatio": "Сидировать до ratio",
  "torrentBaseSettings.seedTime": "Время сидирования",
  "torrentBaseSettings.packSeedTime": "Время сидирования паков",
  "torrentBaseSettings.preferMagnetUrl": "Предпочитать magnet-ссылки",
  apikey: "API-ключ",
  apiKey: "API-ключ",
  passkey: "Passkey",
  rsskey: "RSS-ключ",
};

const FIELD_HELP: Record<string, string> = {
  baseUrl: "Адрес трекера, который будет использовать Prowlarr.",
  username: "Логин от аккаунта на трекере.",
  password: "Пароль от аккаунта на трекере.",
  cookie: "Cookie из браузера. Нужен для трекеров с капчей или 2FA.",
  freeleech: "Показывать только раздачи без учёта скачанного трафика.",
  freeleechOnly: "Показывать только раздачи без учёта скачанного трафика.",
  stripcyrillic: "Убирать русские буквы из названий, чтобы Radarr/Sonarr лучше их распознавали.",
  addrussian:
    "Добавлять RUSSIAN в конец названий для определения языка. Английские раздачи тоже получат эту метку.",
  addrussiantotitle:
    "Добавлять RUS в конец названий для определения языка. Английские раздачи тоже получат эту метку.",
  addRussianToTitle:
    "Добавлять RUS в названия, чтобы Radarr/Sonarr определяли русскую озвучку.",
  russianLetters:
    "Убирать русские буквы из названий, чтобы Radarr/Sonarr лучше распознавали релиз.",
  useMagnetLinks:
    "Отдавать magnet-ссылку вместо torrent-файла, если трекер это поддерживает.",
  prefer_magnet_links:
    "Отдавать magnet-ссылку вместо torrent-файла, если трекер это поддерживает.",
  preferMagnetUrl:
    "Отдавать magnet-ссылку вместо torrent-файла, если трекер это поддерживает.",
  moveFirstTagsToEndOfReleaseTitle:
    "Переносить первые теги релиза в конец названия — иногда помогает распознаванию.",
  moveAllTagsToEndOfReleaseTitle:
    "Переносить все теги релиза в конец названия — иногда помогает распознаванию.",
  sort: "По какому полю сортировать результаты на сайте трекера.",
  type: "Направление сортировки результатов.",
  "baseSettings.queryLimit":
    "Сколько запросов в выбранный период разрешает трекер. Пусто — значение Prowlarr по умолчанию.",
  "baseSettings.grabLimit":
    "Сколько скачиваний в выбранный период разрешает трекер. Пусто — значение Prowlarr по умолчанию.",
  "baseSettings.limitsUnit": "За какой период считать лимиты запросов и скачиваний.",
  "torrentBaseSettings.appMinimumSeeders":
    "Сколько сидов должно быть у раздачи, чтобы предложить её Radarr/Sonarr. Пусто — значение по умолчанию.",
  "torrentBaseSettings.seedRatio":
    "До какого ratio сидировать скачанное. Пусто — значение клиента по умолчанию.",
  "torrentBaseSettings.seedTime":
    "Сколько минут сидировать скачанное. Пусто — значение клиента по умолчанию.",
  "torrentBaseSettings.packSeedTime":
    "Сколько минут сидировать паки. Пусто — значение клиента по умолчанию.",
  "torrentBaseSettings.preferMagnetUrl":
    "Отдавать magnet-ссылку вместо torrent-файла, если трекер это поддерживает.",
};

const UNIT_LABELS: Record<string, string> = {
  minutes: "мин",
  minute: "мин",
  hours: "ч",
  hour: "ч",
  days: "дн",
  day: "дн",
  seconds: "с",
  second: "с",
};

const OPTION_LABELS: Record<string, string> = {
  created: "по дате добавления",
  desc: "по убыванию",
  asc: "по возрастанию",
  seeders: "по сидам",
  leechers: "по личерам",
  size: "по размеру",
  files: "по количеству файлов",
  time: "по времени",
  downloads: "по скачиваниям",
  peers: "по пирам",
  day: "день",
  hour: "час",
  never: "никогда",
  preferred: "по возможности",
  required: "обязательно",
};

const NOTE_RU: Record<string, string> = {
  info_flaresolverr:
    "Трекер может требовать Cloudflare/FlareSolverr. Если он не отвечает, настройте FlareSolverr в Prowlarr.",
  info_torrent: "Трекер отдаёт раздачи torrent-файлами.",
  info_ymd: "Дата на сайте может отображаться непривычно — на работу это не влияет.",
  cardigannCaptcha:
    "Трекер требует капчу. Такой индексатор нужно добавлять в Prowlarr с настроенным FlareSolverr.",
};

function fieldLabel(field: IndexerField): string {
  return FIELD_LABELS[field.name] || field.label || field.name;
}

function fieldHelp(field: IndexerField): string | null {
  const translated = FIELD_HELP[field.name];
  if (translated) return translated;
  const original = stripHtml(field.help_text);
  return /[а-яё]/i.test(original) ? original : null;
}

function optionLabel(value: unknown, name: string): string {
  return (
    OPTION_LABELS[String(name).toLowerCase()] ||
    OPTION_LABELS[String(value).toLowerCase()] ||
    name
  );
}

function noteText(field: IndexerField): string | null {
  if (NOTE_RU[field.name]) return NOTE_RU[field.name];
  const text = stripHtml(field.text || field.help_text);
  return /[а-яё]/i.test(text) ? text : null;
}

const PROFILE_OPTIONS: Record<string, { value: string; label: string }[]> = {
  movie: [
    { value: "movie_title", label: "Фильмы по названию" },
    { value: "movie_q_only", label: "Фильмы: только Q" },
  ],
  tv: [
    { value: "tv_ru", label: "Сериалы: русская озвучка" },
    { value: "tv_bilingual", label: "Сериалы: двуязычные" },
  ],
};

function stripHtml(value: string | null | undefined): string {
  return (value || "").replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim();
}

function privacyLabel(value: string): string {
  if (value === "private") return "приватный";
  if (value === "semiPrivate") return "полуприватный";
  if (value === "public") return "публичный";
  return value || "—";
}

function formatTill(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString("ru-RU", {
    day: "numeric",
    month: "long",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function initialValues(fields: IndexerField[]): Record<string, unknown> {
  const values: Record<string, unknown> = {};
  for (const field of fields) {
    if (field.type === "info" || field.type === "cardigannCaptcha") continue;
    values[field.name] =
      field.value ?? (field.type === "checkbox" ? false : "");
  }
  return values;
}

export default function IndexerManager() {
  const [items, setItems] = useState<InstalledIndexer[]>([]);
  const [status, setStatus] = useState<IndexerStatus | null>(null);
  const [diagnostics, setDiagnostics] = useState<IndexerDiagnosticEvent[]>([]);
  const [schema, setSchema] = useState<IndexerSchemaSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [mode, setMode] = useState<"list" | "add" | "edit">("list");
  const [schemaQuery, setSchemaQuery] = useState("");
  const [schemaId, setSchemaId] = useState<number | null>(null);
  const [detail, setDetail] = useState<IndexerSchemaDetail | null>(null);
  const [editing, setEditing] = useState<IndexerEdit | null>(null);
  const [name, setName] = useState("");
  const [values, setValues] = useState<Record<string, unknown>>({});
  const [proxyEnabled, setProxyEnabled] = useState(false);
  const [hadProxy, setHadProxy] = useState(false);
  const [proxyMedia, setProxyMedia] = useState<"movie" | "tv">("movie");
  const [proxyProfile, setProxyProfile] = useState("movie_title");
  const [proxySlug, setProxySlug] = useState("");
  const [proxyPriority, setProxyPriority] = useState(100);
  const [proxyWatch, setProxyWatch] = useState(false);
  const [busy, setBusy] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [testResult, setTestResult] = useState<{ ok: boolean; message: string } | null>(
    null,
  );
  const [confirmDelete, setConfirmDelete] = useState<number | null>(null);
  const rootRef = useRef<HTMLElement | null>(null);

  // Форма заменяет длинный список и страница резко укорачивается; без этого
  // браузер оставляет прокрутку за пределами контента — виден пустой фон.
  useEffect(() => {
    if (mode === "list") return;
    rootRef.current?.scrollIntoView({ block: "start" });
  }, [mode, detail, editing]);

  const load = async () => {
    setLoading(true);
    setError(null);
    try {
      const [all, state, schemas, diag] = await Promise.all([
        api.indexersAll(),
        api.indexerStatus().catch(() => null),
        api.indexerSchema(),
        api.indexerDiagnostics().catch(() => null),
      ]);
      setItems(all);
      setStatus(state);
      setSchema(schemas);
      setDiagnostics(diag?.events ?? []);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Prowlarr недоступен");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void load();
  }, []);

  const resetForm = () => {
    setMode("list");
    setSchemaQuery("");
    setSchemaId(null);
    setDetail(null);
    setEditing(null);
    setName("");
    setValues({});
    setProxyEnabled(false);
    setHadProxy(false);
    setProxyMedia("movie");
    setProxyProfile("movie_title");
    setProxySlug("");
    setProxyPriority(100);
    setProxyWatch(false);
    setFormError(null);
    setTestResult(null);
  };

  const startAdd = () => {
    resetForm();
    setMode("add");
  };

  const chooseSchema = async (item: IndexerSchemaSummary) => {
    setFormError(null);
    setTestResult(null);
    try {
      const next = await api.indexerSchemaDetail(item.id);
      setSchemaId(item.id);
      setDetail(next);
      setName(next.name || item.name);
      setValues(initialValues(next.fields));
      setProxySlug(next.definition_name);
    } catch (err) {
      setFormError(err instanceof Error ? err.message : "Схема недоступна");
    }
  };

  const startEdit = async (item: InstalledIndexer) => {
    resetForm();
    setMode("edit");
    try {
      const next = await api.indexerEdit(item.id);
      setEditing(next);
      setName(next.name);
      setValues(initialValues(next.fields));
      const proxy = item.proxy[0];
      setHadProxy(Boolean(proxy));
      setProxyEnabled(Boolean(proxy));
      if (proxy) {
        setProxyMedia(proxy.media === "tv" ? "tv" : "movie");
        setProxyProfile(proxy.profile);
        setProxySlug(proxy.slug);
        setProxyPriority(proxy.priority);
        setProxyWatch(proxy.watch);
      } else {
        setProxySlug(next.definition_name);
      }
    } catch (err) {
      setFormError(err instanceof Error ? err.message : "Индексатор недоступен");
    }
  };

  const setValue = (field: string, value: unknown) => {
    setValues((prev) => ({ ...prev, [field]: value }));
    setTestResult(null);
  };

  const proxyPayload = (): IndexerProxy | null => {
    if (!proxyEnabled) {
      return hadProxy
        ? {
            enabled: false,
            slug: proxySlug,
            media: proxyMedia,
            profile: proxyProfile,
            channel_title: "CinePick",
            priority: proxyPriority,
            watch: false,
          }
        : null;
    }
    return {
      enabled: true,
      slug: proxySlug.trim() || detail?.definition_name || editing?.definition_name || "",
      media: proxyMedia,
      profile: proxyProfile,
      channel_title: `CinePick · ${name.trim() || "Индексатор"}`,
      priority: proxyPriority,
      watch: proxyWatch,
    };
  };

  const test = async () => {
    setBusy(true);
    setFormError(null);
    setTestResult(null);
    try {
      const result =
        mode === "edit" && editing
          ? await api.indexerTestExisting(editing.id, { name, fields: values })
          : schemaId != null
            ? await api.indexerTest(schemaId, { name, fields: values })
            : null;
      if (result) setTestResult(result);
    } catch (err) {
      setFormError(err instanceof Error ? err.message : "Проверка не удалась");
    } finally {
      setBusy(false);
    }
  };

  const save = async () => {
    if (!name.trim()) {
      setFormError("Укажите название индексатора");
      return;
    }
    setBusy(true);
    setFormError(null);
    try {
      if (mode === "add" && schemaId != null) {
        const result = await api.createProwlarrIndexer({
          schema_id: schemaId,
          name: name.trim(),
          fields: values,
          proxy: proxyPayload(),
        });
        setItems(result.items);
      } else if (mode === "edit" && editing) {
        const result = await api.updateProwlarrIndexer(editing.id, {
          name: name.trim(),
          fields: values,
          enable: editing.enable,
          proxy: proxyPayload(),
        });
        setItems(result.items);
      }
      setStatus(await api.indexerStatus().catch(() => null));
      resetForm();
    } catch (err) {
      setFormError(err instanceof Error ? err.message : "Не удалось сохранить");
    } finally {
      setBusy(false);
    }
  };

  const retryDiagnostic = async (event: IndexerDiagnosticEvent) => {
    setBusy(true);
    setError(null);
    try {
      await api.checkTitle(
        event.tmdb_id,
        event.media_type === "tv" ? "tv" : "movie",
      );
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Повторный поиск не удался");
    } finally {
      setBusy(false);
    }
  };

  const resolveDiagnostic = async (event: IndexerDiagnosticEvent) => {
    setBusy(true);
    setError(null);
    try {
      await api.resolveIndexerDiagnostic(event.id);
      setDiagnostics((prev) => prev.filter((item) => item.id !== event.id));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Не удалось отметить событие");
    } finally {
      setBusy(false);
    }
  };

  const remove = async (item: InstalledIndexer) => {
    setBusy(true);
    setError(null);
    try {
      const result = await api.deleteProwlarrIndexer(item.id);
      setItems(result.items);
      setConfirmDelete(null);
      setStatus(await api.indexerStatus().catch(() => null));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Не удалось удалить");
    } finally {
      setBusy(false);
    }
  };

  const trackers = items.filter((item) => !item.is_proxy);
  const proxies = items.filter((item) => item.is_proxy);

  const filteredSchema = useMemo(() => {
    const query = schemaQuery.trim().toLowerCase();
    return schema
      .filter(
        (item) =>
          !query ||
          item.name.toLowerCase().includes(query) ||
          item.definition_name.toLowerCase().includes(query),
      )
      .slice(0, 80);
  }, [schema, schemaQuery]);

  const active = mode === "edit" ? editing : detail;
  const visibleFields = (active?.fields ?? []).filter(
    (field) => !field.advanced && field.type !== "info" && field.type !== "cardigannCaptcha",
  );
  const advancedFields = (active?.fields ?? []).filter(
    (field) => field.advanced && field.type !== "info" && field.type !== "cardigannCaptcha",
  );
  const notes = (active?.fields ?? []).filter(
    (field) => field.type === "info" || field.type === "cardigannCaptcha",
  );

  const renderField = (field: IndexerField) => {
    const value = values[field.name];
    const label = fieldLabel(field);
    const unit = field.unit
      ? UNIT_LABELS[field.unit.toLowerCase()] || field.unit
      : "";
    const labelWithUnit =
      unit && !label.toLowerCase().includes(unit.toLowerCase())
        ? `${label}, ${unit}`
        : label;
    const help = fieldHelp(field);
    if (field.type === "checkbox") {
      return (
        <label className="settings-check" key={field.name}>
          <input
            type="checkbox"
            checked={Boolean(value)}
            onChange={(event) => setValue(field.name, event.target.checked)}
          />
          {label}
        </label>
      );
    }
    if (field.type === "select") {
      return (
        <label className="settings-field" key={field.name}>
          <span>{label}</span>
          <select
            className="input"
            value={String(value ?? "")}
            onChange={(event) => {
              const option = field.select_options.find(
                (item) => String(item.value) === event.target.value,
              );
              setValue(field.name, option ? option.value : event.target.value);
            }}
          >
            <option value="">по умолчанию</option>
            {field.select_options.map((option) => (
              <option key={String(option.value)} value={String(option.value)}>
                {optionLabel(option.value, option.name)}
              </option>
            ))}
          </select>
        </label>
      );
    }
    if (field.type === "number") {
      return (
        <label className="settings-field" key={field.name}>
          <span>{labelWithUnit}</span>
          <input
            className="input"
            type="number"
            step={field.is_float ? "0.1" : "1"}
            value={String(value ?? "")}
            placeholder="по умолчанию"
            onChange={(event) =>
              setValue(
                field.name,
                event.target.value === "" ? "" : Number(event.target.value),
              )
            }
          />
        </label>
      );
    }
    return (
      <label className="settings-field" key={field.name}>
        <span>{label}</span>
        <input
          className="input"
          type={field.type === "password" ? "password" : "text"}
          value={String(value ?? "")}
          placeholder={
            field.type === "password" && field.has_value
              ? "•••••••• — оставьте пустым, чтобы не менять"
              : "по умолчанию"
          }
          onChange={(event) => setValue(field.name, event.target.value)}
          autoComplete={field.type === "password" ? "new-password" : "off"}
        />
        {help && <small className="hint">{help}</small>}
      </label>
    );
  };

  if (mode !== "list") {
    return (
      <section className="title-section" ref={rootRef} style={{ scrollMarginTop: 90 }}>
        <div className="settings-head">
          <h2>{mode === "add" ? "Добавить индексатор" : "Изменить индексатор"}</h2>
          <button className="btn btn-ghost" type="button" onClick={resetForm}>
            Назад к списку
          </button>
        </div>

        {formError && <p className="form-error">{formError}</p>}

        {mode === "edit" && !editing && !formError && (
          <div className="page-center">
            <div className="spinner" />
          </div>
        )}

        {mode === "add" && !detail && (
          <>
            <p className="muted">
              Выберите трекер из схемы Prowlarr. Настройки сохраняются в Prowlarr.
            </p>
            <label className="settings-field">
              <span>Поиск по названию</span>
              <input
                className="input"
                value={schemaQuery}
                placeholder="например, tracker"
                onChange={(event) => setSchemaQuery(event.target.value)}
              />
            </label>
            <div className="indexer-picker">
              {filteredSchema.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  className="indexer-picker-item"
                  onClick={() => void chooseSchema(item)}
                >
                  <strong>{item.name}</strong>
                  <small className="muted">
                    {privacyLabel(item.privacy)} · {item.language} ·{" "}
                    {item.definition_name}
                  </small>
                </button>
              ))}
              {filteredSchema.length === 0 && (
                <p className="muted">Ничего не найдено.</p>
              )}
            </div>
          </>
        )}

        {active && (
          <>
            <p className="muted">
              {/[а-яё]/i.test(active.description) && (
                <>{stripHtml(active.description)}{" "}</>
              )}
              {active.info_link && (
                <a href={active.info_link} target="_blank" rel="noreferrer">
                  Описание на wiki
                </a>
              )}
            </p>
            <label className="settings-field">
              <span>Название в Prowlarr</span>
              <input
                className="input"
                value={name}
                onChange={(event) => setName(event.target.value)}
              />
            </label>

            {notes.map((field) => {
              const note = noteText(field);
              return note ? (
                <p className="hint" key={field.name}>
                  {note}
                </p>
              ) : null;
            })}

            <div className="indexer-form-grid">
              {visibleFields.map(renderField)}
            </div>

            {advancedFields.length > 0 && (
              <details className="indexer-advanced">
                <summary>Дополнительные параметры</summary>
                <p className="hint">
                  Необязательные настройки Prowlarr. Пустое поле означает
                  значение по умолчанию — менять их без необходимости не нужно.
                </p>
                <div className="indexer-form-grid">
                  {advancedFields.map(renderField)}
                </div>
              </details>
            )}

            <div className="settings-row">
              <label className="settings-check">
                <input
                  type="checkbox"
                  checked={proxyEnabled}
                  onChange={(event) => setProxyEnabled(event.target.checked)}
                />
                Использовать в поиске CinePick (Torznab-прокси)
              </label>
              {proxyEnabled && (
                <>
                  <div className="indexer-form-grid">
                    <label className="settings-field">
                      <span>Тип</span>
                      <select
                        className="input"
                        value={proxyMedia}
                        onChange={(event) => {
                          const media = event.target.value === "tv" ? "tv" : "movie";
                          setProxyMedia(media);
                          setProxyProfile(PROFILE_OPTIONS[media][0].value);
                        }}
                      >
                        <option value="movie">Фильмы</option>
                        <option value="tv">Сериалы</option>
                      </select>
                    </label>
                    <label className="settings-field">
                      <span>Профиль</span>
                      <select
                        className="input"
                        value={proxyProfile}
                        onChange={(event) => setProxyProfile(event.target.value)}
                      >
                        {PROFILE_OPTIONS[proxyMedia].map((option) => (
                          <option key={option.value} value={option.value}>
                            {option.label}
                          </option>
                        ))}
                      </select>
                    </label>
                    <label className="settings-field">
                      <span>Slug для CinePick</span>
                      <input
                        className="input"
                        value={proxySlug}
                        onChange={(event) => setProxySlug(event.target.value)}
                      />
                    </label>
                    <label className="settings-field">
                      <span>Приоритет</span>
                      <input
                        className="input"
                        type="number"
                        value={proxyPriority}
                        onChange={(event) =>
                          setProxyPriority(Number(event.target.value))
                        }
                      />
                    </label>
                  </div>
                  <label className="settings-check">
                    <input
                      type="checkbox"
                      checked={proxyWatch}
                      onChange={(event) => setProxyWatch(event.target.checked)}
                    />
                    Следить за доступностью этого индексатора
                  </label>
                  <p className="hint">
                    Приоритет меньше — выше в выдаче. «Следить» лучше включать
                    только у одного индексатора.
                  </p>
                </>
              )}
            </div>

            {testResult && (
              <p className={testResult.ok ? "form-warning" : "form-error"}>
                {testResult.ok
                  ? "Проверка пройдена"
                  : `Проверка не прошла: ${testResult.message}`}
              </p>
            )}
            <div className="settings-actions">
              <button
                className="btn btn-ghost"
                type="button"
                onClick={test}
                disabled={busy}
              >
                {busy ? "Проверяем…" : "Проверить"}
              </button>
              <button
                className="btn btn-primary"
                type="button"
                onClick={save}
                disabled={busy}
              >
                {busy ? "Сохраняем…" : "Сохранить"}
              </button>
            </div>
          </>
        )}
      </section>
    );
  }

  return (
    <section className="title-section">
      <div className="settings-head">
        <h2>Индексаторы</h2>
        <div className="settings-actions">
          <button className="btn btn-ghost" type="button" onClick={() => void load()}>
            Обновить
          </button>
          <button className="btn btn-primary" type="button" onClick={startAdd}>
            Добавить
          </button>
        </div>
      </div>
      <p className="muted">
        Добавление, проверка и удаление выполняются через официальный API
        Prowlarr. Новые трекеры сразу попадают в поиск CinePick, если включён
        Torznab-прокси.
      </p>

      {status && status.disabled.length > 0 && (
        <div className="settings-row indexer-issues">
          <div className="settings-head">
            <strong>Автоматически отключены Prowlarr</strong>
            <span className="badge badge-danger">{status.disabled.length}</span>
          </div>
          {status.disabled.map((issue) => (
            <div key={issue.id} className="indexer-issue">
              <p>
                <strong>{issue.name}</strong> — {issue.reason}
              </p>
              {issue.detail && issue.detail !== issue.reason && (
                <p className="hint">{issue.detail}</p>
              )}
              <p className="hint">
                Prowlarr включит снова автоматически: {formatTill(issue.disabled_till)}
              </p>
            </div>
          ))}
        </div>
      )}

      {status && status.health.length > 0 && (
        <div className="settings-row indexer-issues">
          <div className="settings-head">
            <strong>Предупреждения Prowlarr</strong>
          </div>
          {status.health.map((item, index) => (
            <p className="hint" key={`${item.source}-${index}`}>
              {item.message}
            </p>
          ))}
        </div>
      )}

      {diagnostics.length > 0 && (
        <div className="settings-row indexer-diagnostics">
          <div className="settings-head">
            <strong>Почему не скачивается</strong>
            <span className="badge badge-danger">{diagnostics.length}</span>
          </div>
          <p className="hint">
            События за последние 14 дней. Для каждой причины показаны настройки,
            которые нужно проверить или включить.
          </p>
          {diagnostics.map((event) => (
            <details className="diagnostic-item" key={event.id}>
              <summary>
                <strong>{event.title_name || `TMDb ${event.tmdb_id}`}</strong>
                {" · "}
                {event.recommendation.title}
                <span className={`badge ${event.stage === "search" ? "badge-lang" : "badge-danger"}`}>
                  {event.stage === "search"
                    ? "поиск"
                    : event.stage === "download"
                      ? "скачивание"
                      : "импорт"}
                </span>
                {event.occurrences > 1 && (
                  <span className="badge badge-lang">×{event.occurrences}</span>
                )}
              </summary>
              <p>{event.recommendation.why}</p>
              {event.message && <p className="hint">{event.message}</p>}
              {event.indexer && (
                <p className="hint">Индексатор: {event.indexer}</p>
              )}
              <ul className="diagnostic-actions">
                {event.recommendation.actions.map((action) => (
                  <li key={action}>{action}</li>
                ))}
              </ul>
              {event.recommendation.settings.length > 0 && (
                <div className="diagnostic-settings">
                  {event.recommendation.settings.map((setting) => (
                    <span className="diagnostic-setting" key={`${setting.where}-${setting.name}`}>
                      <strong>{setting.where}</strong>
                      {" · "}
                      {setting.name}
                      {" = "}
                      {setting.value}
                    </span>
                  ))}
                </div>
              )}
              <div className="settings-actions">
                <button
                  className="btn btn-ghost"
                  type="button"
                  onClick={() => void retryDiagnostic(event)}
                  disabled={busy}
                >
                  Повторить поиск
                </button>
                <button
                  className="btn btn-ghost"
                  type="button"
                  onClick={() => void resolveDiagnostic(event)}
                  disabled={busy}
                >
                  Пометить решённым
                </button>
              </div>
            </details>
          ))}
        </div>
      )}

      {error && <p className="form-error">{error}</p>}
      {loading ? (
        <div className="page-center">
          <div className="spinner" />
        </div>
      ) : (
        <div className="settings-list">
          {trackers.length === 0 && (
            <p className="muted">В Prowlarr пока нет добавленных индексаторов.</p>
          )}
          {trackers.map((item) => (
            <div className="settings-row" key={item.id}>
              <div className="settings-head">
                <strong>{item.name}</strong>
                <span
                  className={`badge ${item.enable ? "badge-ok" : "badge-lang"}`}
                >
                  {item.enable ? "включён" : "выключен"}
                </span>
              </div>
              <p className="muted">
                {privacyLabel(item.privacy)} · {item.implementation}
                {item.auth_fields.length > 0
                  ? ` · авторизация: ${item.auth_fields.join(", ")}`
                  : " · без логина"}
              </p>
              {item.proxy.length > 0 && (
                <p className="hint">
                  CinePick:{" "}
                  {item.proxy
                    .map((proxy) => `${proxy.media}/${proxy.profile} · ${proxy.slug}`)
                    .join(", ")}
                </p>
              )}
              <div className="settings-actions">
                <button
                  className="btn btn-ghost"
                  type="button"
                  onClick={() => void startEdit(item)}
                >
                  Изменить
                </button>
                {confirmDelete === item.id ? (
                  <>
                    <button
                      className="btn btn-ghost"
                      type="button"
                      onClick={() => setConfirmDelete(null)}
                    >
                      Отмена
                    </button>
                    <button
                      className="btn btn-primary"
                      type="button"
                      onClick={() => void remove(item)}
                      disabled={busy}
                    >
                      Да, удалить
                    </button>
                  </>
                ) : (
                  <button
                    className="btn btn-ghost"
                    type="button"
                    onClick={() => setConfirmDelete(item.id)}
                  >
                    Удалить
                  </button>
                )}
              </div>
            </div>
          ))}
        </div>
      )}

      {proxies.length > 0 && (
        <div className="settings-row indexer-proxies">
          <div className="settings-head">
            <strong>Torznab-прокси</strong>
            <span className="badge badge-lang">{proxies.length}</span>
          </div>
          <p className="hint">
            Служебные подключения Prowlarr к Torznab-прокси CinePick. Внешние
            Torznab-прокси (например, rtproxy) остаются в списке индексаторов
            выше и настраиваются там.
          </p>
          {proxies.map((item) => {
            const source = item.source_indexer_id
              ? items.find(
                  (row) => row.id === item.source_indexer_id && !row.is_proxy,
                )
              : undefined;
            const link = source?.proxy.find(
              (proxy) => proxy.slug === item.torznab_slug,
            );
            return (
              <div className="indexer-proxy-row" key={item.id}>
                <div className="settings-head">
                  <span>{item.name}</span>
                  <span
                    className={`badge ${item.enable ? "badge-ok" : "badge-lang"}`}
                  >
                    {item.enable ? "включён" : "выключен"}
                  </span>
                </div>
                {link && (
                  <p className="hint">
                    CinePick: {link.media}/{link.profile} · {link.slug}
                  </p>
                )}
                {item.base_url && <p className="hint">{item.base_url}</p>}
                {source && (
                  <div className="settings-actions">
                    <button
                      className="btn btn-ghost"
                      type="button"
                      onClick={() => void startEdit(source)}
                    >
                      Изменить
                    </button>
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </section>
  );
}
