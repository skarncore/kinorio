import { audioLabels } from "../audio";
import { cardPoster } from "../poster";
import type { Card } from "../types";

interface Props {
  card: Card;
  onClick: (tmdbId: number, mediaType: "movie" | "tv") => void;
  showReason?: boolean;
  showLibraryMeta?: boolean;
}

export default function MiniTitleCard({
  card,
  onClick,
  showReason = false,
  showLibraryMeta = false,
}: Props) {
  const poster = cardPoster(card);
  const labels = audioLabels(card.audio_tracks);
  return (
    <button
      type="button"
      className="title-mini"
      onClick={() =>
        onClick(card.tmdb_id, card.media_type === "tv" ? "tv" : "movie")
      }
    >
      <span className="title-mini-poster">
        {poster ? (
          <img
            src={poster}
            alt=""
            loading="lazy"
            onError={(event) => {
              const image = event.currentTarget;
              if (image.dataset.retried) return;
              image.dataset.retried = "1";
              image.src = `${poster}${poster.includes("?") ? "&" : "?"}retry=1`;
            }}
          />
        ) : (
          <span className="thumb-empty" />
        )}
      </span>
      <span className="title-mini-body">
        <strong>{card.title}</strong>
        <span>
          {card.year ?? ""}
          {card.rating != null ? ` · ★ ${card.rating.toFixed(1)}` : ""}
        </span>
        {card.genre_names && card.genre_names.length > 0 && (
          <span className="title-mini-genres">{card.genre_names.join(" · ")}</span>
        )}
        {showReason && card.reason && (
          <span className="title-mini-role">{card.reason}</span>
        )}
        {showLibraryMeta && (card.watched || card.library_quality || labels.length > 0) && (
          <span className="title-mini-badges">
            {card.watched && <span className="badge badge-ok">просмотрено</span>}
            {card.library_quality && (
              <span className="badge badge-quality">{card.library_quality}</span>
            )}
            {labels.slice(0, 3).map((label) => (
              <span className="badge badge-lang" key={label}>
                {label}
              </span>
            ))}
            {labels.length > 3 && (
              <span className="badge badge-lang">+{labels.length - 3}</span>
            )}
          </span>
        )}
      </span>
    </button>
  );
}
