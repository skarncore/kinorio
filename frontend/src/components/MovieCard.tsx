import type { Card } from "../types";
import {
  nativeItemPlaybackAvailable,
  openJellyfinCard,
  playJellyfinStereoItem,
  playOrOpenJellyfin,
} from "../nativePlayer";
import { askPlaybackChoice } from "../playbackChoice";
import { cardPoster } from "../poster";
import StatusBadge from "./StatusBadge";

interface Props {
  card: Card;
  onRequest?: (card: Card) => void;
  onRemind?: (card: Card) => void;
  onTrailer?: (card: Card) => void;
  onWatchStatus?: (card: Card) => void;
  progress?: number | null;
  compact?: boolean;
  trailersKnown?: boolean;
  /** Выбранный профиль выше скачанного: кнопка «Включить» уступает запросу. */
  upgradeSelected?: boolean;
  /** Запрос уже отправляется: кнопка заблокирована, чтобы не слать дубль. */
  requesting?: boolean;
}

export default function MovieCard({
  card,
  onRequest,
  onRemind,
  onTrailer,
  onWatchStatus,
  progress,
  compact = false,
  trailersKnown = false,
  upgradeSelected,
  requesting = false,
}: Props) {
  const upgrade = upgradeSelected ?? card.action === "request_upgrade";
  const canRequest = card.action === "request" || upgrade;
  const active = card.request_state === "requested" || card.request_state === "downloading";
  const firstTrailer = card.trailer_candidates[0] ?? null;
  const hasRussian = card.trailer_candidates.some((item) => item.language === "ru");
  // на приставке включём сразу в нашем плеере; в браузере — карточка Jellyfin
  const nativePlayable =
    Boolean(card.jellyfin_item_id) && nativeItemPlaybackAvailable();
  const trailerLabel = trailersKnown
    ? firstTrailer
      ? `Трейлер · ${(firstTrailer.language ?? "?").toUpperCase()}`
      : "Трейлера нет"
    : "Трейлер";

  return (
    <article className={`movie-card ${compact ? "movie-card-compact" : ""}`}>
      <div className="poster-wrap">
        {cardPoster(card) ? (
          <img className="poster" src={cardPoster(card) ?? undefined} alt={card.title} loading="lazy" />
        ) : (
          <div className="poster poster-empty">{card.title.slice(0, 1)}</div>
        )}
        <div className="poster-badges">
          <StatusBadge status={card.status} warning={card.warning} />
          {card.media_type === "tv" && <span className="badge badge-quality">сериал</span>}
          {card.library_quality && <span className="badge badge-quality">{card.library_quality}</span>}
        </div>
        {card.rating != null && (
          <span className="poster-rating" title="Рейтинг TMDb">
            ★ {card.rating.toFixed(1)}
          </span>
        )}
      </div>

      <div className="card-body">
        <h3 className="card-title">
          {card.title}
          {card.year ? <span className="card-year"> · {card.year}</span> : null}
        </h3>
        {card.reason && <p className="card-reason">{card.reason}</p>}
        {card.warning && <p className="card-warning">{card.warning}</p>}

        {active && (
          <div className="request-progress">
            <div className="progress-bar">
              <div
                className="progress-fill"
                style={{ width: `${Math.round((progress ?? 0.2) * 100)}%` }}
              />
            </div>
            <span>{card.request_state === "downloading" ? "Скачивается…" : "Заявка создана…"}</span>
          </div>
        )}

        {!compact && card.overview && <p className="card-overview">{card.overview}</p>}
        {!compact && (
          <div className="card-meta">
            <span>{card.release_status === "released" ? "Вышел" : "Ещё не вышел"}</span>
            <span>{card.source === "library" ? "В медиатеке" : "TMDb"}</span>
          </div>
        )}

        {trailersKnown && firstTrailer && !hasRussian && (
          <p className="hint">Русского трейлера нет — доступен оригинальный.</p>
        )}

        <div className="card-actions">
          {card.jellyfin_url && !upgrade && (
            nativePlayable ? (
              <button
                className="btn btn-primary"
                onClick={() =>
                  askPlaybackChoice(card.title, (choice) => {
                    if (choice === "jellyfin") {
                      openJellyfinCard(card.jellyfin_url as string);
                      return;
                    }
                    if (choice === "cinepick-pcm") {
                      playJellyfinStereoItem(card.jellyfin_item_id as string);
                      return;
                    }
                    playOrOpenJellyfin(
                      card.jellyfin_item_id as string,
                      card.title,
                      card.jellyfin_url,
                    );
                  })
                }
              >
                Включить
              </button>
            ) : (
              <a className="btn btn-primary" href={card.jellyfin_url}>
                Включить
              </a>
            )
          )}
          {card.action === "play" && !card.jellyfin_url && (
            <button className="btn btn-primary" disabled>
              Включить
            </button>
          )}
          {canRequest && onRequest && (
            <button
              className="btn btn-primary"
              onClick={() => onRequest(card)}
              disabled={requesting}
              aria-busy={requesting || undefined}
            >
              {requesting ? "Запрашиваю…" : upgrade ? "Запросить лучшее" : "Запросить"}
            </button>
          )}
          {card.action === "watch_status" && (
            <button className="btn btn-ghost" onClick={() => onWatchStatus?.(card)}>
              Следим за заявкой
            </button>
          )}
          {card.action === "remind" && onRemind && (
            <button className="btn btn-ghost" onClick={() => onRemind(card)}>
              Напомнить
            </button>
          )}
          {onTrailer && (
            <button
              className="btn btn-ghost"
              onClick={() => onTrailer(card)}
              disabled={trailersKnown && !firstTrailer}
              title={
                trailersKnown && !firstTrailer
                  ? "TMDb не вернул официальных/неофициальных роликов"
                  : trailersKnown && !hasRussian
                    ? "Русского трейлера нет — только оригинальный"
                    : undefined
              }
            >
              {trailerLabel}
            </button>
          )}
        </div>
      </div>
    </article>
  );
}
