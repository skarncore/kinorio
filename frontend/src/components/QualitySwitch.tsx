import type { RequestQuality } from "../requests";

const OPTIONS: { id: RequestQuality; label: string; hint: string }[] = [
  { id: "1080p", label: "1080p", hint: "Full HD — профиль качества Radarr/Sonarr по умолчанию" },
  { id: "4k", label: "4K", hint: "Ultra-HD — больше размер файла и дольше загрузка" },
];

interface Props {
  value: RequestQuality;
  onChange: (value: RequestQuality) => void;
}

export default function QualitySwitch({ value, onChange }: Props) {
  return (
    <div className="segmented" role="group" aria-label="Качество загрузки">
      {OPTIONS.map((option) => (
        <button
          key={option.id}
          type="button"
          className={value === option.id ? "selected" : ""}
          aria-pressed={value === option.id}
          title={option.hint}
          onClick={() => onChange(option.id)}
        >
          {option.label}
        </button>
      ))}
    </div>
  );
}
