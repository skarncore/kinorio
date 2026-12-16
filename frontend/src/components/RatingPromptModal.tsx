import { useEffect, useState } from "react";
import { api } from "../api";
import type { RatingPrompt } from "../types";
import RatingStars from "./RatingStars";

interface Props {
  tmdbId: number;
  mediaType: "movie" | "tv";
}

export default function RatingPromptModal({ tmdbId, mediaType }: Props) {
  const [prompts, setPrompts] = useState<RatingPrompt[]>([]);
  const [index, setIndex] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setPrompts([]);
    setIndex(0);
    api
      .watchPrompts(tmdbId, mediaType)
      .then(setPrompts)
      .catch(() => setPrompts([]));
  }, [tmdbId, mediaType]);

  const prompt = prompts[index];
  if (!prompt) return null;

  const next = () => setIndex((value) => value + 1);

  const rate = async (value: number | null) => {
    if (value == null) return;
    setBusy(true);
    setError(null);
    try {
      await api.saveRating(tmdbId, mediaType, prompt.season, value);
      next();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Не удалось сохранить оценку");
    } finally {
      setBusy(false);
    }
  };

  const dismiss = async (forever: boolean) => {
    setBusy(true);
    setError(null);
    try {
      await api.dismissWatchPrompt(tmdbId, mediaType, prompt.season, forever);
      next();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Не удалось отложить");
    } finally {
      setBusy(false);
    }
  };

  const label =
    prompt.media_type === "tv" ? `Сезон ${prompt.season}` : "Фильм";

  return (
    <div className="rating-prompt-backdrop" role="dialog" aria-modal="true">
      <div className="rating-prompt">
        <div className="rating-prompt-poster">
          {prompt.poster_url ? (
            <img src={prompt.poster_url} alt="" />
          ) : (
            <div className="thumb-empty" />
          )}
        </div>
        <div className="rating-prompt-body">
          <p className="eyebrow">{label} просмотрен</p>
          <h3>
            {prompt.title}
            {prompt.year ? ` (${prompt.year})` : ""}
          </h3>
          <p className="muted">Оцените, чтобы подбор стал точнее.</p>
          <RatingStars value={null} onChange={(value) => void rate(value)} />
          {error && <p className="form-error">{error}</p>}
          <div className="rating-prompt-actions">
            <button
              className="btn btn-ghost"
              type="button"
              onClick={() => void dismiss(false)}
              disabled={busy}
            >
              Позже
            </button>
            <button
              className="btn btn-ghost"
              type="button"
              onClick={() => void dismiss(true)}
              disabled={busy}
            >
              Не спрашивать
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
