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
  PersonOut,
  PersonFilmography,
  PersonExtras,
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
  PreviewSettingsState,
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
  detail: unknown;
  constructor(message: string, status: number, detail?: unknown) {
    super(message);
    this.status = status;
    this.detail = detail;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...basicAuthHeader(),
      ...(init?.headers || {}),
    },
  });
  if (!response.ok) {
    if (response.status === 401) {
      // Сохранённые в этой вкладке данные не подошли — не зацикливаемся.
      clearBasicAuth();
    }
    let detail: unknown = `HTTP ${response.status}`;
    try {
      const body = await response.json();
      detail = body.detail || detail;
    } catch {
      /* ignore */
    }
    if (typeof detail === "string") {
      throw new ApiError(detail, response.status, detail);
    }
    const message =
      detail && typeof detail === "object" && typeof (detail as { message?: unknown }).message === "string"
        ? (detail as { message: string }).message
        : JSON.stringify(detail);
    throw new ApiError(message, response.status, detail);
  }
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

const SETUP_TOKEN_KEY = "cinepick.setupToken";
const BASIC_AUTH_KEY = "cinepick.basicAuth";

export function getSetupToken(): string {
  try {
    return window.localStorage.getItem(SETUP_TOKEN_KEY) ?? "";
  } catch {
    return "";
  }
}

/** Basic-авторизация текущей вкладки: пароль из мастера не должен теряться. */
export function setBasicAuth(username: string, password: string): void {
  try {
    const raw = `${username}:${password}`;
    const bytes = new TextEncoder().encode(raw);
    let binary = "";
    for (const byte of bytes) binary += String.fromCharCode(byte);
    window.sessionStorage.setItem(BASIC_AUTH_KEY, window.btoa(binary));
  } catch {
    /* sessionStorage может быть недоступен */
  }
}

export function clearBasicAuth(): void {
  try {
    window.sessionStorage.removeItem(BASIC_AUTH_KEY);
  } catch {
    /* ignore */
  }
}

function basicAuthHeader(): Record<string, string> {
  try {
    const token = window.sessionStorage.getItem(BASIC_AUTH_KEY);
    return token ? { Authorization: `Basic ${token}` } : {};
  } catch {
    return {};
  }
}

export function setSetupToken(token: string): void {
  try {
    if (token) window.localStorage.setItem(SETUP_TOKEN_KEY, token);
    else window.localStorage.removeItem(SETUP_TOKEN_KEY);
  } catch {
    /* localStorage может быть недоступен */
  }
}

function setupHeaders(): Record<string, string> {
  const token = getSetupToken();
  return token ? { "X-Setup-Token": token } : {};
}

