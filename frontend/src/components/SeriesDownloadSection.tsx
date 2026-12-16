import { useCallback, useEffect, useState } from "react";
import { api } from "../api";
import type { RequestQuality } from "../requests";
import { tvdbConfirmation } from "../tvdbConfirmation";
import type {
  QualityOption,
  SeriesFollow,
  SeriesSeasons,
  TvdbCandidate,
} from "../types";

interface SeasonOption {
  number: number;
  name: string | null;
  episodes: number | null;
  air_date: string | null;
}

type PresetId = "pilot" | "now" | "all" | "new" | "manual";

const PRESETS: { id: PresetId; label: string; hint: string }[] = [
  {
    id: "pilot",
    label: "Только 1-й сезон",
    hint: "Первый сезон без подписки на новые серии",
  },
  {
    id: "now",
    label: "Текущий сезон + новые",
    hint: "Последний вышедший сезон и все новые серии дальше",
  },
  {
    id: "all",
    label: "Все сезоны + новые",
    hint: "Все вышедшие сезоны и все новые серии",
  },
  {
    id: "new",
    label: "Только новые серии",
    hint: "Ничего из архива — только то, что выйдет после запроса",
  },
];

function today(): string {
  return new Intl.DateTimeFormat("sv-SE").format(new Date());
}

