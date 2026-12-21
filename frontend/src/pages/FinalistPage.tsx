import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api } from "../api";
import MovieCard from "../components/MovieCard";
import QualitySwitch from "../components/QualitySwitch";
import TrailerModal from "../components/TrailerModal";
import { useConfig } from "../config";
import {
  applyRequest,
  isQualityUpgrade,
  useRequestQuality,
  useRequestTracking,
} from "../requests";
import type { Card, TrailerCandidate } from "../types";

export default function FinalistPage() {
  const { id = "" } = useParams();
  const navigate = useNavigate();
  const config = useConfig();
  const [cards, setCards] = useState<Card[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [toast, setToast] = useState<string | null>(null);
  const [active, setActive] = useState<{ card: Card; trailers: TrailerCandidate[] } | null>(null);
  const [moreLoading, setMoreLoading] = useState(false);
  const [requestingIds, setRequestingIds] = useState<Record<string, boolean>>({});
  const { requests, track } = useRequestTracking();
  const { quality, choose: chooseQuality } = useRequestQuality(id);

  useEffect(() => {
    api
      .candidates(id)
      .then((payload) => setCards(payload.cards))
      .catch((err) => setError(err.message || "Не удалось загрузить финалистов"));
  }, [id]);

  useEffect(() => {
    if (!toast) return;
    const timer = window.setTimeout(() => setToast(null), 3500);
    return () => window.clearTimeout(timer);
  }, [toast]);

  const markSelected = (card: Card) => {
    api.select(id, card.title_id).catch(() => undefined);
  };

  const requestTitle = async (card: Card) => {
    if (requestingIds[card.title_id]) return;
    setRequestingIds((prev) => ({ ...prev, [card.title_id]: true }));
    try {
      markSelected(card);
      const request = await api.createRequest(
        card.title_id,
        id,
        quality,
        isQualityUpgrade(quality, card.library_quality),
      );
      track(request);
      setToast(
        `Заявка на «${card.title}» создана · ${quality === "4k" ? "4K" : "1080p"}`,
      );
    } catch (err) {
      setToast(err instanceof Error ? err.message : "Не удалось создать заявку");
    } finally {
      setRequestingIds((prev) => {
        const next = { ...prev };
        delete next[card.title_id];
        return next;
      });
    }
  };

  const showTrailer = async (card: Card) => {
    if (card.trailer_candidates.length) {
      setActive({ card, trailers: card.trailer_candidates });
      return;
    }
    try {
      setActive({ card, trailers: await api.trailers(card.tmdb_id, card.media_type === "tv" ? "tv" : "movie") });
    } catch {
      setActive({ card, trailers: [] });
    }
  };

  const moreThree = async () => {
    setMoreLoading(true);
    try {
      await api.more(id);
      const payload = await api.candidates(id);
      setCards(payload.cards);
    } catch (err) {
      setToast(err instanceof Error ? err.message : "«Ещё три» недоступны");
    } finally {
      setMoreLoading(false);
    }
  };

  if (error) {
    return (
      <div className="page-center">
        <h2>Финалисты недоступны</h2>
        <p className="form-error">{error}</p>
        <Link className="btn btn-primary" to={`/session/${id}`}>
          К тройке
        </Link>
      </div>
    );
  }

  return (
    <div className="finalist">
      <div className="page-head">
        <div>
          <p className="eyebrow">Реел завершён</p>
          <h1>Выбирайте финалиста</h1>
          <p className="muted">Включить в Jellyfin или запросить загрузку через Radarr/Sonarr.</p>
        </div>
        <div className="head-actions">
          <QualitySwitch value={quality} onChange={chooseQuality} />
        </div>
      </div>

      <div className="cards-grid">
        {cards.map((card, index) => (
          <div key={card.title_id} className="finalist-item">
            <MovieCard
              card={applyRequest(card, requests[card.title_id])}
              onRequest={requestTitle}
              onTrailer={showTrailer}
              onWatchStatus={() => setToast("Заявка уже в работе")}
              onRemind={() => setToast("Напомним, когда появится релиз")}
              progress={requests[card.title_id]?.progress}
              upgradeSelected={isQualityUpgrade(quality, card.library_quality)}
              requesting={Boolean(requestingIds[card.title_id])}
              trailersKnown
            />
            <div className="finalist-extra">
              <button
                className="btn btn-ghost"
                onClick={() => navigate(`/session/${id}/reel?start=${index}`)}
              >
                Повторить трейлер
              </button>
            </div>
          </div>
        ))}
      </div>

      <div className="page-foot">
        {config.feature_flags.more_three && (
          <button className="btn btn-ghost" onClick={moreThree} disabled={moreLoading}>
            {moreLoading ? "Подбираем…" : "Ещё три"}
          </button>
        )}
        <Link className="btn btn-ghost" to="/pick">
          Новый подбор
        </Link>
        <Link className="btn btn-ghost" to="/history">
          История
        </Link>
      </div>

      {toast && <div className="toast">{toast}</div>}
      {active && (
        <TrailerModal card={active.card} trailers={active.trailers} onClose={() => setActive(null)} />
      )}
    </div>
  );
}
