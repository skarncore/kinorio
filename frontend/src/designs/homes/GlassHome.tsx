import { Link } from "react-router-dom";
import { motion, useReducedMotion } from "motion/react";
import { Play, Star, Clock } from "lucide-react";
import { openTitle, useHomeData } from "../useHomeData";
import type { Card } from "../../types";

function GlassCard({ card, index }: { card: Card; index: number }) {
  const reduceMotion = useReducedMotion();
  return (
    <motion.div
      className="gl-card"
      initial={reduceMotion ? false : { opacity: 0, y: 14 }}
      whileInView={reduceMotion ? undefined : { opacity: 1, y: 0 }}
      viewport={{ once: true, margin: "-40px" }}
      transition={reduceMotion ? { duration: 0 } : { duration: 0.4, delay: Math.min(index * 0.04, 0.28) }}
    >
      <Link to={openTitle(card)} className="gl-card-link">
        <div className="gl-card-art">
          {card.poster_url ? (
            <img src={card.poster_url} alt="" loading="lazy" />
          ) : (
            <div className="gl-card-empty" />
          )}
          <span className="gl-card-play">
            <Play size={18} aria-hidden />
          </span>
        </div>
        <div className="gl-card-body">
          <h3>{card.title}</h3>
          <p>
            {card.year ?? ""}
            {card.rating != null && (
              <span>
                <Star size={12} aria-hidden /> {card.rating.toFixed(1)}
              </span>
            )}
          </p>
        </div>
      </Link>
    </motion.div>
  );
}

function GlassRow({ title, cards }: { title: string; cards: Card[] }) {
  if (!cards.length) return null;
  return (
    <section className="gl-row">
      <div className="gl-row-head">
        <h2>{title}</h2>
        <span className="gl-row-line" aria-hidden />
      </div>
      <div className="gl-row-track">
        {cards.map((card, index) => (
          <GlassCard key={`${card.tmdb_id}-${index}`} card={card} index={index} />
        ))}
      </div>
    </section>
  );
}

export default function GlassHome() {
  const { movies, series, recent, loading } = useHomeData();
  const hero = movies[0];

  return (
    <div className="gl-home">
      {hero && (
        <section className="gl-hero">
          <div className="gl-hero-art" aria-hidden>
            {hero.poster_url && <img src={hero.poster_url} alt="" />}
          </div>
          <div className="gl-hero-panel">
            <p className="gl-hero-eyebrow">
              <Clock size={14} aria-hidden /> В тренде недели
            </p>
            <h1>{hero.title}</h1>
            <p className="gl-hero-meta">
              {hero.year ?? ""}
              {hero.rating != null && <span>★ {hero.rating.toFixed(1)}</span>}
              {hero.genre_names?.length ? <span>{hero.genre_names.slice(0, 2).join(" · ")}</span> : null}
            </p>
            {hero.overview && <p className="gl-hero-overview">{hero.overview}</p>}
            <div className="gl-hero-actions">
              <Link className="gl-btn gl-btn-primary" to={openTitle(hero)}>
                <Play size={16} aria-hidden /> Смотреть
              </Link>
              <Link className="gl-btn" to={openTitle(hero)}>
                Подробнее
              </Link>
            </div>
          </div>
        </section>
      )}

      {loading && !hero && (
        <div className="gl-skeleton">
          <div className="gl-skeleton-hero" />
          <div className="gl-skeleton-row" />
        </div>
      )}

      <GlassRow title="Продолжаем смотреть" cards={recent} />
      <GlassRow title="Фильмы" cards={movies.slice(1)} />
      <GlassRow title="Сериалы" cards={series} />
    </div>
  );
}
