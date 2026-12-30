import { useEffect, useRef, useState } from "react";
import {
  backgroundMediaPaused,
  subscribeBackgroundMedia,
} from "../backgroundMedia";

interface Props {
  src: string;
  title: string;
}

// Видео-фон только для десктопа: на мобильных/узких экранах элемент
// вообще не_monтируется, остаётся текущий чёрный фон (D-108).
const DESKTOP_QUERY = "(min-width: 900px)";

function prefersReducedMotion(): boolean {
  return (
    typeof window !== "undefined" &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches
  );
}

function savesData(): boolean {
  const connection = (
    navigator as Navigator & {
      connection?: { saveData?: boolean; effectiveType?: string };
    }
  ).connection;
  if (!connection) return false;
  if (connection.saveData) return true;
  const effective = connection.effectiveType ?? "";
  return effective === "slow-2g" || effective === "2g";
}

/**
 * Ленивый автоплеер превью-клипа на странице тайтла (D-108).
 *
 * Без controls и спиннеров: до пересечения вьюпорта и простоя страницы
 * видео не создаётся; после `playing` плавно проявляется; вне вьюпорта и
 * на скрытой вкладке ставится на паузу; уважает prefers-reduced-motion и
 * saveData. Ошибка загрузки просто оставляет страницу без видео.
 */
