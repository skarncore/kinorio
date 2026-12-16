import { Link } from "react-router-dom";
import { motion, useReducedMotion } from "motion/react";
import { ArrowUpRight, Play } from "lucide-react";
import { openTitle, useHomeData } from "../useHomeData";
import type { Card } from "../../types";

function BoldCard({ card, index }: { card: Card; index: number }) {
  const number = String(index + 1).padStart(2, "0");
  const reduceMotion = useReducedMotion();
  return (
    <motion.div
      className="bd-card"
      initial={reduceMotion ? false : { opacity: 0, y: 28 }}
      whileInView={reduceMotion ? undefined : { opacity: 1, y: 0 }}
      viewport={{ once: true, margin: "-30px" }}
      transition={reduceMotion ? { duration: 0 } : { duration: 0.5, delay: Math.min(index * 0.05, 0.35), ease: [0.16, 1, 0.3, 1] }}
    >
      <Link to={openTitle(card)} className="bd-card-link">
        <span className="bd-card-num">{number}</span>
        <div className="bd-card-art">
          {card.poster_url ? (
            <img src={card.poster_url} alt="" loading="lazy" />
          ) : (
            <div className="bd-card-empty" />
          )}
          <span className="bd-card-play">
            <Play size={18} aria-hidden />
          </span>
        </div>
        <div className="bd-card-body">
          <h3>{card.title}</h3>
          <p>
            {card.year ?? ""}
            {card.rating != null && <span>{card.rating.toFixed(1)}</span>}
          </p>
        </div>
      </Link>
    </motion.div>
  );
}

function BoldRow({ title, cards }: { title: string; cards: Card[] }) {
  if (!cards.length) return null;
  return (
    <section className="bd-row">
      <div className="bd-row-head">
        <h2>{title}</h2>
        <span className="bd-row-rule" aria-hidden />
        <span className="bd-row-count">{String(cards.length).padStart(2, "0")}</span>
      </div>
      <div className="bd-row-track">
        {cards.map((card, index) => (
          <BoldCard key={`${card.tmdb_id}-${index}`} card={card} index={index} />
        ))}
      </div>
    </section>
  );
}

export default function BoldHome() {
  const { movies, series, recent, loading } = useHomeData();
  const reduceMotion = useReducedMotion();
  const hero = movies[0];
  const secondary = movies[1];

  if (loading && !hero) {
    return (
      <div className="bd-skeleton">
        <div className="bd-skeleton-title" />
        <div className="bd-skeleton-row" />
      </div>
    );
  }

  return (
    <div className="bd-home">
      <section className="bd-hero">
        <motion.p
          className="bd-kicker"
          initial={reduceMotion ? false : { opacity: 0, x: -20 }}
          animate={{ opacity: 1, x: 0 }}
          transition={reduceMotion ? { duration: 0 } : { duration: 0.5 }}
        >
          подборка / неделя {new Date().getMonth() + 1}
        </motion.p>
        <motion.h1
          className="bd-title"
          initial={reduceMotion ? false : { opacity: 0, y: 30 }}
          animate={{ opacity: 1, y: 0 }}
          transition={reduceMotion ? { duration: 0 } : { duration: 0.7, ease: [0.16, 1, 0.3, 1] }}
        >
          СМОТРИ
          <span>СЕЙЧАС</span>
        </motion.h1>

        {hero && (
          <div className="bd-hero-grid">
            <motion.div
              className="bd-hero-poster"
              initial={reduceMotion ? false : { opacity: 0, rotate: -2, y: 20 }}
              animate={{ opacity: 1, rotate: 0, y: 0 }}
              transition={reduceMotion ? { duration: 0 } : { duration: 0.7, delay: 0.1 }}
            >
              <Link to={openTitle(hero)}>
                {hero.poster_url ? <img src={hero.poster_url} alt="" /> : <div className="bd-card-empty" />}
              </Link>
            </motion.div>
            <div className="bd-hero-text">
              <h2>{hero.title}</h2>
              <p className="bd-hero-meta">
                {hero.year ?? ""}
                {hero.rating != null && <span>★ {hero.rating.toFixed(1)}</span>}
              </p>
              {hero.overview && <p className="bd-hero-overview">{hero.overview}</p>}
              <Link className="bd-cta" to={openTitle(hero)}>
                Открыть <ArrowUpRight size={18} aria-hidden />
              </Link>
            </div>
            {secondary?.poster_url && (
              <motion.div
                className="bd-hero-side"
                initial={reduceMotion ? false : { opacity: 0, y: 24 }}
                animate={{ opacity: 1, y: 0 }}
                transition={reduceMotion ? { duration: 0 } : { duration: 0.7, delay: 0.2 }}
              >
                <Link to={openTitle(secondary)}>
                  <img src={secondary.poster_url} alt="" />
                  <span>{secondary.title}</span>
                </Link>
              </motion.div>
            )}
          </div>
        )}
      </section>

      <BoldRow title="Продолжаем" cards={recent} />
      <BoldRow title="Фильмы" cards={movies.slice(1)} />
      <BoldRow title="Сериалы" cards={series} />
    </div>
  );
}
