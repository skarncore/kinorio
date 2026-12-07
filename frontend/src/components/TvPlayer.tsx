import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { MouseEvent } from "react";
import Hls from "hls.js";
import type { IptvChannel, IptvStream } from "../types";
import { qualityLabel, sortStreams, hostOf, permissionLabel } from "../tvQuality";
import {
  absoluteStreamUrl,
  nativeMimeFor,
  nativePlaybackAvailable,
  playNative,
} from "../nativePlayer";
import { useBackHandler } from "../backHandler";
import { useFocusTrap } from "../useFocusTrap";

interface Props {
  channel: IptvChannel;
  onClose: () => void;
  onPrev?: () => void;
  onNext?: () => void;
}

interface LevelOption {
  index: number;
  label: string;
}

const MAX_RETRIES = 2;

export default function TvPlayer({ channel, onClose, onPrev, onNext }: Props) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const wrapRef = useRef<HTMLDivElement>(null);
  const barRef = useRef<HTMLDivElement>(null);
  const [error, setError] = useState<string | null>(null);
  const [muted, setMuted] = useState(true);
  const [volume, setVolume] = useState(1);
  const [loading, setLoading] = useState(true);
  const [levels, setLevels] = useState<LevelOption[]>([]);
  const [level, setLevel] = useState(-1);
  const [attempt, setAttempt] = useState(0);
  const [streamIndex, setStreamIndex] = useState(0);
  const [isFullscreen, setIsFullscreen] = useState(false);
  const [barVisible, setBarVisible] = useState(true);
  const hideTimer = useRef<number | null>(null);

  const candidates = useMemo(() => {
    const list: IptvStream[] = channel.streams?.length
      ? channel.streams
      : [
          {
            stream_id: "primary",
            url: channel.url,
            stream_type: channel.format,
            source_name: channel.source_name || channel.source,
            source_type: channel.source,
            is_official: channel.is_official,
            permission: channel.permission,
            source_page: channel.source_page,
            reserve: false,
            priority: 1,
            resolution: channel.quality,
            height: null,
            bitrate: channel.bitrate,
            availability: channel.availability,
            last_checked: channel.last_checked,
          } as IptvStream,
        ];
    return sortStreams(list.filter((item) => item.availability !== "offline"));
  }, [channel]);

  const stream = candidates[Math.min(streamIndex, candidates.length - 1)] ?? null;
  const nativeAvailable = nativePlaybackAvailable();

  // в списке — один вариант на CDN: у канала бывает несколько адресов
  // одного и того же хоста, и они выглядят как дубли
  const sourceOptions = useMemo(() => {
    const seen = new Map<string, number>();
    candidates.forEach((item, index) => {
      const key = `${item.source_type}:${hostOf(item.url)}`;
      if (!seen.has(key)) seen.set(key, index);
    });
    return [...seen.entries()].map(([key, index]) => ({
      key,
      index,
      stream: candidates[index],
    }));
  }, [candidates]);

  const activeKey = stream ? `${stream.source_type}:${hostOf(stream.url)}` : "";
  const activeOption = Math.max(
    0,
    sourceOptions.findIndex((item) => item.key === activeKey),
  );

  const isDash =
    stream?.stream_type === "dash" || (stream?.url || "").toLowerCase().endsWith(".mpd");
  // и HLS, и DASH идут через наш прокси: чужие CDN не отдают CORS
  const streamUrl = stream
    ? isDash
      ? `/api/iptv/dash?url=${encodeURIComponent(stream.url)}`
      : `/api/iptv/hls?url=${encodeURIComponent(stream.url)}`
    : "";

  useEffect(() => {
    setStreamIndex(0);
    setAttempt(0);
  }, [channel.id]);

  // в полноэкранном режиме панель уезжает через 3 секунды простоя
  useEffect(() => {
    if (hideTimer.current) {
      window.clearTimeout(hideTimer.current);
      hideTimer.current = null;
    }
    if (!isFullscreen) {
      setBarVisible(true);
      return;
    }
    setBarVisible(true);
    hideTimer.current = window.setTimeout(() => setBarVisible(false), 3000);
    return () => {
      if (hideTimer.current) window.clearTimeout(hideTimer.current);
    };
  }, [isFullscreen]);

  const revealBar = () => {
    setBarVisible(true);
    if (!isFullscreen) return;
    if (hideTimer.current) window.clearTimeout(hideTimer.current);
    hideTimer.current = window.setTimeout(() => setBarVisible(false), 3000);
  };

  // скрытая панель не должна ловить фокус с пульта
  useEffect(() => {
    const bar = barRef.current;
    if (!bar) return;
    if (barVisible) {
      bar.removeAttribute("inert");
      return;
    }
    if (bar.contains(document.activeElement)) {
      wrapRef.current?.focus();
    }
    bar.setAttribute("inert", "");
  }, [barVisible]);

  const onPlayerMouseMove = () => {
    // простое и надёжное правило: в полноэкранном режиме любое движение
    // мыши показывает панель, дальше она сама уезжает через 3 секунды
    if (!isFullscreen) return;
    revealBar();
  };

  useEffect(() => {
    const video = videoRef.current;
    if (!video) return;
    if (!stream || !streamUrl) {
      setLoading(false);
      setError("Нет доступных источников этого канала.");
      return;
    }
    // На телевизоре играет нативный Media3: HDR/DV, AFR и passthrough
    // доступны только ему, <video> в WebView их не умеет.
    if (nativeAvailable) {
      const started = playNative({
        url: absoluteStreamUrl(streamUrl),
        mime: nativeMimeFor(isDash),
        title: channel.name,
        startMs: 0,
      });
      if (started) {
        onClose();
        return;
      }
    }
    setError(null);
    setLoading(true);
    setLevels([]);
    setLevel(-1);
    let finished = false;
    let hls: Hls | null = null;
    let dash: any = null;

    const timer = window.setTimeout(() => {
      if (finished) return;
      retry("Канал не отвечает.");
    }, 15000);

    const done = () => {
      finished = true;
      window.clearTimeout(timer);
      setLoading(false);
    };

    const retry = (message: string) => {
      done();
      if (attempt < MAX_RETRIES) {
        setError(`${message} Переподключаемся…`);
        window.setTimeout(() => setAttempt((value) => value + 1), 1500 * (attempt + 1));
        return;
      }
      if (streamIndex + 1 < candidates.length) {
        // резервный поток того же канала — канал в интерфейсе не меняется
        setError(`${message} Переключаемся на резервный источник…`);
        setStreamIndex((value) => value + 1);
        setAttempt(0);
        return;
      }
      setError(message);
    };

    if (isDash) {
      import("dashjs").then((module) => {
        const dashjs = (module as any).default ?? module;
        dash = dashjs.MediaPlayer().create();
        (video as any).__dashPlayer = dash;
        dash.initialize(video, streamUrl, true);
        dash.on("streamInitialized", () => {
          done();
          const list = dash.getBitrateInfoListFor("video") || [];
          setLevels(
            list.map((item: any, index: number) => ({
              index,
              label: item.height ? `${item.height}p` : `${Math.round((item.bitrate || 0) / 1000)} кбит/с`,
            })),
          );
        });
        dash.on("error", () => retry("Не удалось воспроизвести DASH-поток."));
      });
    } else if (Hls.isSupported()) {
      hls = new Hls({ enableWorker: true, manifestLoadingTimeOut: 12000 });
      (video as any).__hlsInstance = hls;
      hls.loadSource(streamUrl);
      hls.attachMedia(video);
      hls.on(Hls.Events.MANIFEST_PARSED, () => {
        done();
        setLevels(
          hls!.levels
            .map((item, index) => ({
              index,
              label: item.height ? `${item.height}p` : `${Math.round(item.bitrate / 1000)} кбит/с`,
            }))
            .filter((item, index, array) => array.findIndex((x) => x.label === item.label) === index),
        );
      });
      hls.on(Hls.Events.ERROR, (_event, data) => {
        if (!data.fatal) return;
        retry(
          data.type === Hls.ErrorTypes.NETWORK_ERROR
            ? "Поток недоступен: канал не отвечает или закрыт по региону."
            : "Не удалось воспроизвести поток.",
        );
      });
    } else if (video.canPlayType("application/vnd.apple.mpegurl")) {
      video.src = streamUrl;
      video.addEventListener("loadedmetadata", done, { once: true });
    } else {
      setError("Браузер не поддерживает HLS.");
      done();
    }

    video.muted = true;
    video.volume = volume;
    void video.play().catch(() => undefined);

    return () => {
      window.clearTimeout(timer);
      hls?.destroy();
      try {
        dash?.reset?.();
      } catch {
        /* ignore */
      }
      video.removeAttribute("src");
      video.load();
    };
  }, [streamUrl, attempt, isDash, streamIndex, candidates.length, nativeAvailable, channel.name]);

  useEffect(() => {
    const video = videoRef.current;
    if (!video) return;
    video.volume = volume;
    video.muted = volume === 0 ? true : muted;
  }, [volume, muted]);

  const togglePlay = () => {
    const video = videoRef.current;
    if (!video) return;
    if (video.paused) void video.play().catch(() => undefined);
    else video.pause();
  };

  const seekBy = (delta: number) => {
    const video = videoRef.current;
    if (!video || !Number.isFinite(video.duration)) return;
    video.currentTime = Math.max(
      0,
      Math.min(video.duration, video.currentTime + delta),
    );
  };

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.metaKey || event.ctrlKey || event.altKey) return;
      const target = event.target as HTMLElement | null;
      const inControl = target?.closest(
        'button, a, summary, [role="button"], input, select, textarea, [contenteditable="true"]',
      );

      if (event.key === "Escape") {
        event.preventDefault();
        event.stopPropagation();
        if (isFullscreen) {
          setIsFullscreen(false);
          return;
        }
        onClose();
        return;
      }

      if (!barVisible) {
        revealBar();
        if (event.key.startsWith("Arrow")) {
          event.preventDefault();
          event.stopPropagation();
        }
        return;
      }

      if (inControl) {
        // фокус на кнопке/поле: Enter, пробел и стрелки — их собственные
        return;
      }

      if (event.key === " " || event.key === "Enter") {
        event.preventDefault();
        event.stopPropagation();
        revealBar();
        togglePlay();
      } else if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
        event.preventDefault();
        event.stopPropagation();
        revealBar();
        seekBy(event.key === "ArrowLeft" ? -10 : 10);
      } else if (event.key === "ArrowUp" || event.key === "ArrowDown") {
        event.preventDefault();
        event.stopPropagation();
        revealBar();
        setVolume((value) =>
          Math.max(0, Math.min(1, value + (event.key === "ArrowUp" ? 0.05 : -0.05))),
        );
      }
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [barVisible, isFullscreen, onClose]);

  const handleBack = useCallback(() => {
    if (isFullscreen) {
      setIsFullscreen(false);
      return true;
    }
    onClose();
    return true;
  }, [isFullscreen, onClose]);
  useBackHandler(handleBack);
  useFocusTrap(wrapRef, true, "container");

  const selectLevel = (value: number) => {
    setLevel(value);
    const video = videoRef.current;
    if (!video) return;
    if (isDash) {
      // dashjs создаётся внутри эффекта; управляем через сохранённый инстанс
      const player = (video as any).__dashPlayer;
      if (player) {
        if (value < 0) {
          player.updateSettings({ streaming: { abr: { autoSwitchBitrate: { video: true } } } });
        } else {
          player.updateSettings({ streaming: { abr: { autoSwitchBitrate: { video: false } } } });
          player.setQualityFor("video", value, true);
        }
      }
      return;
    }
    const hls = (video as any).__hlsInstance as Hls | undefined;
    if (hls) hls.currentLevel = value;
  };

  const toggleMute = () => setMuted((value) => !value);

  const fullscreen = () => setIsFullscreen((value) => !value);

  return (
    <div className="tv-player-backdrop" onClick={onClose} role="presentation">
      <div
        className={`tv-player${isFullscreen ? " is-fullscreen" : ""}${
          isFullscreen && !barVisible ? " bar-hidden" : ""
        }`}
        ref={wrapRef}
        onClick={(event) => event.stopPropagation()}
        onMouseMove={onPlayerMouseMove}
        onPointerMove={onPlayerMouseMove}
        role="dialog"
        aria-modal="true"
        aria-label={`Плеер: ${channel.name}`}
        tabIndex={-1}
      >
        <video ref={videoRef} className="tv-video" playsInline controls={false} />
        {loading && !error && <div className="tv-player-hint">Подключаемся к каналу…</div>}
        {error && <div className="tv-player-error">{error}</div>}
        <div className="tv-player-bar" ref={barRef}>
          <div className="tv-player-title">
            <strong>{channel.name}</strong>
            <span className="muted">
              {qualityLabel(stream?.resolution ?? channel.quality)}
              {stream?.source_name ? ` · ${stream.source_name}` : ""}
              {permissionLabel(stream?.permission)
                ? ` · ${permissionLabel(stream?.permission)}`
                : ""}
              {streamIndex > 0 ? ` · резервный поток ${streamIndex + 1}/${candidates.length}` : ""}
              {channel.now ? ` · ${channel.now.title}` : ""}
            </span>
          </div>
          <div className="tv-player-actions">
            {onPrev && (
              <button className="btn btn-ghost" onClick={onPrev}>
                ← Канал
              </button>
            )}
            {onNext && (
              <button className="btn btn-ghost" onClick={onNext}>
                Канал →
              </button>
            )}
            {sourceOptions.length > 1 && (
              <select
                className="input tv-quality"
                value={activeOption}
                onChange={(event) => {
                  const option = sourceOptions[Number(event.target.value)];
                  if (!option) return;
                  setStreamIndex(option.index);
                  setAttempt(0);
                }}
                aria-label="Источник потока"
              >
                {sourceOptions.map((item, index) => (
                  <option key={item.key} value={index}>
                    {hostOf(item.stream.url)}
                    {item.stream.resolution
                      ? ` · ${qualityLabel(item.stream.resolution)}`
                      : ""}
                  </option>
                ))}
              </select>
            )}
            {levels.length > 1 && (
              <select
                className="input tv-quality"
                value={level}
                onChange={(event) => selectLevel(Number(event.target.value))}
                aria-label="Качество"
              >
                <option value={-1}>Авто</option>
                {levels.map((item) => (
                  <option key={item.index} value={item.index}>
                    {item.label}
                  </option>
                ))}
              </select>
            )}
            <input
              className="tv-volume"
              type="range"
              min={0}
              max={1}
              step={0.05}
              value={volume}
              onChange={(event) => setVolume(Number(event.target.value))}
              aria-label="Громкость"
            />
            <button className="btn btn-ghost" onClick={toggleMute}>
              {muted ? "Включить звук" : "Без звука"}
            </button>
            <button className="btn btn-ghost" onClick={fullscreen}>
              {isFullscreen ? "Свернуть" : "На весь экран"}
            </button>
            <button className="btn btn-primary" onClick={onClose}>
              Закрыть
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
