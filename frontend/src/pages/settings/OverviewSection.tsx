import type {
  IndexerAuth,
  IndexerWatch,
  IptvSettings,
  ServiceSettings,
  WebAuth,
} from "../../types";
import type { SettingsSection } from "../../settingsSections";

interface Props {
  services: ServiceSettings[];
  watch: IndexerWatch | null;
  indexers: IndexerAuth[];
  webAuth: WebAuth | null;
  iptv: IptvSettings | null;
  libraryCount: number;
  onGo: (section: SettingsSection) => void;
}

export default function OverviewSection({
  services,
  watch,
  indexers,
  webAuth,
  iptv,
  libraryCount,
  onGo,
}: Props) {
  const configured = services.filter((service) => service.configured).length;
  const indexerState = watch?.last
    ? watch.last.ok
      ? "доступен"
      : "недоступен"
    : "нет данных";

  const rows: Array<{
    label: string;
    value: string;
    hint: string;
    section: SettingsSection;
  }> = [
    {
      label: "Сервисы",
      value: `${configured} из ${services.length} подключены`,
      hint: "TMDb, Jellyfin, Prowlarr, Radarr, Sonarr, Jellyseerr и qBittorrent.",
      section: "services",
    },
    {
      label: "Индексатор",
      value: indexerState,
      hint: "Доступность и расписание работы Prowlarr.",
      section: "indexers",
    },
    {
      label: "Приватные индексаторы",
      value: indexers.length
        ? `${indexers.length} · включено ${indexers.filter((item) => item.enable).length}`
        : "не найдены",
      hint: "Логины и пароли хранятся в Prowlarr.",
      section: "indexers",
    },
    {
      label: "Доступ по сети",
      value: webAuth?.enabled ? "пароль включён" : "без пароля",
      hint: "Basic-авторизация для входа по локальной сети.",
      section: "network",
    },
    {
      label: "Телевидение",
      value: iptv?.configured ? "плейлист настроен" : "не настроено",
      hint: "M3U-плейлист и программа передач XMLTV.",
      section: "iptv",
    },
    {
      label: "Медиатека",
      value: libraryCount ? `${libraryCount} библиотек` : "библиотеки не найдены",
      hint: "Пути Jellyfin, Radarr и Sonarr.",
      section: "library",
    },
  ];

  return (
    <section className="title-section">
      <h2>Обзор</h2>
      <p className="muted">
        Короткая сводка по настройкам. Подключённые сервисы и доступность
        индексатора обновляются на сервере; остальные значения — из текущей
        конфигурации.
      </p>
      <div className="settings-list">
        {rows.map((row) => (
          <div className="settings-row" key={row.label}>
            <div className="settings-head">
              <strong>{row.label}</strong>
              <span className="badge badge-lang">{row.value}</span>
            </div>
            <p className="muted">{row.hint}</p>
            <div className="settings-actions">
              <button
                className="btn btn-ghost"
                type="button"
                onClick={() => onGo(row.section)}
              >
                Настроить
              </button>
            </div>
          </div>
        ))}
      </div>
    </section>
  );
}
