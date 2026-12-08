interface Props {
  value: number | null;
  onChange?: (value: number | null) => void;
  size?: "sm" | "md";
}

const STARS = Array.from({ length: 10 }, (_, index) => index + 1);

export default function RatingStars({ value, onChange, size = "md" }: Props) {
  const current = value ?? 0;
  return (
    <div className={`rating-stars rating-stars-${size}`} role="group" aria-label="Оценка от 0 до 10">
      <button
        type="button"
        className={value === 0 ? "rating-zero active" : "rating-zero"}
        onClick={() => onChange?.(0)}
        disabled={!onChange}
        aria-label="0 из 10"
        aria-pressed={value === 0}
      >
        0
      </button>
      {STARS.map((star) => (
        <button
          key={star}
          type="button"
          className={star <= current ? "rating-star active" : "rating-star"}
          onClick={() => onChange?.(star === value ? null : star)}
          disabled={!onChange}
          aria-label={`${star} из 10`}
          aria-pressed={star <= current}
        >
          {star <= current ? "★" : "☆"}
        </button>
      ))}
      {value != null && onChange && (
        <button
          type="button"
          className="rating-clear"
          onClick={() => onChange(null)}
          aria-label="Сбросить оценку"
        >
          ×
        </button>
      )}
    </div>
  );
}
