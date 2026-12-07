import { Link } from "react-router-dom";
import { motion, useReducedMotion } from "motion/react";
import { Play, Info, Star } from "lucide-react";
import { openTitle, useHomeData } from "../useHomeData";
import type { Card } from "../../types";

function meta(card: Card): string {
  return [card.year, card.rating ? `★ ${card.rating.toFixed(1)}` : null]
    .filter(Boolean)
    .join("  ·  ");
}

function CinematicCard({ card, index }: { card: Card; index: number }) {
  const reduceMotion = useReducedMotion();
  return (
    <motion.article
      className="cin-card"
      initial={reduceMotion ? false : { opacity: 0, y: 18 }}
      whileInView={reduceMotion ? undefined : { opacity: 1, y: 0 }}
      viewport={{ once: true, margin: "-40px" }}
      transition={reduceMotion ? { duration: 0 } : { duration: 0.45, delay: Math.min(index * 0.03, 0.3), ease: [0.22, 1, 0.36, 1] }}
    >
      <Link to={openTitle(card)} className="cin-card-link">
        <div className="cin-card-art">
          {card.poster_url ? (
            <img src={card.poster_url} alt="" loading="lazy" />
          ) : (
            <div className="cin-card-empty" />
          )}
          <div className="cin-card-shade" />
          <span className="cin-card-play">
            <Play size={20} aria-hidden />
          </span>
        </div>
        <div className="cin-card-body">
          <h3>{card.title}</h3>
          <p className="cin-card-meta">{meta(card)}</p>
          {card.genre_names && card.genre_names.length > 0 && (
            <p className="cin-card-genres">{card.genre_names.slice(0, 3).join(" · ")}</p>
          )}
        </div>
      </Link>
    </motion.article>
  );
}

function Row({ title, cards, note }: { title: string; cards: Card[]; note?: string }) {
  if (!cards.length) return null;
  return (
    <section className="cin-row">
      <header className="cin-row-head">
        <h2>{title}</h2>
        {note && <span>{note}</span>}
      </header>
      <div className="cin-row-track">
        {cards.map((card, index) => (
          <CinematicCard key={`${card.tmdb_id}-${index}`} card={card} index={index} />
        ))}
      </div>
    </section>
  );
}

export default function CinematicHome() {
  const { movies, series, recent, loading } = useHomeData();
  const reduceMotion = useReducedMotion();
  const hero = movies[0];

  if (loading && !hero) {
    return (
      <div className="cin-skeleton">
        <div className="cin-skeleton-hero" />
        <div className="cin-skeleton-row" />
      </div>
    );
  }

  return (
    <div className="cin-home">
      {hero && (
        <section className="cin-hero">
          <div className="cin-hero-bg" aria-hidden>
            {hero.poster_url && <img src={hero.poster_url} alt="" />}
          </div>
          {hero.poster_url && (
            <motion.div
              className="cin-hero-poster"
              initial={{ opacity: 0, y: 20 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ duration: 0.8, delay: 0.15, ease: [0.22, 1, 0.36, 1] }}
            >
              <img src={hero.poster_url} alt="" />
            </motion.div>
          )}
          <motion.div
            className="cin-hero-inner"
            initial={reduceMotion ? false : { opacity: 0, y: 24 }}
            animate={{ opacity: 1, y: 0 }}
            transition={reduceMotion ? { duration: 0 } : { duration: 0.7, ease: [0.22, 1, 0.36, 1] }}
          >
            <p className="cin-eyebrow">Сегодня в тренде</p>
            <h1>{hero.title}</h1>
            <p className="cin-hero-meta">
              {hero.year ?? ""}
              {hero.rating != null && (
                <span className="cin-hero-rating">
                  <Star size={14} aria-hidden /> {hero.rating.toFixed(1)}
                </span>
              )}
              {hero.genre_names?.length ? <span>{hero.genre_names.slice(0, 3).join(" · ")}</span> : null}
            </p>
            {hero.overview && <p className="cin-hero-overview">{hero.overview}</p>}
            <div className="cin-hero-actions">
              <Link className="cin-btn cin-btn-primary" to={openTitle(hero)}>
                <Play size={18} aria-hidden /> Смотреть
              </Link>
              <Link className="cin-btn cin-btn-ghost" to={openTitle(hero)}>
                <Info size={18} aria-hidden /> Подробнее
              </Link>
            </div>
          </motion.div>
        </section>
      )}

      <div className="cin-rows">
        <Row title="Продолжаем смотреть" cards={recent} note="из медиатеки" />
        <Row title="Популярные фильмы" cards={movies.slice(1)} note="TMDb · неделя" />
        <Row title="Сериалы" cards={series} note="TMDb · неделя" />
      </div>
    </div>
  );
}
