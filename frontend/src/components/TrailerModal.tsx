import { useCallback, useEffect, useRef, useState } from "react";
import { setBackgroundMediaPaused } from "../backgroundMedia";
import { useConfig } from "../config";
import { nativePlaybackAvailable } from "../nativePlayer";
import { loadYouTube } from "../youtube";
import type { Card, TrailerCandidate } from "../types";
import { useBackHandler } from "../backHandler";
import { useFocusTrap } from "../useFocusTrap";

interface Props {
  card: Card;
  trailers: TrailerCandidate[];
  onClose: () => void;
}

type Phase = "loading" | "playing" | "paused" | "ended";

export default function TrailerModal({ card, trailers, onClose }: Props) {
  const config = useConfig();
  const mock = config.mock_mode;
  const [selected, setSelected] = useState(0);
  const [phase, setPhase] = useState<Phase>("loading");
  const [muted, setMuted] = useState(false);
  const [apiFailed, setApiFailed] = useState(false);
  const [fullscreen, setFullscreen] = useState(false);
  const [position, setPosition] = useState(0);
  const [duration, setDuration] = useState(0);
  const dialogRef = useRef<HTMLDivElement>(null);
  const hostRef = useRef<HTMLDivElement>(null);
  const hostId = useRef(`yt-modal-${Math.random().toString(36).slice(2)}`);
  const playerRef = useRef<any>(null);
  const selectedRef = useRef(0);
  const countRef = useRef(trailers.length);
  const mutedRef = useRef(false);

  selectedRef.current = selected;
  countRef.current = Math.min(trailers.length, 6);
  mutedRef.current = muted;

  const trailer = trailers[selected] ?? trailers[0] ?? null;
  const onAndroidTv = nativePlaybackAvailable();
  const visibleTrailers = trailers.slice(0, 6);
  const hasRussian = trailers.some((item) => item.language === "ru");
  const atStart = selected <= 0;
  const atEnd = selected >= visibleTrailers.length - 1;

  useEffect(() => {
    setSelected(0);
    setPhase("loading");
    setApiFailed(false);
  }, [card.tmdb_id]);

  useEffect(() => {
    setBackgroundMediaPaused(true);
    return () => setBackgroundMediaPaused(false);
  }, []);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  useEffect(() => {
    if (phase !== "loading" || apiFailed) return;
    // YouTube iframe API can be slow on throttled networks: fall back to a
    // plain iframe instead of showing a black rectangle forever.
    const timer = window.setTimeout(() => setApiFailed(true), 6000);
    return () => window.clearTimeout(timer);
  }, [phase, apiFailed, selected]);

  useEffect(() => {
    if (mock || apiFailed || !trailer) return;
    let cancelled = false;
    setPhase("loading");
    loadYouTube()
      .then((YT) => {
        if (cancelled || !YT || !hostRef.current) return;
        if (!playerRef.current) {
          // YT.Player replaces the node it is given; keep it outside React's tree
          // so a re-render does not detach the iframe.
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
              // В WebView 83 на приставке собственные контролы YouTube
              // схлопываются в нулевой блок (новый CSS плеера): пользуемся
              // панелью модалки, как в рееле.
              controls: onAndroidTv ? 0 : 1,
              rel: 0,
              modestbranding: 1,
              playsinline: 1,
            },
            events: {
              onReady: (event: any) => {
                event.target.playVideo();
                if (mutedRef.current) event.target.mute();
                setPhase("playing");
              },
              onStateChange: (event: any) => {
                if (event.data === 1) setPhase("playing");
                else if (event.data === 2) setPhase("paused");
                else if (event.data === 0) {
                  if (selectedRef.current + 1 < countRef.current) {
                    setSelected(selectedRef.current + 1);
                  } else {
                    setPhase("ended");
                  }
                }
              },
              onError: () => {
                if (selectedRef.current + 1 < countRef.current) {
                  setSelected(selectedRef.current + 1);
                } else {
                  setApiFailed(true);
                  setPhase("ended");
                }
              },
            },
          });
        } else {
          playerRef.current.loadVideoById(trailer.youtube_key);
          playerRef.current.playVideo();
        }
      })
      .catch(() => {
        setApiFailed(true);
        setPhase("ended");
      });
    return () => {
      cancelled = true;
    };
  }, [mock, apiFailed, selected, trailer?.youtube_key]);

  useEffect(() => {
    const player = playerRef.current;
    if (!player || mock) return;
    if (muted) player.mute?.();
    else player.unMute?.();
  }, [muted, mock]);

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
  }, [mock, phase]);

  useEffect(() => {
    return () => {
      try {
        // сначала глушим поток, потом убираем iframe: звук не тянется
        // хвостом после закрытия окна
        playerRef.current?.stopVideo?.();
        playerRef.current?.mute?.();
        playerRef.current?.destroy?.();
      } catch {
        /* ignore */
      }
      if (hostRef.current) hostRef.current.innerHTML = "";
    };
  }, []);

  const next = () => setSelected((value) => Math.min(value + 1, visibleTrailers.length - 1));
  const prev = () => setSelected((value) => Math.max(value - 1, 0));

  const togglePlay = () => {
    const player = playerRef.current;
    if (!player) return;
    if (phase === "playing") {
      player.pauseVideo?.();
      setPhase("paused");
    } else {
      player.playVideo?.();
      setPhase("playing");
    }
  };

  const handleBack = useCallback(() => {
    onClose();
    return true;
  }, [onClose]);
  useBackHandler(handleBack);
  useFocusTrap(dialogRef, true);

  const repeat = () => {
    const player = playerRef.current;
    if (!player) return;
    player.seekTo?.(0, true);
    player.playVideo?.();
    setPhase("playing");
  };

  const progress = duration > 0 ? Math.min(1, position / duration) : 0;

  return (
    <div
      className={`modal-backdrop is-trailer${fullscreen ? " is-fullscreen" : ""}`}
      onClick={onClose}
      role="presentation"
    >
      <div
        className={`modal trailer-modal${fullscreen ? " is-fullscreen" : ""}`}
        onClick={(event) => event.stopPropagation()}
        role="dialog"
        aria-modal="true"
        aria-labelledby="trailer-modal-title"
        ref={dialogRef}
        tabIndex={-1}
      >
        {visibleTrailers.length > 1 && (
          <div className="trailer-picker" role="group" aria-label="Выбор ролика">
            {visibleTrailers.map((item, index) => (
              <button
                key={item.youtube_key}
                className={`trailer-chip ${index === selected ? "active" : ""}`}
                onClick={() => setSelected(index)}
                title={item.official ? "Официальный ролик" : "Неофициальный ролик"}
              >
                {item.language?.toUpperCase() ?? "?"} ·{" "}
                {item.type === "Teaser" ? "тизер" : item.type === "Trailer" ? "трейлер" : item.type}
                {!item.official ? " · неофиц." : ""}
              </button>
            ))}
          </div>
        )}

        {trailer ? (
          mock ? (
            <div className="mock-player mock-player-small">
              <span className="mock-tag">MOCK</span>
              <div className="mock-title">{card.title}</div>
              <p className="muted">
                В mock-режиме YouTube не загружается. Включите реальные ключи в .env, чтобы
                смотреть трейлер.
              </p>
            </div>
          ) : apiFailed ? (
            <div
              className="iframe-wrap"
              style={{
                backgroundImage: `url(https://i.ytimg.com/vi/${trailer.youtube_key}/hqdefault.jpg)`,
                backgroundSize: "cover",
                backgroundPosition: "center",
              }}
            >
              <iframe
                key={trailer.youtube_key}
                title={`Трейлер: ${card.title}`}
                src={`https://www.youtube.com/embed/${trailer.youtube_key}?autoplay=1&rel=0&modestbranding=1`}
                allow="autoplay; encrypted-media; picture-in-picture"
                allowFullScreen
              />
            </div>
          ) : (
            <div
              className="iframe-wrap"
              style={{
                backgroundImage: `url(https://i.ytimg.com/vi/${trailer.youtube_key}/hqdefault.jpg)`,
                backgroundSize: "cover",
                backgroundPosition: "center",
              }}
            >
              <div className="yt-host-modal" ref={hostRef} />
              {phase === "loading" && <div className="player-loading">Загружаем ролик…</div>}
            </div>
          )
        ) : (
          <div className="empty-trailer">
            <p>Трейлера нет</p>
            <span className="muted">TMDb не вернул роликов для этого фильма.</span>
          </div>
        )}

        {phase !== "loading" && (
          <div className="modal-progress">
            <div className="progress-fill" style={{ width: `${progress * 100}%` }} />
          </div>
        )}

        <div className="tv-player-bar modal-bar">
          <div className="tv-player-title">
            <strong id="trailer-modal-title">{card.title}</strong>
            <span className="muted">
              {card.year ?? ""}{" "}
              {card.rating != null && (
                <span className="rating-inline">★ {card.rating.toFixed(1)}</span>
              )}{" "}
              {trailer ? `· ${trailer.type === "Teaser" ? "Тизер" : "Трейлер"}` : ""}
              {trailer && !trailer.official ? " · неофициальный" : ""}
              {visibleTrailers.length > 1 ? ` · ролик ${selected + 1} из ${visibleTrailers.length}` : ""}
              {trailer && !hasRussian ? " · русского трейлера нет" : ""}
            </span>
          </div>
          <div className="tv-player-actions">
          {!mock && !apiFailed && (
            <>
              <button className="btn btn-ghost" onClick={togglePlay} disabled={!trailer}>
                {phase === "paused" || phase === "ended" ? "Продолжить" : "Пауза"}
              </button>
              <button
                className="btn btn-ghost"
                onClick={() => setMuted((value) => !value)}
                disabled={!trailer}
              >
                {muted ? "Включить звук" : "Без звука"}
              </button>
              <button className="btn btn-ghost" onClick={repeat} disabled={!trailer}>
                Повторить
              </button>
            </>
          )}
          <button className="btn btn-ghost" onClick={prev} disabled={atStart}>
            ← Предыдущий
          </button>
          <button className="btn btn-primary" onClick={next} disabled={atEnd}>
            Следующий →
          </button>
          <button
            className="btn btn-ghost"
            onClick={() => setFullscreen((value) => !value)}
          >
            {fullscreen ? "Свернуть" : "На весь экран"}
          </button>
          <button className="btn btn-ghost" onClick={onClose}>
            Закрыть
          </button>
          </div>
        </div>
      </div>
    </div>
  );
}