export default function SeriesDownloadSection({
  tmdbId,
  seasons,
  qualities,
  quality,
  follow,
  view,
  onQualityChange,
  onChanged,
  onRegister,
}: {
  tmdbId: number;
  seasons: SeasonOption[];
  qualities: QualityOption[];
  quality: string;
  follow: SeriesFollow | null;
  view: SeriesSeasons | null;
  onQualityChange: (value: RequestQuality) => void;
  onChanged: () => Promise<void> | void;
  onRegister: (submit: (() => Promise<boolean>) | null) => void;
}) {
  const [selected, setSelected] = useState<number[]>([]);
  const [preset, setPreset] = useState<PresetId>("now");
  const [followNew, setFollowNew] = useState(true);
  const [newOnly, setNewOnly] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [tvdbCandidates, setTvdbCandidates] = useState<TvdbCandidate[] | null>(null);
  const [tvdbChoice, setTvdbChoice] = useState<number | null>(null);

  const available = seasons.filter(
    (season) => season.number > 0 && (!season.air_date || season.air_date <= today()),
  );

  useEffect(() => {
    setExpanded(!follow);
    setFollowNew(follow ? follow.follow : true);
  }, [follow]);

  useEffect(() => {
    if (follow) return;
    if (available.length && !selected.length && !newOnly) {
      setSelected([available[available.length - 1].number]);
    }
  }, [available.length, follow]);

  const applyPreset = async (kind: PresetId) => {
    setMessage(null);
    setError(null);
    setPreset(kind);
    const first = available[0]?.number;
    const last = available[available.length - 1]?.number;
    const wanted =
      kind === "pilot"
        ? first
          ? [first]
          : []
        : kind === "now"
          ? last
            ? [last]
            : []
          : kind === "all"
            ? available.map((season) => season.number)
            : [];

    if (!follow) {
      setSelected(wanted);
      setNewOnly(kind === "new");
      setFollowNew(true);
      return;
    }

    // после запроса пресет меняет мониторинг сезонов
    setBusy(true);
    try {
      if (kind === "new") {
        await api.setSeriesFollow(tmdbId, true);
      } else {
        for (const season of available) {
          const current =
            view?.seasons.find((item) => item.season === season.number)
              ?.monitored ?? false;
          const should = wanted.includes(season.number);
          if (should !== current) {
            await api.setSeasonMonitor(tmdbId, season.number, should);
          }
        }
      }
      await onChanged();
      setMessage("Мониторинг сезонов обновлён");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Не удалось изменить сезоны");
    } finally {
      setBusy(false);
    }
  };

  const changeFollow = async (value: boolean) => {
    setFollowNew(value);
    if (!follow) return;
    setBusy(true);
    setError(null);
    try {
      await api.setSeriesFollow(tmdbId, value);
      await onChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Не удалось изменить слежение");
      setFollowNew(follow.follow);
    } finally {
      setBusy(false);
    }
  };

  const request = useCallback(
    async (confirmedTvdbId?: number) => {
      setError(null);
      setMessage(null);
      if (!newOnly && !selected.length) {
        setError("Выберите сезон или пресет");
        return false;
      }
      setBusy(true);
      try {
        await api.requestSeries(tmdbId, {
          seasons: newOnly ? [] : selected,
          quality,
          follow: followNew,
          new_only: newOnly,
          ...(confirmedTvdbId ? { tvdb_id: confirmedTvdbId } : {}),
        });
        setTvdbCandidates(null);
        setTvdbChoice(null);
        await onChanged();
        setMessage("Сериал добавлен в Sonarr");
        return true;
      } catch (err) {
        const confirmation = tvdbConfirmation(err);
        if (confirmation) {
          setTvdbCandidates(confirmation.candidates);
          setTvdbChoice(null);
          return false;
        }
        setError(err instanceof Error ? err.message : "Не удалось добавить сериал");
        return false;
      } finally {
        setBusy(false);
      }
    },
    [tmdbId, newOnly, selected, quality, followNew, onChanged],
  );

  const cancelTvdbConfirmation = () => {
    setTvdbCandidates(null);
    setTvdbChoice(null);
    setError(null);
  };

  const activeQuality = follow ? follow.quality : quality;

  const chooseQuality = async (value: RequestQuality) => {
    setError(null);
    setMessage(null);
    if (!follow) {
      onQualityChange(value);
      return;
    }
    if (value === follow.quality) return;
    setBusy(true);
    try {
      await api.setSeriesQuality(tmdbId, value);
      await onChanged();
      setMessage("Качество обновлено");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Не удалось изменить качество");
    } finally {
      setBusy(false);
    }
  };

  useEffect(() => {
    if (follow) {
      onRegister(null);
      return;
    }
    onRegister(request);
    return () => onRegister(null);
  }, [onRegister, request, follow]);

  const monitoredSeasons = (view?.seasons ?? [])
    .filter((item) => item.monitored)
    .map((item) => `сезон ${item.season}`);
  const summary = monitoredSeasons.length
    ? monitoredSeasons.join(", ")
    : follow
      ? "сезоны не выбраны"
      : "";

  return (
    <section className="series-download">
      <div className="settings-head">
        <strong>Загрузка сериала</strong>
        <div className="series-download-head">
          {follow && (
            <span className={`badge ${follow.follow ? "badge-ok" : ""}`}>
              {follow.follow ? "слежу за новыми" : "слежение выключено"}
            </span>
          )}
          {follow && (
            <button
              type="button"
              className="btn btn-ghost btn-small"
              onClick={() => setExpanded((value) => !value)}
            >
              {expanded ? "Свернуть" : "Изменить"}
            </button>
          )}
        </div>
      </div>

      {follow && !expanded ? (
        <p className="series-summary">
          {view?.quality ?? follow.quality}
          {(view?.upgrade ?? follow.upgrade) &&
          (view?.library_quality ?? follow.library_quality)
            ? ` · в медиатеке ${view?.library_quality ?? follow.library_quality}`
            : ""}{" "}
          · {summary}
        </p>
      ) : (
        <>
          {qualities.length > 0 && (
            <div className="chips series-qualities">
              {qualities.map((option) => (
                <button
                  key={option.id}
                  type="button"
                  className={`chip${activeQuality === option.id ? " selected" : ""}`}
                  title={option.profile}
                  disabled={busy}
                  onClick={() => void chooseQuality(option.id as RequestQuality)}
                >
                  {option.label}
                </button>
              ))}
            </div>
          )}

          <div className="chips series-presets">
            {PRESETS.map((item) => (
              <button
                key={item.id}
                type="button"
                className={`chip${preset === item.id ? " selected" : ""}`}
                title={item.hint}
                disabled={busy}
                onClick={() => applyPreset(item.id)}
              >
                {item.label}
              </button>
            ))}
          </div>

          <label className="download-option">
            <input
              type="checkbox"
              checked={follow ? follow.follow : followNew}
              onChange={(event) => changeFollow(event.target.checked)}
              disabled={busy}
            />
            следить за новыми сериями и сезонами
          </label>

          <p className="hint">
            {follow
              ? "Чипы качества меняют профиль Sonarr, пресеты — мониторинг сезонов. Отдельные серии — кнопкой «Скачать» в блоке «Сезоны»."
              : "Пресеты задают, что скачать. Отдельные серии включаются позже в блоке «Сезоны»."}
          </p>
        </>
      )}

      {tvdbCandidates !== null && (
        <div
          className="tvdb-confirm"
          role="group"
          aria-label="Подтверждение сериала в TVDB"
        >
          {tvdbCandidates.length > 0 ? (
            <>
              <p className="tvdb-confirm-title">
                Не удалось автоматически сопоставить сериал с TVDB.
              </p>
              <p className="hint">
                Выберите подходящий вариант — после подтверждения сериал добавится в Sonarr.
              </p>
              <div className="tvdb-candidates">
                {tvdbCandidates.map((candidate) => (
                  <label key={candidate.tvdb_id} className="tvdb-candidate">
                    <input
                      type="radio"
                      name={`tvdb-candidate-${tmdbId}`}
                      checked={tvdbChoice === candidate.tvdb_id}
                      disabled={busy}
                      onChange={() => setTvdbChoice(candidate.tvdb_id)}
                    />
                    <span>
                      {candidate.title || `TVDB ${candidate.tvdb_id}`}
                      {candidate.year ? ` · ${candidate.year}` : ""}
                      {` · TVDB ${candidate.tvdb_id}`}
                      {candidate.tmdb_id ? ` · TMDb ${candidate.tmdb_id}` : ""}
                    </span>
                  </label>
                ))}
              </div>
              <div className="tvdb-confirm-actions">
                <button
                  type="button"
                  className="btn btn-small"
                  disabled={busy || tvdbChoice === null}
                  onClick={() => {
                    if (tvdbChoice !== null) void request(tvdbChoice);
                  }}
                >
                  Добавить выбранный
                </button>
                <button
                  type="button"
                  className="btn btn-ghost btn-small"
                  disabled={busy}
                  onClick={cancelTvdbConfirmation}
                >
                  Отмена
                </button>
              </div>
            </>
          ) : (
            <>
              <p className="form-error">
                В TVDB не нашлось подходящего сериала. Добавить в Sonarr нельзя.
              </p>
              <div className="tvdb-confirm-actions">
                <button
                  type="button"
                  className="btn btn-ghost btn-small"
                  onClick={cancelTvdbConfirmation}
                >
                  Отмена
                </button>
              </div>
            </>
          )}
        </div>
      )}

      {error && <p className="form-error">{error}</p>}
      {message && <p className="muted">{message}</p>}
    </section>
  );
}
