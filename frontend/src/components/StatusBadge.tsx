import type { Status } from "../types";

const LABELS: Record<Status, string> = {
  in_library: "В медиатеке",
  imported: "Скачано",
  failed: "Ошибка загрузки",
  library_low_quality: "Ниже профиля",
  requestable: "Можно запросить",
  requested: "Запрошено",
  downloading: "Скачивается",
  upcoming: "Скоро",
  no_release: "Нет релиза",
  quality_unknown: "Проверка недоступна",
};

export default function StatusBadge({
  status,
  warning,
}: {
  status: Status;
  warning?: string | null;
}) {
  const label =
    status === "quality_unknown" && warning?.includes("не выполнялась")
      ? "Не проверялось"
      : LABELS[status];
  return <span className={`badge badge-${status}`}>{label}</span>;
}
