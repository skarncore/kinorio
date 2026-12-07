import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { motion, useReducedMotion } from "motion/react";
import useEmblaCarousel from "embla-carousel-react";
import { ArrowLeft, ArrowRight } from "lucide-react";
import { openTitle, useHomeData } from "../useHomeData";
import type { Card } from "../../types";

function MinimalCard({ card }: { card: Card }) {
  return (
    <Link to={openTitle(card)} className="mn-card">
      <div className="mn-card-art">
        {card.poster_url ? (
          <img src={card.poster_url} alt="" loading="lazy" />
        ) : (
          <div className="mn-card-empty" />
        )}
      </div>
      <div className="mn-card-body">
        <h3>{card.title}</h3>
        <p>
          {card.year ?? ""}
          {card.rating != null && <span> · {card.rating.toFixed(1)}</span>}
        </p>
      </div>
    </Link>
  );
}

function MinimalRow({ title, cards }: { title: string; cards: Card[] }) {
  const [viewport, embla] = useEmblaCarousel({
    align: "start",
    dragFree: true,
    containScroll: "trimSnaps",
  });
  const [canPrev, setCanPrev] = useState(false);
  const [canNext, setCanNext] = useState(false);

  const sync = useCallback(() => {
    if (!embla) return;
    setCanPrev(embla.canScrollPrev());
    setCanNext(embla.canScrollNext());
  }, [embla]);

  useEffect(() => {
    if (!embla) return;
    sync();
    embla.on("select", sync).on("reInit", sync);
    return () => {
      embla.off("select", sync).off("reInit", sync);
    };
  }, [embla, sync]);

  if (!cards.length) return null;

  return (
    <section className="mn-row">
      <header className="mn-row-head">
        <h2>{title}</h2>
        <div className="mn-row-arrows">
          <button type="button" onClick={() => embla?.scrollPrev()} disabled={!canPrev} aria-label="Назад">
            <ArrowLeft size={16} aria-hidden />
          </button>
          <button type="button" onClick={() => embla?.scrollNext()} disabled={!canNext} aria-label="Вперёд">
            <ArrowRight size={16} aria-hidden />
          </button>
        </div>
      </header>
      <div className="mn-embla" ref={viewport}>
        <div className="mn-embla-track">
          {cards.map((card, index) => (
            <div className="mn-embla-slide" key={`${card.tmdb_id}-${index}`}>
              <MinimalCard card={card} />
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}

export default function MinimalHome() {
  const { movies, series, recent, loading } = useHomeData();
  const reduceMotion = useReducedMotion();
  const hero = movies[0];

  return (
    <div className="mn-home">
      <motion.section
        className="mn-hero"
        initial={reduceMotion ? false : { opacity: 0, y: 16 }}
        animate={{ opacity: 1, y: 0 }}
        transition={reduceMotion ? { duration: 0 } : { duration: 0.6, ease: [0.22, 1, 0.36, 1] }}
      >
        <div className="mn-hero-copy">
          <p className="mn-eyebrow">Кино на сегодня</p>
          <h1>{hero ? hero.title : "Подборка на вечер"}</h1>
          <p className="mn-hero-text">
            {hero?.overview
              ? hero.overview
              : "Популярное за неделю, новинки и то, что уже есть в медиатеке."}
          </p>
          <div className="mn-hero-actions">
            {hero && (
              <Link className="mn-btn mn-btn-primary" to={openTitle(hero)}>
                Смотреть
              </Link>
            )}
            <Link className="mn-btn" to="/library">
              Медиатека
            </Link>
          </div>
        </div>
        <div className="mn-hero-art">
          {hero?.poster_url ? (
            <img src={hero.poster_url} alt="" />
          ) : (
            <div className="mn-card-empty" />
          )}
        </div>
      </motion.section>

      {loading && !hero && <div className="mn-skeleton" />}

      <MinimalRow title="Продолжаем смотреть" cards={recent} />
      <MinimalRow title="Популярные фильмы" cards={movies.slice(1)} />
      <MinimalRow title="Сериалы" cards={series} />
    </div>
  );
}
