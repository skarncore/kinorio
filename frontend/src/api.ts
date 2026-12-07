import type { UiScale, TextSize } from "./uiScale";
import type {
  CandidatesOut,
  Card,
  Config,
  ContentType,
  HistoryItem,
  RequestOut,
  SearchResponse,
  SessionOut,
  TitleDetail,
  PersonPage,
  SettingsOut,
  MediaSettings,
  LibraryPage,
  PlaybackPlan,
  CalendarItem,
  CatalogPage,
  DownloadItem,
  DownloadPlan,
  DownloadSettings,
  QualityProfiles,
  NotificationSettings,
  SeriesFollow,
  SeriesSeasons,
  EpisodeOut,
  PendingDownload,
  IndexerAuth,
  IptvChannel,
  IptvCheckState,
  IptvGuide,
  IptvSettings,
  ReleaseCheck,
  ReleaseCheckState,
  RequestPlan,
  ServiceChecks,
  TrailerCandidate,
} from "./types";

export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, {
    ...init,
    headers: { "Content-Type": "application/json", ...(init?.headers || {}) },
  });
  if (!response.ok) {
    let detail = `HTTP ${response.status}`;
    try {
      const body = await response.json();
      detail = body.detail || detail;
    } catch {
      /* ignore */
    }
    throw new ApiError(typeof detail === "string" ? detail : JSON.stringify(detail), response.status);
  }
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

