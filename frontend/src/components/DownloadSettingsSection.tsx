import { useEffect, useState } from "react";
import { api } from "../api";
import type {
  DownloadPlan,
  DownloadProfile,
  DownloadSettings,
  QualityProfiles,
} from "../types";
import {
  CHANNEL_LABELS,
  CODEC_LABELS,
  SOURCE_LABELS,
  estimateSize,
  sizeLabel,
  sourcesFor,
} from "../downloads";

const MOVIE_QUALITIES = ["1080p", "4k"] as const;
const SERIES_QUALITIES = ["720p", "1080p", "4k"] as const;
const CODECS = ["h264", "h265", "av1"];
const CHANNELS = ["2.0", "5.1", "7.1"];

type Kind = "movie" | "series";

interface Preset {
  label: string;
  profile: DownloadProfile;
}

function preset(
  quality: DownloadProfile["quality"],
  sources: string[],
  codecs: string[],
  lossless: boolean,
): Preset {
  return {
    label: "",
    profile: {
      quality,
      sources,
      codecs,
      channels: "5.1",
      channels_only: false,
      lossless,
      lossless_only: false,
    },
  };
}

const MOVIE_PRESETS: Preset[] = [
  { ...preset("1080p", ["web-dl", "webrip"], ["h265"], false), label: "Экономно" },
  { ...preset("1080p", ["web-dl", "bdrip"], ["h264", "h265"], true), label: "Оптимально" },
  {
    ...preset("1080p", ["web-dl", "bdrip", "remux"], ["h264", "h265"], true),
    label: "Максимум 1080p",
  },
  { ...preset("4k", ["web-dl"], ["h265"], true), label: "4K WEB" },
  { ...preset("4k", ["web-dl", "remux"], ["h265"], true), label: "4K максимум" },
];

const SERIES_PRESETS: Preset[] = [
  { ...preset("720p", ["web-dl", "webrip"], ["h265"], false), label: "Экономно 720p" },
  { ...preset("1080p", ["web-dl", "bdrip"], ["h264", "h265"], false), label: "Оптимально 1080p" },
  {
    ...preset("1080p", ["web-dl", "bdrip", "remux"], ["h264", "h265"], false),
    label: "Максимум 1080p",
  },
  { ...preset("4k", ["web-dl"], ["h265"], false), label: "4K WEB" },
];