export default function TitlePreview({ src, title }: Props) {
  const wrapperRef = useRef<HTMLDivElement>(null);
  const videoRef = useRef<HTMLVideoElement>(null);
  const [allowed, setAllowed] = useState(false);
  const [inView, setInView] = useState(false);
  const [idle, setIdle] = useState(false);
  const [shouldLoad, setShouldLoad] = useState(false);
  const [playing, setPlaying] = useState(false);
  const [failed, setFailed] = useState(false);
  const [suspended, setSuspended] = useState(backgroundMediaPaused);

  // Пока открыто окно трейлера, фоновый клип молчит и не тратит декодер.
  useEffect(() => subscribeBackgroundMedia(setSuspended), []);

  // Сброс при смене тайтла/URL
  useEffect(() => {
    setInView(false);
    setIdle(false);
    setShouldLoad(false);
    setPlaying(false);
    setFailed(false);
  }, [src]);

  useEffect(() => {
    if (!src) {
      setAllowed(false);
      return;
    }
    const media = window.matchMedia(DESKTOP_QUERY);
    const motion = window.matchMedia("(prefers-reduced-motion: reduce)");
    const update = () => {
      setAllowed(media.matches && !motion.matches && !prefersReducedMotion() && !savesData());
    };
    update();
    media.addEventListener("change", update);
    motion.addEventListener("change", update);
    return () => {
      media.removeEventListener("change", update);
      motion.removeEventListener("change", update);
    };
  }, [src]);

  // Пересечение вьюпорта: показывать/останавливать
  useEffect(() => {
    if (!allowed || failed || !src) return;
    const node = wrapperRef.current;
    if (!node) return;
    if (!("IntersectionObserver" in window)) {
      setInView(true);
      return;
    }
    const observer = new IntersectionObserver(
      (entries) => {
        const entry = entries[0];
        if (entry) setInView(entry.isIntersecting);
      },
      { threshold: 0.05 },
    );
    observer.observe(node);
    return () => observer.disconnect();
  }, [allowed, failed, src]);

  // Простой страницы: не начинаем загрузку во время её открытия и сети
  useEffect(() => {
    if (!allowed || failed || !src) return;
    let cancelled = false;
    let timer: number | undefined;
    const schedule = () => {
      if (cancelled) return;
      const idleCallback = (
        window as Window & {
          requestIdleCallback?: (
            cb: () => void,
            options?: { timeout?: number },
          ) => number;
        }
      ).requestIdleCallback;
      if (idleCallback) {
        idleCallback(() => {
          if (!cancelled) setIdle(true);
        }, { timeout: 1500 });
      } else {
        timer = window.setTimeout(() => {
          if (!cancelled) setIdle(true);
        }, 350);
      }
    };
    if (document.readyState === "complete") schedule();
    else window.addEventListener("load", schedule, { once: true });
    return () => {
      cancelled = true;
      if (timer !== undefined) window.clearTimeout(timer);
      window.removeEventListener("load", schedule);
    };
  }, [allowed, failed, src]);

  useEffect(() => {
    if (allowed && !failed && src && inView && idle) setShouldLoad(true);
  }, [allowed, failed, src, inView, idle]);

  // На сериалах блок «Загрузка сериала» широкий и идёт сразу под шапкой:
  // ограничиваем высоту превью, чтобы овал не уходил под кнопки управления.
  useEffect(() => {
    if (!allowed || !src) return;
    const node = wrapperRef.current;
    const page = node?.closest(".title-page");
    if (!node || !page) return;
    const update = () => {
      const blocker = page.querySelector(".series-download");
      if (!blocker) {
        node.style.removeProperty("--preview-height");
        return;
      }
      const rect = node.getBoundingClientRect();
      const blockerRect = blocker.getBoundingClientRect();
      // В интерфейсе есть масштаб (zoom): getBoundingClientRect отдаёт
      // экранные px, а CSS-переменная задаётся в zoom-независимых px.
      const scale = node.offsetWidth > 0 ? rect.width / node.offsetWidth : 1;
      const available = Math.floor(
        (blockerRect.top - rect.top) / (scale || 1) - 16,
      );
      node.style.setProperty("--preview-height", `${Math.max(0, available)}px`);
    };
    update();
    let observer: ResizeObserver | undefined;
    if (typeof ResizeObserver !== "undefined") {
      observer = new ResizeObserver(update);
      observer.observe(page);
      const info = page.querySelector(".title-info");
      if (info) observer.observe(info);
    }
    window.addEventListener("resize", update);
    return () => {
      observer?.disconnect();
      window.removeEventListener("resize", update);
      node.style.removeProperty("--preview-height");
    };
  }, [allowed, src]);

  // Управление воспроизведением: только во вьюпорте и на активной вкладке
  useEffect(() => {
    if (!shouldLoad) return;
    const video = videoRef.current;
    if (!video) return;
    video.muted = true;

    const play = () => {
      if (document.hidden || !inView || suspended) return;
      const promise = video.play();
      if (promise && typeof promise.catch === "function") {
        promise.catch(() => {
          /* автоплей может быть запрещён политикой — просто остаёмся скрыты */
        });
      }
    };
    const onVisibility = () => {
      if (document.hidden) video.pause();
      else play();
    };
    if (inView && !suspended) play();
    else video.pause();
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      document.removeEventListener("visibilitychange", onVisibility);
      video.pause();
    };
  }, [shouldLoad, inView, suspended]);

  // Страховка к нативному loop: в Safari после конца клипа иногда нужно
  // явно вернуть время в начало и снова запустить ролик.
  const restart = () => {
    const video = videoRef.current;
    if (!video) return;
    try {
      video.currentTime = 0;
    } catch {
      /* перемотка может быть недоступна до загрузки метаданных */
    }
    if (document.hidden || !inView || suspended) return;
    const promise = video.play();
    if (promise && typeof promise.catch === "function") {
      promise.catch(() => {
        /* автоплей может быть запрещён — клип просто останется на паузе */
      });
    }
  };

  if (!allowed || failed || !src) return null;

  return (
    <div
      ref={wrapperRef}
      className={`title-preview${playing ? " is-playing" : ""}`}
      aria-hidden="true"
      title={title}
    >
      {shouldLoad && (
        <video
          ref={videoRef}
          src={src}
          muted
          loop
          playsInline
          preload="none"
          controls={false}
          disablePictureInPicture
          tabIndex={-1}
          onPlaying={() => setPlaying(true)}
          onEnded={restart}
          onError={() => setFailed(true)}
        />
      )}
    </div>
  );
}
