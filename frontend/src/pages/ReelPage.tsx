import { useEffect, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api } from "../api";
import TrailerReel from "../components/TrailerReel";
import type { ReelItem } from "../components/TrailerReel";
import { useConfig } from "../config";
import type { Card } from "../types";

export default function ReelPage() {
  const { id = "" } = useParams();
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const config = useConfig();
  const [cards, setCards] = useState<Card[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const start = Math.max(0, Number(params.get("start") || 0));

  useEffect(() => {
    api
      .candidates(id)
      .then((payload) => setCards(payload.cards))
      .catch((err) => setError(err.message || "Не удалось загрузить трейлеры"))
      .finally(() => setLoading(false));
  }, [id]);

  if (error) {
    return (
      <div className="page-center">
        <h2>Реел недоступен</h2>
        <p className="form-error">{error}</p>
        <Link className="btn btn-primary" to={`/session/${id}`}>
          К тройке
        </Link>
      </div>
    );
  }

  if (loading) {
    return (
      <div className="page-center">
        <div className="spinner" />
        <p>Готовим трейлеры…</p>
      </div>
    );
  }

  if (!cards.length) {
    return (
      <div className="page-center">
        <h2>Трейлеров нет</h2>
        <p className="muted">
          TMDb не вернул роликов для этой тройки — можно выбрать фильм без реела.
        </p>
        <Link className="btn btn-primary" to={`/session/${id}`}>
          К тройке
        </Link>
      </div>
    );
  }

  const items: ReelItem[] = cards.map((card) => ({
    card,
    trailers: card.trailer_candidates,
  }));

  return (
    <TrailerReel
      items={items}
      mock={config.mock_mode}
      startIndex={start}
      onFinish={() => navigate(`/session/${id}/final`)}
      onExit={() => navigate(`/session/${id}`)}
    />
  );
}
