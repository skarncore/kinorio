import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api } from "../api";
import MiniTitleCard from "../components/MiniTitleCard";
import { trendBadge } from "../trendBadge";
import type { Card } from "../types";
import { useHomeData } from "../designs/useHomeData";

function Poster({ card }: { card: Card }) {
  return (
    <span className="trending-poster">
      {card.poster_url ? (
        <img src={card.poster_url} alt="" loading="lazy" />
      ) : (
        <span className="thumb-empty" />
      )}
    </span>
  );
}

function TrendRow({ cards, onOpen }: { cards: Card[]; onOpen: (card: Card) => void }) {
  if (!cards.length) return null;
  return (
    <div className="trending-row">
      {cards.map((card) => {
        const badge = trendBadge(card);
        return (
          <button
            key={card.tmdb_id}
            type="button"
            className="trending-card"
            onClick={() => onOpen(card)}
          >
            <span className="trending-poster-wrap">
              <Poster card={card} />
              {badge && (
                <span className={`trend-audio trend-audio-${badge.tone}`}>
                  {badge.text}
                </span>
              )}
            </span>
            <span className="trending-body">
              <strong>{card.title}</strong>
              <span className="trending-meta">
                <span>{card.year ?? ""}</span>
                {card.rating != null && (
                  <span className="trending-rating">★ {card.rating.toFixed(1)}</span>
                )}
              </span>
              {card.genre_names && card.genre_names.length > 0 && (
                <span className="trending-genres">{card.genre_names.join(" · ")}</span>
              )}
            </span>
          </button>
        );
      })}
    </div>
  );
}

export default function HomePage() {
  const navigate = useNavigate();
  const { movies, series, recent, failed, retry } = useHomeData();
  const [forYou, setForYou] = useState<Card[]>([]);

  useEffect(() => {
    api
      .forYou()
      .then(setForYou)
      .catch(() => setForYou([]));
  }, []);

  return (
    <div className="home">
      {failed && (
        <p className="notice" role="alert">
          Не удалось загрузить подборку.{" "}
          <button className="btn btn-ghost" onClick={retry}>
            Повторить
          </button>
        </p>
      )}

      <div className="page-head">
        <div>
          <p className="eyebrow">Kinorio</p>
          <h1>Главная</h1>
          <p className="muted">Что посмотреть сегодня — популярные фильмы и сериалы.</p>
        </div>
      </div>

      {forYou.length > 0 && (
        <section className="home-section">
          <div className="trending-head">
            <h2>Для вас</h2>
            <span className="muted">по вашим оценкам</span>
          </div>
          <TrendRow
            cards={forYou}
            onOpen={(card) =>
              navigate(
                `/title/${card.tmdb_id}?type=${card.media_type === "tv" ? "tv" : "movie"}`,
              )
            }
          />
        </section>
      )}

      {movies.length > 0 && (
        <section className="home-section">
          <div className="trending-head">
            <h2>Фильмы</h2>
            <span className="muted">TMDb · в тренде за неделю</span>
          </div>
          <TrendRow
            cards={movies}
            onOpen={(card) => navigate(`/title/${card.tmdb_id}?type=movie`)}
          />
        </section>
      )}

      {series.length > 0 && (
        <section className="home-section">
          <div className="trending-head">
            <h2>Сериалы</h2>
            <span className="muted">TMDb · в тренде за неделю</span>
          </div>
          <TrendRow
            cards={series}
            onOpen={(card) => navigate(`/title/${card.tmdb_id}?type=tv`)}
          />
        </section>
      )}

      {recent.length > 0 && (
        <section className="home-section home-library">
          <div className="trending-head">
            <h2>Медиатека</h2>
            <span className="muted">последние добавленные</span>
          </div>
          <div className="home-library-grid">
            {recent.map((card) => (
              <MiniTitleCard
                key={card.title_id}
                card={card}
                onClick={(id, mediaType) => navigate(`/title/${id}?type=${mediaType}`)}
              />
            ))}
          </div>
          <div className="home-library-actions">
            <Link className="btn btn-ghost" to="/library">
              Вся медиатека →
            </Link>
          </div>
        </section>
      )}
    </div>
  );
}