export const api = {
  config: () => request<Config>("/api/config"),

  setupStatus: () =>
    request<import("./types").SetupStatus>("/api/setup/status"),

  setupState: () =>
    request<import("./types").SetupState>("/api/setup/state", {
      headers: setupHeaders(),
    }),

  setupService: (
    serviceId: string,
    body: {
      url?: string;
      api_key?: string;
      web_username?: string;
      web_password?: string;
    },
  ) =>
    request<import("./types").SetupState>(`/api/setup/services/${serviceId}`, {
      method: "PATCH",
      body: JSON.stringify(body),
      headers: setupHeaders(),
    }),

  setupProgress: (step: string) =>
    request<import("./types").SetupState>("/api/setup/progress", {
      method: "POST",
      body: JSON.stringify({ step }),
      headers: setupHeaders(),
    }),

  setupJellyfinProvision: (body: {
    url: string;
    username: string;
    password: string;
  }) =>
    request<import("./types").JellyfinUsers>("/api/setup/jellyfin/provision", {
      method: "POST",
      body: JSON.stringify(body),
      headers: setupHeaders(),
    }),

  setupJellyfinUsers: () =>
    request<import("./types").JellyfinUsers>("/api/setup/jellyfin/users", {
      headers: setupHeaders(),
    }),

  setupJellyfinUser: (userId: string) =>
    request<import("./types").JellyfinUsers>("/api/setup/jellyfin/user", {
      method: "POST",
      body: JSON.stringify({ user_id: userId }),
      headers: setupHeaders(),
    }),

  setupWebAuth: (body: { username?: string; password?: string }) =>
    request<import("./types").SetupState>("/api/setup/web-auth", {
      method: "POST",
      body: JSON.stringify(body),
      headers: setupHeaders(),
    }),

  setupArrAdmin: (body: { username: string; password: string }) =>
    request<import("./types").ArrAdminResult>("/api/setup/arr-admin", {
      method: "POST",
      body: JSON.stringify(body),
      headers: setupHeaders(),
    }),

  setupWire: () =>
    request<import("./types").SetupReport>("/api/setup/wire", {
      method: "POST",
      headers: setupHeaders(),
    }),

  setupCheck: (serviceId: string) =>
    request<import("./types").SetupCheckResult>(
      `/api/setup/check/${serviceId}`,
      {
        method: "POST",
        headers: setupHeaders(),
      },
    ),

  setupConnectivity: (force = false) =>
    request<import("./types").ConnectivityResult>(
      `/api/setup/connectivity${force ? "?force=true" : ""}`,
      { headers: setupHeaders() },
    ),

  systemConnectivity: (force = false) =>
    request<import("./types").ConnectivityResult>(
      `/api/system/connectivity${force ? "?force=true" : ""}`,
    ),

  setupLogs: async (): Promise<Blob> => {
    const response = await fetch("/api/setup/logs", {
      headers: setupHeaders(),
    });
    if (!response.ok) {
      let detail = `HTTP ${response.status}`;
      try {
        const body = await response.json();
        detail = body.detail || detail;
      } catch {
        /* ignore */
      }
      throw new ApiError(
        typeof detail === "string" ? detail : JSON.stringify(detail),
        response.status,
      );
    }
    return response.blob();
  },

  setupQbittorrentState: () =>
    request<import("./types").QbittorrentSetupState>("/api/setup/qbittorrent", {
      headers: setupHeaders(),
    }),

  setupQbittorrent: (body: {
    url?: string;
    username?: string;
    password?: string;
    download_limit?: number;
    upload_limit?: number;
  }) =>
    request<import("./types").QbittorrentSetupState>("/api/setup/qbittorrent", {
      method: "POST",
      body: JSON.stringify(body),
      headers: setupHeaders(),
    }),

  completeSetup: () =>
    request<import("./types").SetupState>("/api/setup/complete", {
      method: "POST",
      headers: setupHeaders(),
    }),

  search: (
    q: string,
    scope: "all" | "library",
    signal?: AbortSignal,
    limit = 20,
    page = 1,
    enrich = false,
  ) =>
    request<SearchResponse>(
      `/api/search?q=${encodeURIComponent(q)}&scope=${scope}&limit=${limit}&page=${page}${
        enrich ? "&enrich=1" : ""
      }`,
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

  downloadRelease: (
    tmdbId: number,
    mediaType: "movie" | "tv",
    body: { title: string; indexer?: string | null },
  ) =>
    request<{ ok: boolean; direct: boolean; release: string }>(
      `/api/titles/${tmdbId}/release/download?media_type=${mediaType}`,
      { method: "POST", body: JSON.stringify(body) },
    ),

  season: (tmdbId: number, seasonNumber: number, fresh = false) =>
    request<EpisodeOut[]>(
      `/api/titles/${tmdbId}/season/${seasonNumber}${fresh ? "?fresh=1" : ""}`,
    ),

  // Страница персоны грузится тремя частями: шапка → карточки → Wikidata.
  personHead: (personId: number) =>
    request<PersonOut>(`/api/people/${personId}/head`),

  personFilmography: (personId: number, page = 1, limit = 42) =>
    request<PersonFilmography>(
      `/api/people/${personId}/filmography?page=${page}&limit=${limit}`,
    ),

  personExtras: (personId: number) =>
    request<PersonExtras>(`/api/people/${personId}/extras`),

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
    request<RequestOut | null>(`/api/requests/${id}/cancel`, { method: "POST" }),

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

  history: (offset = 0, limit = 30) =>
    request<import("./types").WatchHistoryPage>(
      `/api/history?offset=${offset}&limit=${limit}`,
    ),

  saveRating: (
    tmdbId: number,
    mediaType: "movie" | "tv",
    season: number,
    value: number | null,
  ) =>
    request<{ ok: boolean }>("/api/watch/rating", {
      method: "PUT",
      body: JSON.stringify({
        tmdb_id: tmdbId,
        media_type: mediaType,
        season,
        value,
      }),
    }),

  watchPrompts: (tmdbId: number, mediaType: "movie" | "tv") =>
    request<import("./types").RatingPrompt[]>(
      `/api/watch/prompts?tmdb_id=${tmdbId}&media_type=${mediaType}`,
    ),

  dismissWatchPrompt: (
    tmdbId: number,
    mediaType: "movie" | "tv",
    season: number,
    forever: boolean,
  ) =>
    request<{ ok: boolean }>("/api/watch/prompts/dismiss", {
      method: "POST",
      body: JSON.stringify({
        tmdb_id: tmdbId,
        media_type: mediaType,
        season,
        forever,
      }),
    }),

  forYou: (limit = 20) =>
    request<import("./types").Card[]>(`/api/watch/for-you?limit=${limit}`),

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

  indexerSchema: () =>
    request<import("./types").IndexerSchemaSummary[]>("/api/settings/indexers/schema"),

  indexerSchemaDetail: (schemaId: number) =>
    request<import("./types").IndexerSchemaDetail>(
      `/api/settings/indexers/schema/${schemaId}`,
    ),

  indexerDiagnostics: (days = 14) =>
    request<{ events: import("./types").IndexerDiagnosticEvent[] }>(
      `/api/settings/indexers/diagnostics?days=${days}`,
    ),

  resolveIndexerDiagnostic: (eventId: string) =>
    request<{ ok: boolean }>(
      `/api/settings/indexers/diagnostics/${eventId}/resolve`,
      { method: "PATCH" },
    ),

  titleDiagnostics: (
    tmdbId: number,
    mediaType: "movie" | "tv" = "movie",
  ) =>
    request<{ events: import("./types").IndexerDiagnosticEvent[] }>(
      `/api/titles/${tmdbId}/diagnostics?media_type=${mediaType}`,
    ),

  indexerStatus: () =>
    request<import("./types").IndexerStatus>("/api/settings/indexers/status"),

  indexersAll: () =>
    request<import("./types").InstalledIndexer[]>("/api/settings/indexers/all"),

  indexerEdit: (indexerId: number) =>
    request<import("./types").IndexerEdit>(
      `/api/settings/indexers/${indexerId}/edit`,
    ),

  indexerTest: (
    schemaId: number,
    body: { name?: string; fields: Record<string, unknown> },
  ) =>
    request<{ ok: boolean; message: string }>(
      `/api/settings/indexers/schema/${schemaId}/test`,
      { method: "POST", body: JSON.stringify(body) },
    ),

  indexerTestExisting: (
    indexerId: number,
    body: { name?: string; fields: Record<string, unknown> },
  ) =>
    request<{ ok: boolean; message: string }>(
      `/api/settings/indexers/${indexerId}/test`,
      { method: "POST", body: JSON.stringify(body) },
    ),

  createProwlarrIndexer: (body: {
    schema_id: number;
    name: string;
    fields: Record<string, unknown>;
    proxy: import("./types").IndexerProxy | null;
  }) =>
    request<{ indexer: unknown; items: import("./types").InstalledIndexer[] }>(
      "/api/settings/indexers",
      { method: "POST", body: JSON.stringify(body) },
    ),

  updateProwlarrIndexer: (
    indexerId: number,
    body: {
      name?: string;
      fields: Record<string, unknown>;
      enable?: boolean;
      proxy: import("./types").IndexerProxy | null;
    },
  ) =>
    request<{ indexer: unknown; items: import("./types").InstalledIndexer[] }>(
      `/api/settings/indexers/${indexerId}`,
      { method: "PUT", body: JSON.stringify(body) },
    ),

  deleteProwlarrIndexer: (indexerId: number) =>
    request<{ items: import("./types").InstalledIndexer[] }>(
      `/api/settings/indexers/${indexerId}`,
      { method: "DELETE" },
    ),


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
      tvdb_id?: number;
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

  setSeriesQuality: (tmdbId: number, quality: string) =>
    request<SeriesFollow>(`/api/series/${tmdbId}/quality`, {
      method: "POST",
      body: JSON.stringify({ quality }),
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

  qbittorrentSettings: () =>
    request<import("./types").QbittorrentSetupState>("/api/settings/qbittorrent"),

  updateQbittorrentSettings: (body: {
    url?: string;
    username?: string;
    password?: string;
    download_limit?: number;
    upload_limit?: number;
  }) =>
    request<import("./types").QbittorrentSetupState>("/api/settings/qbittorrent", {
      method: "PATCH",
      body: JSON.stringify(body),
    }),

  previewSettings: () =>
    request<PreviewSettingsState>("/api/settings/previews"),

  updatePreviewSettings: (body: {
    enabled: boolean;
    max_total_gb: number;
    build_time: string;
  }) =>
    request<PreviewSettingsState>("/api/settings/previews", {
      method: "PATCH",
      body: JSON.stringify(body),
    }),

  clearPreviews: () =>
    request<PreviewSettingsState>("/api/settings/previews/clear", {
      method: "POST",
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
    request<{
      applied: Record<string, { id: number; name: string }>;
      failed?: Record<string, string>;
    }>("/api/settings/downloads/apply", { method: "POST" }),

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

  updateService: (
    serviceId: string,
    body: {
      url?: string;
      api_key?: string;
      web_username?: string;
      web_password?: string;
    },
  ) =>
    request<{
      service: { id: string };
      services: SettingsOut["services"];
    }>(`/api/settings/services/${serviceId}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),

  startPairing: () =>
    request<import("./types").PairingCodeOut>("/api/pair/start", {
      method: "POST",
    }),

  startJellyfinQuickConnect: () =>
    request<import("./types").QuickConnectStart>("/api/pair/jellyfin/start", {
      method: "POST",
    }),

  pollJellyfinQuickConnect: (secret: string) =>
    request<import("./types").QuickConnectPoll>(
      `/api/pair/jellyfin/poll?secret=${encodeURIComponent(secret)}`,
    ),

  jellyfinLinkStatus: () =>
    request<import("./types").JellyfinLinkStatus>("/api/pair/jellyfin/status"),

  approveJellyfinQuickConnect: (code: string) =>
    request<import("./types").QuickConnectApprove>("/api/pair/jellyfin/approve", {
      method: "POST",
      body: JSON.stringify({ code }),
    }),

  pairedDevices: () =>
    request<import("./types").PairedDevice[]>("/api/pair/devices"),

  revokeDevice: (deviceId: string) =>
    request<{ ok: boolean }>(`/api/pair/devices/${deviceId}`, {
      method: "DELETE",
    }),

  applyArrAuth: (body: { username: string; password: string }) =>
    request<import("./types").ArrAuthResult>("/api/settings/arr-auth", {
      method: "POST",
      body: JSON.stringify(body),
    }),

  autoWebhooks: (baseUrl?: string) =>
    request<{
      results: {
        service: string;
        ok: boolean;
        action?: string;
        message?: string;
      }[];
    }>("/api/settings/webhooks/auto", {
      method: "POST",
      body: JSON.stringify({ base_url: baseUrl || null }),
    }),

  serviceWebPassword: (serviceId: string) =>
    request<{ password: string }>(
      `/api/settings/services/${serviceId}/web-password`,
    ),

  // пути медиатеки грузятся отдельно: PATCH не должен ждать Jellyfin/arr
  settingsMedia: () => request<MediaSettings>("/api/settings/media"),
};