export const api = {
  config: () => request<Config>("/api/config"),

  search: (
    q: string,
    scope: "all" | "library",
    signal?: AbortSignal,
    limit = 20,
    page = 1,
  ) =>
    request<SearchResponse>(
      `/api/search?q=${encodeURIComponent(q)}&scope=${scope}&limit=${limit}&page=${page}`,
      { signal },
    ),

  trailers: (tmdbId: number, mediaType: "movie" | "tv" = "movie") =>
    request<TrailerCandidate[]>(`/api/trailers/${tmdbId}?media_type=${mediaType}`),

  title: (tmdbId: number, mediaType: "movie" | "tv" = "movie") =>
    request<TitleDetail>(`/api/titles/${tmdbId}?media_type=${mediaType}`),

  checkTitle: (tmdbId: number, mediaType: "movie" | "tv" = "movie") =>
    request<ReleaseCheck>(
      `/api/titles/${tmdbId}/check?media_type=${mediaType}`,
      { method: "POST" },
    ),

  season: (tmdbId: number, seasonNumber: number) =>
    request<EpisodeOut[]>(`/api/titles/${tmdbId}/season/${seasonNumber}`),

  person: (personId: number, page = 1) =>
    request<PersonPage>(`/api/people/${personId}?page=${page}&limit=42`),

  trending: (offset = 0, limit = 5, mediaType: "movie" | "tv" = "movie") =>
    request<Card[]>(
      `/api/trending?limit=${limit}&offset=${offset}&media_type=${mediaType}`,
    ),

  calendar: (mediaType: "all" | "movie" | "tv" = "all", days = 180, limit = 24) =>
    request<CalendarItem[]>(
      `/api/calendar?media_type=${mediaType}&days=${days}&limit=${limit}`,
    ),

  catalog: (kind: "movies" | "series" | "cartoons" | "anime", offset = 0, limit = 42) =>
    request<CatalogPage>(
      `/api/catalog/${kind}?offset=${offset}&limit=${limit}`,
    ),

  createSession: (body: {
    mode: "genre" | "similar";
    genres: number[];
    content_types: ContentType[];
    seed_tmdb_id?: number | null;
    quality_profile: string;
    filters: { released_only: boolean; include_watched: boolean; only_in_library: boolean };
  }) =>
    request<SessionOut>("/api/sessions", {
      method: "POST",
      body: JSON.stringify(body),
    }),

  generate: (id: string) =>
    request<CandidatesOut>(`/api/sessions/${id}/generate`, { method: "POST" }),

  candidates: (id: string) => request<CandidatesOut>(`/api/sessions/${id}/candidates`),

  session: (id: string) => request<SessionOut>(`/api/sessions/${id}`),

  select: (id: string, titleId: string) =>
    request<SessionOut>(`/api/sessions/${id}/select`, {
      method: "POST",
      body: JSON.stringify({ title_id: titleId }),
    }),

  more: (id: string) =>
    request<{ session_id: string; status: string; cards: Card[] }>(
      `/api/sessions/${id}/more`,
      { method: "POST" },
    ),

  createRequest: (
    titleId: string,
    sessionId?: string,
    quality: "720p" | "1080p" | "4k" = "1080p",
    upgrade = false,
  ) =>
    request<RequestOut>("/api/requests", {
      method: "POST",
      body: JSON.stringify({
        title_id: titleId,
        session_id: sessionId ?? null,
        quality,
        upgrade,
      }),
    }),

  request: (id: string) => request<RequestOut>(`/api/requests/${id}`),

  cancelRequest: (id: string) =>
    request<RequestOut>(`/api/requests/${id}/cancel`, { method: "POST" }),

  requestPlan: (mediaType: string) =>
    request<RequestPlan>(`/api/requests/plan?media_type=${mediaType === "tv" ? "tv" : "movie"}`),

  refreshLibrary: () =>
    request<{ ok: boolean }>("/api/library/refresh", { method: "POST" }),

  downloads: () => request<DownloadItem[]>("/api/downloads"),

  pendingDownloads: () => request<PendingDownload[]>("/api/downloads/pending"),

  stopDownload: (id: string) =>
    request<{ ok: boolean }>(`/api/downloads/${id}/stop`, { method: "POST" }),

  startDownload: (id: string) =>
    request<{ ok: boolean }>(`/api/downloads/${id}/start`, { method: "POST" }),

  requests: () => request<RequestOut[]>("/api/requests"),

  requestByTitle: (titleId: string) =>
    request<RequestOut[]>(`/api/requests?title_id=${encodeURIComponent(titleId)}`),

  history: () => request<HistoryItem[]>("/api/history"),

  library: (
    page = 1,
    limit = 24,
    q = "",
    sort: "added" | "title" | "year" = "added",
    kind: "all" | "movie" | "tv" | "cartoon" | "anime" = "all",
    year = 0,
  ) =>
    request<LibraryPage>(
      `/api/library/items?page=${page}&limit=${limit}&sort=${sort}&kind=${kind}&year=${year}` +
        `&q=${encodeURIComponent(q)}`,
    ),

  libraryRecent: (limit = 7) => request<Card[]>(`/api/library/recent?limit=${limit}`),

  playItem: (itemId: string) =>
    request<PlaybackPlan>(`/api/play/${encodeURIComponent(itemId)}`),

  settings: () => request<SettingsOut>("/api/settings"),

  prefetchTitle: (tmdbId: number, mediaType: "movie" | "tv") =>
    request<{ started: boolean }>(
      `/api/titles/${tmdbId}/prefetch?media_type=${mediaType}`,
      { method: "POST" },
    ),

  dbStats: () =>
    request<{
      queries: number;
      slow: number;
      slow_threshold_ms: number;
      locked: number;
      max_ms: number;
      last_slow_at: string | null;
      last_slow_sql: string | null;
      last_locked_at: string | null;
      file_bytes?: number | null;
      wal_bytes?: number | null;
    }>("/api/system/db"),

  uiSettings: () =>
    request<{ scale: UiScale; text_size: TextSize; design?: string }>(
      "/api/settings/ui",
    ),

  setUiDesign: (design: string) =>
    request<{ scale: UiScale; text_size: TextSize; design: string }>(
      "/api/settings/ui/design",
      { method: "PATCH", body: JSON.stringify({ design }) },
    ),

  setUiSettings: (body: { scale: UiScale; text_size: TextSize }) =>
    request<{ scale: UiScale; text_size: TextSize }>("/api/settings/ui", {
      method: "PATCH",
      body: JSON.stringify(body),
    }),

  indexers: () => request<IndexerAuth[]>("/api/settings/indexers"),

  notificationSettings: () =>
    request<NotificationSettings>("/api/settings/notifications"),

  updateNotificationSettings: (body: {
    token?: string;
    chat_ids?: string;
    my_chat_id?: string;
    enabled?: boolean;
  }) =>
    request<NotificationSettings>("/api/settings/notifications", {
      method: "PATCH",
      body: JSON.stringify(body),
    }),

  testNotifications: () =>
    request<{ ok: boolean; photo: boolean }>("/api/settings/notifications/test", {
      method: "POST",
    }),

  telegramChatId: () =>
    request<{ chat_id: string }>("/api/settings/notifications/chat-id"),

  seriesFollows: () => request<SeriesFollow[]>("/api/series/follows"),

  requestSeries: (
    tmdbId: number,
    body: {
      seasons: number[];
      episodes?: { season: number; episode: number }[];
      quality: string;
      follow: boolean;
      new_only?: boolean;
    },
  ) =>
    request<SeriesFollow>(`/api/series/${tmdbId}/request`, {
      method: "POST",
      body: JSON.stringify(body),
    }),

  setSeriesFollow: (tmdbId: number, follow: boolean) =>
    request<SeriesFollow>(`/api/series/${tmdbId}/follow`, {
      method: "POST",
      body: JSON.stringify({ follow }),
    }),

  seriesSeasons: (tmdbId: number) =>
    request<SeriesSeasons>(`/api/series/${tmdbId}/seasons`),

  seriesResume: (tmdbId: number) =>
    request<import("./types").SeriesResume>(`/api/series/${tmdbId}/resume`),

  setSeasonMonitor: (tmdbId: number, season: number, monitored: boolean) =>
    request<import("./types").SeriesSeasons>(
      `/api/series/${tmdbId}/seasons/${season}/monitor`,
      { method: "POST", body: JSON.stringify({ monitored }) },
    ),

  downloadEpisode: (
    tmdbId: number,
    season: number,
    episode: number,
    quality = "1080p",
  ) =>
    request<{ episode: { season: number; episode: number } }>(
      `/api/series/${tmdbId}/episodes/${season}/${episode}/download?quality=${quality}`,
      { method: "POST" },
    ),

  deleteSeriesSeason: (tmdbId: number, season: number) =>
    request<{ season: number; deleted_files: number }>(
      `/api/series/${tmdbId}/seasons/${season}/delete`,
      { method: "POST" },
    ),

  indexerWatch: (days = 7) =>
    request<import("./types").IndexerWatch>(`/api/settings/indexer-watch?days=${days}`),

  checkIndexer: () =>
    request<{ ok: boolean; message: string | null }>("/api/settings/indexer-watch/check", {
      method: "POST",
    }),

  setIndexerSchedule: (body: { enabled: boolean; start: number; end: number }) =>
    request<import("./types").IndexerWatch>("/api/settings/indexer-watch/schedule", {
      method: "POST",
      body: JSON.stringify(body),
    }),

  webAuth: () => request<import("./types").WebAuth>("/api/settings/web-auth"),

  setWebAuth: (body: { username?: string; password?: string }) =>
    request<import("./types").WebAuth>("/api/settings/web-auth", {
      method: "POST",
      body: JSON.stringify(body),
    }),

  jellyfinUsers: () => request<import("./types").JellyfinUsers>("/api/settings/jellyfin/users"),

  setJellyfinUser: (userId: string) =>
    request<import("./types").JellyfinUsers>("/api/settings/jellyfin/user", {
      method: "POST",
      body: JSON.stringify({ user_id: userId }),
    }),

  downloadSettings: () => request<DownloadSettings>("/api/settings/downloads"),

  updateDownloadSettings: (body: DownloadSettings) =>
    request<DownloadSettings>("/api/settings/downloads", {
      method: "PATCH",
      body: JSON.stringify(body),
    }),

  qualityProfiles: () => request<QualityProfiles>("/api/settings/quality-profiles"),

  downloadPlan: () => request<DownloadPlan>("/api/settings/downloads/plan"),

  applyDownloadPlan: () =>
    request<{ applied: Record<string, { id: number; name: string }> }>(
      "/api/settings/downloads/apply",
      { method: "POST" },
    ),

  iptvChannels: () => request<IptvChannel[]>("/api/iptv/channels"),

  iptvProbe: (url: string, force = false) =>
    request<{
      ok: boolean;
      quality: string | null;
      height: number | null;
      bitrate: number | null;
      format: string;
    }>(
      `/api/iptv/probe?url=${encodeURIComponent(url)}${force ? "&force=true" : ""}`,
    ),

  iptvGuide: (date?: string) =>
    request<IptvGuide>(`/api/iptv/guide${date ? `?date=${date}` : ""}`),

  iptvSettings: () => request<IptvSettings>("/api/iptv/settings"),

  iptvCheck: () => request<IptvCheckState>("/api/iptv/check"),

  startIptvCheck: () =>
    request<IptvCheckState>("/api/iptv/check", { method: "POST" }),

  updateIptvSettings: (body: {
    playlist_url?: string;
    epg_url?: string;
    catalog_enabled?: boolean;
  }) =>
    request<IptvSettings>("/api/iptv/settings", {
      method: "PATCH",
      body: JSON.stringify(body),
    }),

  releaseCheck: () =>
    request<ReleaseCheckState>("/api/settings/release-check"),

  serviceChecks: () => request<ServiceChecks>("/api/system/checks"),

  runServiceChecks: () =>
    request<ServiceChecks>("/api/system/checks/run", { method: "POST" }),

  startReleaseCheck: () =>
    request<ReleaseCheckState>("/api/settings/release-check", { method: "POST" }),

  updateReleaseSchedule: (time: string) =>
    request<ReleaseCheckState>("/api/settings/release-check", {
      method: "PATCH",
      body: JSON.stringify({ time }),
    }),

  updateIndexer: (
    indexerId: number,
    body: { username?: string; password?: string; enable?: boolean },
  ) =>
    request<IndexerAuth>(`/api/settings/indexers/${indexerId}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),

  updateService: (serviceId: string, body: { url?: string; api_key?: string }) =>
    request<{
      service: { id: string };
      services: SettingsOut["services"];
    }>(`/api/settings/services/${serviceId}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),

  // пути медиатеки грузятся отдельно: PATCH не должен ждать Jellyfin/arr
  settingsMedia: () => request<MediaSettings>("/api/settings/media"),
};
