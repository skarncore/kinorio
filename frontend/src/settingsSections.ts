export type SettingsSection =
  | "overview"
  | "appearance"
  | "services"
  | "indexers"
  | "network"
  | "iptv"
  | "downloads"
  | "qbittorrent"
  | "notifications"
  | "release"
  | "tv"
  | "library"
  | "previews"
  | "diagnostics"
  | "about";

export const SETTINGS_SECTIONS: { id: SettingsSection; label: string }[] = [
  { id: "overview", label: "Обзор" },
  { id: "appearance", label: "Оформление" },
  { id: "services", label: "Сервисы" },
  { id: "indexers", label: "Индексаторы" },
  { id: "network", label: "Доступ по сети" },
  { id: "iptv", label: "IPTV" },
  { id: "downloads", label: "Загрузки" },
  { id: "qbittorrent", label: "qBittorrent" },
  { id: "notifications", label: "Уведомления" },
  { id: "release", label: "Переиндексация" },
  { id: "tv", label: "Android TV" },
  { id: "library", label: "Медиатека" },
  { id: "previews", label: "Превью" },
  { id: "diagnostics", label: "Диагностика" },
  { id: "about", label: "О программе" },
];

export const DEFAULT_SETTINGS_SECTION: SettingsSection = "overview";

export function sectionFromHash(hash: string): SettingsSection {
  const value = hash.replace(/^#/, "");
  return SETTINGS_SECTIONS.some((item) => item.id === value)
    ? (value as SettingsSection)
    : DEFAULT_SETTINGS_SECTION;
}