function ProfileCard({
  title,
  kind,
  profile,
  onChange,
}: {
  title: string;
  kind: Kind;
  profile: DownloadProfile;
  onChange: (profile: DownloadProfile) => void;
}) {
  const qualities = kind === "movie" ? MOVIE_QUALITIES : SERIES_QUALITIES;
  const presets = kind === "movie" ? MOVIE_PRESETS : SERIES_PRESETS;
  const available = sourcesFor(profile.quality);
  const estimate = estimateSize(profile);

  const setQuality = (quality: DownloadProfile["quality"]) => {
    const allowed = sourcesFor(quality);
    onChange({
      ...profile,
      quality,
      sources: profile.sources.filter((source) => allowed.includes(source)),
      codecs: quality === "4k" ? profile.codecs.filter((codec) => codec !== "h264") : profile.codecs,
    });
  };

  const toggle = (list: string[], value: string): string[] =>
    list.includes(value) ? list.filter((item) => item !== value) : [...list, value];

  return (
    <div className="download-card">
      <div className="settings-head">
        <strong>{title}</strong>
      </div>

      <div className="download-block">
        <span className="muted">Целевое качество</span>
        <div className="download-options">
          {qualities.map((quality) => (
            <label key={quality} className="download-option">
              <input
                type="radio"
                name={`quality-${kind}`}
                checked={profile.quality === quality}
                onChange={() => setQuality(quality)}
              />
              {quality === "4k" ? "4K" : quality}
            </label>
          ))}
        </div>
      </div>

      <div className="download-block">
        <span className="muted">Источники</span>
        <div className="download-options">
          {Object.entries(SOURCE_LABELS).map(([source, label]) => (
            <label
              key={source}
              className={`download-option${available.includes(source) ? "" : " disabled"}`}
            >
              <input
                type="checkbox"
                disabled={!available.includes(source)}
                checked={profile.sources.includes(source)}
                onChange={() =>
                  onChange({ ...profile, sources: toggle(profile.sources, source) })
                }
              />
              {label}
            </label>
          ))}
        </div>
        <p className="hint">
          CAM/TS/TC/SCR запрещены всегда — их нет в списке.
        </p>
      </div>

      <div className="download-block">
        <span className="muted">Кодеки</span>
        <div className="download-options">
          {CODECS.map((codec) => (
            <label key={codec} className="download-option">
              <input
                type="checkbox"
                checked={profile.codecs.includes(codec)}
                onChange={() =>
                  onChange({ ...profile, codecs: toggle(profile.codecs, codec) })
                }
              />
              {CODEC_LABELS[codec]}
            </label>
          ))}
        </div>
      </div>

      <div className="download-block">
        <span className="muted">Звук — предпочитать</span>
        <div className="download-options">
          {CHANNELS.map((channels) => (
            <label key={channels} className="download-option">
              <input
                type="radio"
                name={`channels-${kind}`}
                checked={profile.channels === channels}
                onChange={() =>
                  onChange({ ...profile, channels: channels as DownloadProfile["channels"] })
                }
              />
              {CHANNEL_LABELS[channels]}
            </label>
          ))}
        </div>
        <label
          className={`download-option${profile.channels === "2.0" ? " disabled" : ""}`}
        >
          <input
            type="checkbox"
            disabled={profile.channels === "2.0"}
            checked={profile.channels_only}
            onChange={() =>
              onChange({ ...profile, channels_only: !profile.channels_only })
            }
          />
          требовать минимум выбранные каналы
        </label>
        <p className="hint">
          Без этого скачается и 2.0, если многоканального варианта нет.
        </p>
        <label className="download-option">
          <input
            type="checkbox"
            checked={profile.lossless}
            onChange={() =>
              onChange({
                ...profile,
                lossless: !profile.lossless,
                lossless_only: profile.lossless ? false : profile.lossless_only,
              })
            }
          />
          предпочитать lossless, если он есть
        </label>
        <label className={`download-option${profile.lossless ? "" : " disabled"}`}>
          <input
            type="checkbox"
            disabled={!profile.lossless}
            checked={profile.lossless_only}
            onChange={() =>
              onChange({ ...profile, lossless_only: !profile.lossless_only })
            }
          />
          требовать только lossless
        </label>
        <p className="hint">
          Без lossless скачается AC3/DD+ 5.1 — закачка не сорвётся.
        </p>
      </div>

      <div className="download-block">
        <span className="muted">Пресеты</span>
        <div className="download-presets">
          {presets.map((item) => (
            <button
              key={item.label}
              type="button"
              className="btn btn-ghost"
              onClick={() => onChange({ ...item.profile })}
            >
              {item.label}
            </button>
          ))}
        </div>
      </div>

      <div className="download-size">
        <strong>
          {kind === "movie"
            ? `На фильм: ${estimate ? sizeLabel(estimate.film) : "—"}`
            : `На эпизод: ${estimate ? sizeLabel(estimate.episode) : "—"}`}
        </strong>
        {estimate && (
          <span className="muted">
            {" · "}
            {kind === "movie"
              ? `эпизод сериала: ${sizeLabel(estimate.episode)}`
              : `полный фильм: ${sizeLabel(estimate.film)}`}
          </span>
        )}
      </div>
    </div>
  );
}

