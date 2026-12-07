interface Props {
  watched: boolean;
  progress?: number | null;
}

/** Кружок статуса просмотра: пустое кольцо, дуга прогресса или галочка. */
export default function WatchRing({ watched, progress }: Props) {
  const size = 34;
  const stroke = 3;
  const radius = (size - stroke) / 2;
  const center = size / 2;
  const circumference = 2 * Math.PI * radius;
  const value = watched ? 1 : Math.max(0, Math.min(1, progress ?? 0));
  const label = watched
    ? "просмотрено"
    : value > 0
      ? `просмотрено ${Math.round(value * 100)}%`
      : "не просмотрено";

  return (
    <span className={`watch-ring${watched ? " is-watched" : ""}`} title={label}>
      <svg viewBox={`0 0 ${size} ${size}`} width={size} height={size} aria-label={label}>
        {watched ? (
          <>
            <circle cx={center} cy={center} r={radius} fill="currentColor" />
            <path
              className="watch-ring-check"
              d="M11 17.6l3.7 3.7 8.3-8.3"
              fill="none"
              strokeWidth={2.6}
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          </>
        ) : (
          <>
            <circle
              cx={center}
              cy={center}
              r={radius}
              fill="none"
              stroke="rgba(255, 255, 255, 0.16)"
              strokeWidth={stroke}
            />
            {value > 0 && (
              <circle
                cx={center}
                cy={center}
                r={radius}
                fill="none"
                stroke="currentColor"
                strokeWidth={stroke}
                strokeLinecap="round"
                strokeDasharray={`${circumference * value} ${circumference}`}
                transform={`rotate(-90 ${center} ${center})`}
              />
            )}
          </>
        )}
      </svg>
    </span>
  );
}
