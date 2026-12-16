import { useEffect, useState } from "react";
import { api } from "./api";
import type { Card, RequestOut } from "./types";

export type RequestQuality = "720p" | "1080p" | "4k";

function qualityFromProfile(profile: string | null | undefined): RequestQuality {
  if (profile && /2160|4k|ultra/i.test(profile)) return "4k";
  if (profile && /720/i.test(profile)) return "720p";
  return "1080p";
}

const QUALITY_RANK: Record<RequestQuality, number> = {
  "720p": 1,
  "1080p": 2,
  "4k": 3,
};

/** Ранг подписи качества из Jellyfin: `4K HDR`, `1080p`, `576p`. */
export function libraryQualityRank(
  label: string | null | undefined,
): number | null {
  if (!label) return null;
  if (/2160|4k|uhd|ultra/i.test(label)) return 3;
  if (/1080/i.test(label)) return 2;
  if (/720/i.test(label)) return 1;
  if (/576|480|dvd|sd/i.test(label)) return 0;
  return null;
}

/** Выбранный профиль выше того, что уже скачано. */
export function isQualityUpgrade(
  selected: RequestQuality,
  libraryQuality: string | null | undefined,
): boolean {
  const rank = libraryQualityRank(libraryQuality);
  return rank !== null && QUALITY_RANK[selected] > rank;
}

/** Профиль, соответствующий скачанному файлу: его и показываем выбранным. */
export function libraryQualityChoice(
  label: string | null | undefined,
): RequestQuality | null {
  const rank = libraryQualityRank(label);
  if (rank === null) return null;
  if (rank >= 3) return "4k";
  if (rank >= 2) return "1080p";
  return "720p";
}


/** Качество загрузки для текущей сессии: выбор пользователя или профиль сессии. */
export function useRequestQuality(sessionId: string) {
  const storageKey = `kinorio.quality.${sessionId}`;
  const [quality, setQuality] = useState<RequestQuality>(() =>
    localStorage.getItem(storageKey) === "4k" ? "4k" : "1080p",
  );

  useEffect(() => {
    if (localStorage.getItem(storageKey)) return;
    api
      .session(sessionId)
      .then((session) => setQuality(qualityFromProfile(session.quality_profile)))
      .catch(() => undefined);
  }, [sessionId, storageKey]);

  const choose = (value: RequestQuality) => {
    setQuality(value);
    localStorage.setItem(storageKey, value);
  };

  return { quality, choose };
}

export function useRequestTracking() {
  const [requests, setRequests] = useState<Record<string, RequestOut>>({});

  const track = (request: RequestOut) => {
    setRequests((prev) => ({ ...prev, [request.title_id]: request }));
  };

  useEffect(() => {
    const active = Object.values(requests).filter((item) =>
      ["requested", "searching", "downloading", "upgrading"].includes(item.status),
    );
    if (!active.length) return;
    const timer = window.setInterval(async () => {
      const updates = await Promise.all(
        active.map((item) => api.request(item.id).catch(() => null)),
      );
      setRequests((prev) => {
        const next = { ...prev };
        for (const update of updates) {
          if (update) next[update.title_id] = update;
        }
        return next;
      });
    }, 5000);
    return () => window.clearInterval(timer);
  }, [requests]);

  return { requests, track };
}

export function applyRequest(card: Card, request?: RequestOut): Card {
  if (!request) return card;
  if (request.status === "available") {
    // файл уже импортирован, но Jellyfin может ещё не видеть его
    const playable = Boolean(card.jellyfin_url);
    return {
      ...card,
      status: playable ? "in_library" : "imported",
      action: playable ? "play" : "none",
      request_state: "available",
    };
  }
  if (request.status === "failed") {
    const playable = Boolean(card.jellyfin_url);
    return {
      ...card,
      status: playable ? card.status : "failed",
      action: playable ? "play" : "request",
      request_state: "failed",
    };
  }
  if (request.status === "cancelled") {
    // заявку отменили — карточка возвращается к своему состоянию
    return card;
  }
  if (request.status === "upgrading") {
    // файл есть, но ниже запрошенного: в медиатеку ещё не «готово»
    return {
      ...card,
      status: "library_low_quality",
      action: "watch_status",
      request_state: "upgrading",
    };
  }
  if (request.status === "downloading") {
    return {
      ...card,
      status: "downloading",
      action: "watch_status",
      request_state: "downloading",
    };
  }
  return {
    ...card,
    status: "requested",
    action: "watch_status",
    request_state: "requested",
  };
}