export default function DownloadSettingsSection() {
  const [settings, setSettings] = useState<DownloadSettings | null>(null);
  const [profiles, setProfiles] = useState<QualityProfiles>({ radarr: [], sonarr: [] });
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [plan, setPlan] = useState<DownloadPlan | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api
      .downloadSettings()
      .then((loaded) => {
        const known = (profile: DownloadProfile): DownloadProfile => ({
          ...profile,
          sources: profile.sources.filter((source) => source in SOURCE_LABELS),
        });
        setSettings({ ...loaded, movie: known(loaded.movie), series: known(loaded.series) });
      })
      .catch(() => setSettings(null));
    api
      .qualityProfiles()
      .then(setProfiles)
      .catch(() => setProfiles({ radarr: [], sonarr: [] }));
  }, []);

  const update = (kind: Kind, profile: DownloadProfile) => {
    setSettings((prev) => (prev ? { ...prev, [kind]: profile } : prev));
    setMessage(null);
  };

  const updateProfile = (key: string, value: number) => {
    setSettings((prev) =>
      prev ? { ...prev, profiles: { ...prev.profiles, [key]: value } } : prev,
    );
    setMessage(null);
  };

  const save = async () => {
    if (!settings) return;
    setSaving(true);
    setError(null);
    setMessage(null);
    try {
      setSettings(await api.updateDownloadSettings(settings));
      setMessage("Сохранено");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Не удалось сохранить");
    } finally {
      setSaving(false);
    }
  };

  const preview = async () => {
    setBusy(true);
    setError(null);
    try {
      setPlan(await api.downloadPlan());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Не удалось получить план");
    } finally {
      setBusy(false);
    }
  };

  const apply = async () => {
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      const result = await api.applyDownloadPlan();
      const failed = result.failed || {};
      const names = Object.values(result.applied).map((item) => item.name);
      const failedText = Object.entries(failed)
        .map(([key, message]) => `${key}: ${message}`)
        .join("; ");
      if (names.length) {
        setMessage(
          `Профили обновлены: ${names.join(", ")}${
            failedText ? `. Ошибки: ${failedText}` : ""
          }`,
        );
      } else if (failedText) {
        setError(`Не удалось применить профили: ${failedText}`);
        return;
      } else {
        setMessage("Профили обновлены");
      }
      setPlan(null);
      setSettings(await api.downloadSettings());
      setProfiles(await api.qualityProfiles());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Не удалось применить профили");
    } finally {
      setBusy(false);
    }
  };

  if (!settings) return null;

  const profileSelect = (key: string, label: string, options: { id: number; name: string }[]) => (
    <label className="download-option">
      {label}
      <select
        className="input"
        value={settings.profiles[key] ?? ""}
        onChange={(event) => updateProfile(key, Number(event.target.value))}
        disabled={!options.length}
      >
        {!options.length && <option value="">недоступно</option>}
        {options.map((item) => (
          <option key={item.id} value={item.id}>
            {item.name}
          </option>
        ))}
      </select>
    </label>
  );

  const scoreSelect = (
    key:
      | "ru_priority_score"
      | "ru_dub_score"
      | "ru_mvo_score"
      | "ru_dvo_score"
      | "ru_avo_score",
    label: string,
    options: number[],
  ) => (
    <label className="download-option">
      {label}
      <select
        className="input"
        value={settings[key]}
        onChange={(event) =>
          setSettings({ ...settings, [key]: Number(event.target.value) })
        }
      >
        {options.map((value) => (
          <option key={value} value={value}>
            {value > 0 ? `+${value}` : value}
          </option>
        ))}
      </select>
    </label>
  );

  return (
    <div className="download-settings">
      <div className="download-grid">
        <ProfileCard
          title="Фильмы"
          kind="movie"
          profile={settings.movie}
          onChange={(profile) => update("movie", profile)}
        />
        <ProfileCard
          title="Сериалы"
          kind="series"
          profile={settings.series}
          onChange={(profile) => update("series", profile)}
        />
      </div>

      <div className="download-block">
        <span className="muted">Типы озвучки</span>
        <div className="download-options studio-options">
          {settings.ru_type_options.map((type) => {
            const selected = settings.ru_types.includes(type.id);
            return (
              <label key={type.id} className="download-option">
                <input
                  type="checkbox"
                  checked={selected}
                  onChange={() => {
                    const next = selected
                      ? settings.ru_types.filter((item) => item !== type.id)
                      : [...settings.ru_types, type.id];
                    setSettings({ ...settings, ru_types: next });
                    setMessage(null);
                  }}
                />
                {type.label}
              </label>
            );
          })}
        </div>
        <p className="hint">
          Отмеченные типы считаются русской озвучкой. По умолчанию все:
          дубляж, MVO, DVO и AVO/VO.
        </p>
      </div>

      <div className="download-block">
        <span className="muted">Русские озвучки</span>
        <div className="download-options studio-options">
          {settings.ru_studio_options.map((studio) => {
            const selected = settings.ru_studios.includes(studio.id);
            return (
              <label key={studio.id} className="download-option">
                <input
                  type="checkbox"
                  checked={selected}
                  onChange={() => {
                    const next = selected
                      ? settings.ru_studios.filter((item) => item !== studio.id)
                      : [...settings.ru_studios, studio.id];
                    setSettings({ ...settings, ru_studios: next });
                    setMessage(null);
                  }}
                />
                {studio.label}
              </label>
            );
          })}
        </div>
        <p className="hint">
          Отмеченные студии считаются русской озвучкой: без них релиз не пройдёт
          проверку звука.
        </p>
      </div>

      <div className="download-block">
        <span className="muted">Приоритетные студии</span>
        <div className="download-options studio-options">
          {settings.ru_studio_options.map((studio) => {
            const selected = settings.ru_priority_studios.includes(studio.id);
            return (
              <label key={studio.id} className="download-option">
                <input
                  type="checkbox"
                  checked={selected}
                  onChange={() => {
                    const next = selected
                      ? settings.ru_priority_studios.filter(
                          (item) => item !== studio.id,
                        )
                      : [...settings.ru_priority_studios, studio.id];
                    setSettings({ ...settings, ru_priority_studios: next });
                    setMessage(null);
                  }}
                />
                {studio.label}
              </label>
            );
          })}
        </div>
        <p className="hint">
          Приоритетные студии получают дополнительные баллы и выбираются раньше
          остальных. Студия должна быть отмечена и в списке русских озвучек.
        </p>
      </div>

      <div className="download-block">
        <span className="muted">Веса озвучки</span>
        <div className="download-options">
          {scoreSelect("ru_priority_score", "Приоритетная студия", [0, 10, 20, 30, 40])}
          {scoreSelect("ru_dub_score", "Дубляж", [0, 10, 20, 30])}
          {scoreSelect("ru_mvo_score", "Многоголосая", [0, 5, 10, 20])}
          {scoreSelect("ru_dvo_score", "Двухголосая", [0, 5, 10])}
          {scoreSelect("ru_avo_score", "Одноголосая", [-30, -20, -10, 0])}
        </div>
        <p className="hint">
          Базовая русская озвучка = 100. Приоритет и тип добавляют баллы, AVO
          может штрафоваться. Если AVO разрешён, порог опускается на его штраф,
          чтобы единственная доступная дорожка не отбрасывалась.
        </p>
      </div>

      <div className="download-block">
        <span className="muted">Профили в Radarr / Sonarr</span>
        <div className="profile-groups">
          <div className="profile-group">
            <strong className="profile-group-title">Radarr</strong>
            {profileSelect("radarr", "1080p", profiles.radarr)}
            {profileSelect("radarr_4k", "4K", profiles.radarr)}
            {profileSelect("radarr_animation", "Мультфильмы 1080p", profiles.radarr)}
            {profileSelect("radarr_animation_4k", "Мультфильмы 4K", profiles.radarr)}
            {profileSelect("radarr_anime", "Аниме 1080p", profiles.radarr)}
            {profileSelect("radarr_anime_4k", "Аниме 4K", profiles.radarr)}
          </div>
          <div className="profile-group">
            <strong className="profile-group-title">Sonarr</strong>
            {profileSelect("sonarr", "1080p", profiles.sonarr)}
            {profileSelect("sonarr_720p", "720p", profiles.sonarr)}
            {profileSelect("sonarr_4k", "4K", profiles.sonarr)}
            {profileSelect("sonarr_anime", "Аниме 1080p", profiles.sonarr)}
            {profileSelect("sonarr_anime_4k", "Аниме 4K", profiles.sonarr)}
          </div>
        </div>
        <p className="hint">
          Это профили качества, которые Radarr и Sonarr применяют при закачке.
          Чекбоксы выше задают наши проверки и превью размера.
        </p>
      </div>

      <div className="download-block">
        <span className="muted">Исключения</span>
        <div className="download-options">
          <label className="download-option">
            <input
              type="checkbox"
              checked={settings.exclude_3d}
              onChange={(event) => {
                setSettings({ ...settings, exclude_3d: event.target.checked });
                setMessage(null);
              }}
            />
            Не брать 3D-релизы (Half-OU / SBS)
          </label>
        </div>
        <p className="hint">
          Отсекает 3D-раздачи в Radarr-профилях и в preflight. Чтобы изменения
          профилей применились, нажмите «Применить» ниже.
        </p>
      </div>

      {plan && (
        <div className="download-plan">
          {Object.entries(plan).map(([key, item]) => (
            <div key={key} className="download-plan-row">
              <strong>{item.name}</strong>
              <span className="muted">
                {item.allowed.length ? item.allowed.join(", ") : "нет качеств"}
              </span>
              <span className="muted">
                звук: {item.channels}
                {item.channels_only ? " (только)" : " (предпочтение)"} · порог
                скора: {item.min_format_score}
                {item.create_channels ? " · создаст custom format каналов" : ""}
                {item.create_lossless ? " · создаст custom format Lossless" : ""}
              </span>
            </div>
          ))}
        </div>
      )}

      {error && <p className="form-error">{error}</p>}
      <div className="settings-actions">
        <button className="btn btn-primary" onClick={save} disabled={saving || busy}>
          {saving ? "Сохраняем…" : "Сохранить"}
        </button>
        <button className="btn btn-ghost" onClick={preview} disabled={busy}>
          Предпросмотр профилей
        </button>
        <button
          className="btn btn-ghost"
          onClick={apply}
          disabled={busy || !plan}
          title={plan ? "" : "Сначала покажите предпросмотр"}
        >
          Применить в Radarr/Sonarr
        </button>
        {message && <span className="muted">{message}</span>}
      </div>
    </div>
  );
}
