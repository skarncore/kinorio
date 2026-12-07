import { useEffect, useReducer, useRef, useState } from "react";
import type { Card, TrailerCandidate } from "../types";
import { initReel, nextTrailerAfterError, reelReducer } from "../reelReducer";
import { loadYouTube } from "../youtube";

export interface ReelItem {
  card: Card;
  trailers: TrailerCandidate[];
}

interface Props {
  items: ReelItem[];
  mock: boolean;
  startIndex?: number;
  onFinish: () => void;
  onExit: () => void;
}

const MOCK_DURATION = 15;

export default function TrailerReel({ items, mock, startIndex = 0, onFinish, onExit }: Props) {
  const [state, dispatch] = useReducer(reelReducer, undefined, () =>
    initReel(items.length, startIndex),
  );
  const [trailerIndex, setTrailerIndex] = useState(0);
  const hostRef = useRef<HTMLDivElement>(null);
  const hostId = useRef(`yt-reel-${Math.random().toString(36).slice(2)}`);
  const playerRef = useRef<any>(null);
  const mutedRef = useRef(state.muted);
  const elapsedRef = useRef(0);
  const finishedRef = useRef(false);
  const advanceRef = useRef<() => void>(() => undefined);
  const errorRef = useRef<() => void>(() => undefined);
  const [position, setPosition] = useState(0);
  const [duration, setDuration] = useState(mock ? MOCK_DURATION : 0);
  const [ytFailed, setYtFailed] = useState(false);

  const current = items[state.index];
  // на ТВ в один ряд помещается не больше шести вариантов ролика
  const trailers = (current?.trailers ?? []).slice(0, 6);
  const safeTrailerIndex = Math.min(trailerIndex, Math.max(0, trailers.length - 1));
  const trailer = trailers[safeTrailerIndex] ?? null;
  const phase = state.phase;
  const hasRussian = trailers.some((item) => item.language === "ru");

  const chooseTrailer = (index: number) => {
    if (index < 0 || index >= trailers.length || index === safeTrailerIndex) return;
    setTrailerIndex(index);
    if (phase === "paused") dispatch({ type: "resume" });
  };

  const trailerKind = (item: TrailerCandidate) => {
    if (item.type === "Teaser") return "тизер";
    if (item.type === "Trailer") return "трейлер";
    return item.type.toLowerCase();
  };

  const nextCandidate = () => {
    if (phase === "idle") {
      if (state.index + 1 >= state.total) return;
      setTrailerIndex(0);
      dispatch({ type: "skipTo", index: state.index + 1 });
      return;
    }
    goNextCandidate();
  };

  const goNextCandidate = () => {
    setTrailerIndex(0);
    dispatch({ type: "next" });
  };

  const handlePlayerError = () => {
    setYtFailed(true);
    const decision = nextTrailerAfterError(safeTrailerIndex, trailers.length);
    if (decision.advanceCandidate) {
      setTrailerIndex(0);
      dispatch({ type: "next" });
    } else {
      setPosition(0);
      setTrailerIndex(decision.trailerIndex);
    }
  };

  advanceRef.current = goNextCandidate;
  errorRef.current = handlePlayerError;

  useEffect(() => {
    mutedRef.current = state.muted;
    const player = playerRef.current;
    if (!player || mock) return;
    if (state.muted) player.mute?.();
    else player.unMute?.();
  }, [state.muted, mock]);

  useEffect(() => {
    if (phase === "finished" && !finishedRef.current) {
      finishedRef.current = true;
      onFinish();
    }
  }, [phase, onFinish]);

  useEffect(() => {
    elapsedRef.current = 0;
    setPosition(0);
  }, [state.index, trailerIndex]);

  useEffect(() => {
    if (phase === "idle" || phase === "finished") return;
    if (!trailer) dispatch({ type: "placeholder" });
  }, [phase, trailer]);

  useEffect(() => {
    if (phase !== "placeholder") return;
    const timer = window.setTimeout(() => advanceRef.current(), 4000);
    return () => window.clearTimeout(timer);
  }, [phase, state.index]);

  useEffect(() => {
    if (!mock || phase !== "playing") return;
    const started = Date.now() - elapsedRef.current * 1000;
    const timer = window.setInterval(() => {
      const next = Math.min(MOCK_DURATION, (Date.now() - started) / 1000);
      elapsedRef.current = next;
      setPosition(next);
      if (next >= MOCK_DURATION) {
        window.clearInterval(timer);
        advanceRef.current();
      }
    }, 200);
    return () => window.clearInterval(timer);
  }, [mock, phase]);

  useEffect(() => {
    if (mock || phase === "idle" || phase === "finished" || !trailer) return;
    let cancelled = false;
    setYtFailed(false);
    loadYouTube()
      .then((YT) => {
        if (cancelled || !YT || !hostRef.current) return;
        if (!playerRef.current) {
          let mount = document.getElementById(hostId.current);
          if (!mount) {
            mount = document.createElement("div");
            mount.id = hostId.current;
            mount.style.width = "100%";
            mount.style.height = "100%";
            hostRef.current.appendChild(mount);
          }
          playerRef.current = new YT.Player(mount, {
            videoId: trailer.youtube_key,
            playerVars: {
              autoplay: 1,
              controls: 0,
              rel: 0,
              modestbranding: 1,
              playsinline: 1,
            },
            events: {
              onReady: (event: any) => {
                event.target.playVideo();
                if (mutedRef.current) event.target.mute();
              },
              onStateChange: (event: any) => {
                if (event.data === 0) advanceRef.current();
              },
              onError: () => errorRef.current(),
            },
          });
        } else {
          playerRef.current.loadVideoById(trailer.youtube_key);
          playerRef.current.playVideo();
        }
      })
      .catch(() => {
        if (cancelled) return;
        setYtFailed(true);
        dispatch({ type: "placeholder" });
      });
    return () => {
      cancelled = true;
    };
  }, [mock, phase === "finished", state.index, safeTrailerIndex, trailer?.youtube_key]);

  useEffect(() => {
    if (mock || phase !== "playing") return;
    const timer = window.setInterval(() => {
      const player = playerRef.current;
      if (player?.getCurrentTime) {
        setPosition(player.getCurrentTime() || 0);
        setDuration(player.getDuration() || 0);
      }
    }, 500);
    return () => window.clearInterval(timer);
  }, [mock, phase, state.index]);

  useEffect(() => {
    return () => {
      try {
        playerRef.current?.destroy?.();
      } catch {
        /* ignore */
      }
    };
  }, []);

  useEffect(() => {
    const player = playerRef.current;
    if (!player || mock || phase === "idle" || phase === "finished") return;
    if (phase === "paused") player.pauseVideo?.();
    if (phase === "playing" && !ytFailed) player.playVideo?.();
  }, [phase, mock, ytFailed]);

  const togglePlay = () => {
    if (phase === "paused") dispatch({ type: "resume" });
    else if (phase === "playing") dispatch({ type: "pause" });
    else if (phase === "idle") dispatch({ type: "start" });
  };

  const repeat = () => {
    dispatch({ type: "repeat" });
    if (!mock) {
      playerRef.current?.seekTo?.(0, true);
      playerRef.current?.playVideo?.();
    }
  };

  const progress = duration > 0 ? Math.min(1, position / duration) : 0;
  const badge = trailer && trailer.type !== "Trailer" ? "Тизер" : null;

  return (
    <section className="reel">
      <div className="reel-top">
        <button className="btn btn-ghost" onClick={onExit}>
          ← Выйти
        </button>
        <div className="reel-count">
          {state.index + 1} из {state.total}
        </div>
      </div>

      <div className={`reel-stage phase-${phase}`} onClick={togglePlay} role="presentation">
        {mock ? (
          <div className="mock-player">
            <span className="mock-tag">MOCK</span>
            <div className="mock-title">{current?.card.title}</div>
            <div className="mock-reel" aria-hidden>
              <span />
              <span />
              <span />
            </div>
          </div>
        ) : (
          <div className="yt-host" ref={hostRef} />
        )}

        {phase === "idle" && (
          <div className="reel-idle">
            <p className="eyebrow">
              Трейлер {state.index + 1} из {state.total}
            </p>
            <h1>{current?.card.title}</h1>
            <p className="muted">
              {current?.card.year ?? ""} · {current?.card.reason || "трейлер"}
            </p>
            <button
              className="btn btn-primary btn-large"
              onClick={() => dispatch({ type: "start" })}
            >
              Начать показ
            </button>
            <p className="hint">Звук включится после нажатия — так требует браузер.</p>
            {trailer && !hasRussian && (
              <p className="hint">
                Русского трейлера нет — показываем оригинальный
                {trailer.language ? ` (${trailer.language})` : ""}.
              </p>
            )}
            {trailer && !trailer.official && (
              <p className="hint">
                Ролик неофициальный (фанатский перевод/дубляж).
              </p>
            )}
          </div>
        )}

        {phase === "placeholder" && (
          <div className="reel-idle">
            <p className="eyebrow">
              Трейлер {state.index + 1} из {state.total}
            </p>
            <h1>{current?.card.title}</h1>
            <p className="trailer-missing">Трейлер недоступен</p>
            <p className="muted">
              {ytFailed
                ? "YouTube не дал встроить ролики этого фильма"
                : "TMDb не вернул официальных роликов"}{" "}
              — переходим дальше.
            </p>
            <button className="btn btn-primary" onClick={goNextCandidate}>
              Дальше
            </button>
          </div>
        )}

        <div className="reel-caption">
          <div>
            <strong>{current?.card.title}</strong>
            <span className="muted"> · {current?.card.year ?? ""}</span>
          </div>
          <div className="reel-badges">
            {badge && <span className="badge badge-teaser">{badge}</span>}
            {current?.card.rating != null && (
              <span className="badge badge-rating">★ {current.card.rating.toFixed(1)}</span>
            )}
            {trailer && !trailer.official && (
              <span className="badge badge-unofficial">неофиц.</span>
            )}
            {trailer?.language && (
              <span className="badge badge-lang">{trailer.language}</span>
            )}
            {trailers.length > 1 && (
              <span className="badge badge-lang">
                ролик {safeTrailerIndex + 1}/{trailers.length}
              </span>
            )}
          </div>
        </div>

        {phase !== "idle" && (
          <div className="reel-progress">
            <div className="progress-fill" style={{ width: `${progress * 100}%` }} />
          </div>
        )}
      </div>

      {trailers.length > 1 && (
        <div className="reel-picker" role="group" aria-label="Выбор ролика">
          {trailers.map((item, index) => (
            <button
              key={item.youtube_key}
              type="button"
              className={`trailer-chip ${index === safeTrailerIndex ? "active" : ""}`}
              onClick={() => chooseTrailer(index)}
              title={item.official ? "Официальный ролик" : "Неофициальный ролик"}
            >
              {item.language?.toUpperCase() ?? "?"} · {trailerKind(item)}
              {!item.official ? " · неофиц." : ""}
            </button>
          ))}
        </div>
      )}

      <div className="reel-controls">
        <button className="btn btn-ghost" onClick={togglePlay} disabled={phase === "idle"}>
          {phase === "paused" ? "Продолжить" : "Пауза"}
        </button>
        <button
          className="btn btn-ghost"
          onClick={() => dispatch({ type: "toggleMute" })}
          disabled={phase === "idle"}
        >
          {state.muted ? "Включить звук" : "Без звука"}
        </button>
        <button className="btn btn-ghost" onClick={repeat} disabled={phase === "idle"}>
          Повторить
        </button>
        <button
          className="btn btn-ghost"
          onClick={nextCandidate}
          disabled={phase === "idle" && state.index + 1 >= state.total}
        >
          Пропустить
        </button>
        <button
          className="btn btn-primary"
          onClick={nextCandidate}
          disabled={phase === "idle" && state.index + 1 >= state.total}
        >
          Следующий
        </button>
      </div>
    </section>
  );
}
