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

export default function Top3Page() {
  const { id = "" } = useParams();
  const navigate = useNavigate();
  const config = useConfig();
  const [cards, setCards] = useState<Card[]>([]);
  const [warning, setWarning] = useState<string | null>(null);
  const [status, setStatus] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [toast, setToast] = useState<{ text: string; kind: "info" | "error" } | null>(
    null,
  );
  const notify = (text: string) => setToast({ text, kind: "info" });
  const notifyError = (text: string) => setToast({ text, kind: "error" });
  const [active, setActive] = useState<{ card: Card; trailers: TrailerCandidate[] } | null>(null);
  const [moreLoading, setMoreLoading] = useState(false);
  const [requestingIds, setRequestingIds] = useState<Record<string, boolean>>({});
  const { requests, track } = useRequestTracking();
  const { quality, choose: chooseQuality } = useRequestQuality(id);

  useEffect(() => {
    api
      .candidates(id)
      .then((payload) => {
        setCards(payload.cards);
        setWarning(payload.warning);
        setStatus(payload.status);
      })
      .catch((err) => setError(err.message || "Не удалось загрузить тройку"))
      .finally(() => setLoading(false));
  }, [id]);

  useEffect(() => {
    if (!toast) return;
    const timer = window.setTimeout(() => setToast(null), 3000);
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
      notify(
        `Заявка на «${card.title}» создана · ${quality === "4k" ? "4K" : "1080p"}`,
      );
    } catch (err) {
      notifyError(err instanceof Error ? err.message : "Не удалось создать заявку");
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
      const payload = await api.more(id);
      setCards(payload.cards);
      setWarning(null);
    } catch (err) {
      notifyError(err instanceof Error ? err.message : "«Ещё три» недоступны");
    } finally {
      setMoreLoading(false);
    }
  };

  if (loading) {
    return (
      <div className="page-center">
        <div className="spinner" />
        <p>Загружаем тройку…</p>
      </div>
    );
  }

  if (error) {
    return (
      <div className="page-center">
        <h2>Тройка не собрана</h2>
        <p className="form-error">{error}</p>
        <Link className="btn btn-primary" to="/pick">
          Вернуться к критериям
        </Link>
      </div>
    );
  }

  return (
    <div className="top3">
      <div className="page-head">
        <div>
          <p className="eyebrow">Сессия {status === "ready" ? "готова" : status}</p>
          <h1>Ваша тройка</h1>
          <p className="muted">
            Сначала посмотрите все три трейлера — выбор станет очевиднее.
          </p>
        </div>
        <div className="head-actions">
          <QualitySwitch value={quality} onChange={chooseQuality} />
          {config.feature_flags.more_three && (
            <button className="btn btn-ghost" onClick={moreThree} disabled={moreLoading}>
              {moreLoading ? "Подбираем…" : "Ещё три"}
            </button>
          )}
          <button
            className="btn btn-primary btn-large"
            onClick={() => navigate(`/session/${id}/reel`)}
            disabled={!cards.length}
          >
            Смотреть трейлеры
          </button>
        </div>
      </div>

      <div className="cards-grid">
        {cards.map((card, index) => (
          <MovieCard
            key={card.title_id}
            card={applyRequest(card, requests[card.title_id])}
            onRequest={requestTitle}
            onTrailer={showTrailer}
            onWatchStatus={() => notify("Заявка уже в работе — статус обновится автоматически")}
            onRemind={() => notify("Напомним, когда появится релиз")}
            progress={requests[card.title_id]?.progress}
            upgradeSelected={isQualityUpgrade(quality, card.library_quality)}
            requesting={Boolean(requestingIds[card.title_id])}
            trailersKnown
          />
        ))}
        {!cards.length && <p className="muted">Под критерии не нашлось трёх фильмов.</p>}
      </div>

      {warning && <p className="notice">{warning}</p>}

      {toast && (
        <div
          className={`toast toast-${toast.kind}`}
          role={toast.kind === "error" ? "alert" : "status"}
          aria-live={toast.kind === "error" ? "assertive" : "polite"}
        >
          {toast.text}
        </div>
      )}
      {active && (
        <TrailerModal card={active.card} trailers={active.trailers} onClose={() => setActive(null)} />
      )}
    </div>
  );
}
