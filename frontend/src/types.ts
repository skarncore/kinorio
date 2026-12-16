export type ContentType = "movies" | "series" | "cartoons" | "anime";

export type Status =
  | "in_library"
  | "imported"
  | "failed"
  | "library_low_quality"
  | "requestable"
  | "requested"
  | "downloading"
  | "upcoming"
  | "no_release"
  | "quality_unknown";

export type Action =
  | "play"
  | "request"
  | "request_upgrade"
  | "watch_status"
  | "remind"
  | "none";

export interface TrailerCandidate {
  youtube_key: string;
  type: string;
  language: string | null;
  official: boolean;
}

export interface AudioTrack {
  language: string | null;
  title: string | null;
  codec: string | null;
  channels: number | null;
}

export interface Card {
  title_id: string;
  tmdb_id: number;
  title: string;
  original_title: string | null;
  media_type: string;
  year: number | null;
  poster_url: string | null;
  poster_url_small?: string | null;
  overview: string | null;
  reason: string;
  in_library: boolean;
  library_quality: string | null;
  audio_tracks: AudioTrack[];
  quality_matches_profile: boolean | null;
  release_status: string;
  request_state: string | null;
  status: Status;
  action: Action;
  warning: string | null;
  source: string;
  jellyfin_url: string | null;
  jellyfin_item_id: string | null;
  preview_url?: string | null;
  score: number | null;
  rating: number | null;
  watched?: boolean;
  genre_names?: string[];
  audio_verified?: boolean | null;
  source_found?: boolean;
  release_state?: string | null;
  trailer_candidates: TrailerCandidate[];
}

export interface PlaybackPlan {
  item_id: string;
  title: string;
  url: string;
  mime: string | null;
  position_ms: number;
  duration_ms: number | null;
  played: boolean;
  fallback_url: string | null;
}

export interface EpisodeOut {
  number: number;
  name: string | null;
  air_date: string | null;
  overview: string | null;
  in_library: boolean;
  watched: boolean;
  progress: number | null;
  item_id: string | null;
  jellyfin_url: string | null;
}

export interface SeasonOut {
  number: number;
  name: string | null;
  episodes: number | null;
  air_date: string | null;
}

export interface ReleaseCheck {
  state: string;
  title: string | null;
  resolution: string | null;
  hdr: boolean;
  audio_language: string | null;
  source: string | null;
  indexer: string | null;
  seeders: number | null;
  size_bytes: number | null;
  size_human: string | null;
  eta_seconds: number | null;
  eta_human: string | null;
  speed_limit_mbps: number | null;
  codec: string | null;
  bit_depth: number | null;
  audio_codec: string | null;
  audio_channels: string | null;
  audio_kind: string | null;
  studio: string | null;
  subtitles: string | null;
  edition: string[];
  cam: boolean;
  release_group: string | null;
  releases: ReleaseOption[];
  checked_at?: number;
}

export interface ReleaseOption {
  title: string | null;
  indexer: string | null;
  seeders: number | null;
  size_human: string | null;
  eta_human: string | null;
  resolution: string | null;
  hdr: boolean;
  codec: string | null;
  bit_depth: number | null;
  audio_codec: string | null;
  audio_channels: string | null;
  audio_kind: string | null;
  studio: string | null;
  subtitles: string | null;
  edition: string[];
  cam: boolean;
  source: string | null;
  audio_language: string | null;
}

export interface TitleDetail extends Card {
  partial?: boolean;
  runtime: number | null;
  genres: Genre[];
  cast: CastMember[];
  directors: PersonOut[];
  producers: PersonOut[];
  collection: CollectionOut | null;
  universe: UniverseOut | null;
  recommendations: Card[];
  release?: ReleaseCheck | null;
  availability?: string | null;
  seasons?: number | null;
  episodes?: number | null;
  last_air_date?: string | null;
  next_air_date?: string | null;
  next_episode_label?: string | null;
  tv_status?: string | null;
  seasons_detail?: SeasonOut[];
}

export interface PersonRelation {
  name: string;
  role: string;
  tmdb_id: number | null;
  wikidata_id: string | null;
  start: string | null;
  end: string | null;
  photo_url: string | null;
}

export interface PersonAward {
  name: string;
  year: string | null;
  work: string | null;
  work_tmdb_id: number | null;
}

export interface PersonOut {
  id: number;
  name: string;
  profile_url: string | null;
  biography: string;
  biography_url: string | null;
  birthday: string | null;
  deathday: string | null;
  place_of_birth: string | null;
  also_known_as: string[];
  imdb_id: string | null;
  known_for_department: string | null;
  homepage: string | null;
  gender: number | null;
  external_ids: Record<string, string>;
  images: string[];
  relations: PersonRelation[];
  awards: PersonAward[];
}

/** Второй этап страницы персоны: карточки фильмографии. */
export interface PersonFilmography {
  items: Card[];
  known_for: Card[];
  page: number;
  limit: number;
  total: number;
  has_more: boolean;
}

/** Третий этап: Wikidata/Wikipedia, приходит после шапки. */
export interface PersonExtras {
  biography: string;
  biography_url: string | null;
  relations: PersonRelation[];
  awards: PersonAward[];
}

export interface CastMember {
  id: number | null;
  name: string;
  character: string | null;
  profile_url: string | null;
}

export interface CollectionOut {
  id: number;
  name: string;
  parts: Card[];
}

export interface UniverseOut {
  id: number;
  name: string;
  parts: Card[];
}

export interface LibraryPage {
  items: Card[];
  page: number;
  limit: number;
  total: number;
  has_more: boolean;
  years?: number[];
}

export interface ServiceSettings {
  id: string;
  name: string;
  url: string;
  key_set: boolean;
  key_masked: string;
  configured: boolean;
  web_username: string;
  web_password_set: boolean;
  web_password_masked: string;
  web_auth_enabled: boolean;
}

export interface MediaSettings {
  jellyfin: { name: string; path: string; type: string | null }[];
  radarr_roots: string[];
  sonarr_roots: string[];
  downloads: string | null;
}

export interface IndexerAuth {
  id: number;
  name: string;
  enable: boolean;
  privacy: string | null;
  needs_auth: boolean;
  username: string;
  password_set: boolean;
}

export interface IptvProgram {
  title: string;
  desc: string | null;
  category: string | null;
  source: string | null;
  source_type: "official" | "xmltv";
  is_official: boolean;
  start: string;
  stop: string;
}

export interface NotificationSettings {
  enabled: boolean;
  admin_chat_ids: string;
  my_chat_id: string;
  token_set: boolean;
  token_masked: string;
}

export interface TvdbCandidate {
  tvdb_id: number;
  title: string;
  year: number | null;
  tmdb_id: number | null;
}

export interface TvdbConfirmationDetail {
  code: "tvdb_confirmation_required";
  message: string;
  candidates: TvdbCandidate[];
}

export interface SeriesFollow {
  tmdb_id: number;
  title: string;
  year: number | null;
  quality: string;
  library_quality?: string | null;
  upgrade?: boolean;
  follow: boolean;
  sonarr_id: number | null;
  seasons: { season: number; state: string }[];
}

export interface SeriesSeasonState {
  season: number;
  state: string;
  episodes: number;
  selected_episodes?: number[];
  with_file: number;
  monitored: boolean;
  size_bytes: number;
}

export interface SeriesResume {
  season: number | null;
  episode: number | null;
  progress: number | null;
}

export interface SeriesSeasons {
  tmdb_id: number;
  follow: boolean;
  quality: string;
  library_quality?: string | null;
  upgrade?: boolean;
  seasons: SeriesSeasonState[];
  totals: { episodes: number; with_file: number; size_bytes: number };
  queue: {
    count: number;
    size: number;
    sizeleft: number;
    speed: number | null;
    eta_seconds: number | null;
    progress: number;
  };
  state: string;
}

export interface DownloadProfile {
  quality: "720p" | "1080p" | "4k";
  sources: string[];
  codecs: string[];
  channels: "2.0" | "5.1" | "7.1";
  channels_only: boolean;
  lossless: boolean;
  lossless_only: boolean;
}

export interface IndexerWatch {
  indexer: string;
  label: string;
  enabled: boolean | null;
  last: { checked_at: string; ok: boolean; message: string | null } | null;
  uptime_24h: number | null;
  uptime_period: number | null;
  checks_period: number;
  days: { date: string; hours: [number, number][] }[];
  schedule: { enabled: boolean; start: number; end: number };
}

export interface WebAuth {
  enabled: boolean;
  username: string;
  password_set: boolean;
  password_masked: string;
}

export interface JellyfinUsers {
  users: { id: string; name: string; is_admin: boolean }[];
  selected: string;
}

export interface DownloadSettings {
  movie: DownloadProfile;
  series: DownloadProfile;
  profiles: Record<string, number>;
  ru_studios: string[];
  ru_studio_options: { id: string; label: string }[];
  ru_types: string[];
  ru_type_options: { id: string; label: string }[];
  ru_priority_studios: string[];
  ru_priority_score: number;
  ru_dub_score: number;
  ru_mvo_score: number;
  ru_dvo_score: number;
  ru_avo_score: number;
  exclude_3d: boolean;
}

export interface DownloadPlanItem {
  service: string;
  name: string;
  allowed: string[];
  cutoff: number | null;
  min_format_score: number;
  channels: "2.0" | "5.1" | "7.1";
  channels_only: boolean;
  lossless: boolean;
  lossless_only: boolean;
  create_channels: boolean;
  create_lossless: boolean;
}

export type DownloadPlan = Record<string, DownloadPlanItem>;

export interface QualityProfileOption {
  id: number;
  name: string;
}

export interface QualityProfiles {
  radarr: QualityProfileOption[];
  sonarr: QualityProfileOption[];
}

export interface IptvProbe {
  ok: boolean;
  quality: string | null;
  height: number | null;
  bitrate: number | null;
  format: string;
}

export type IptvPermission =
  | "official_public"
  | "official_web_player"
  | "licensed_partner"
  | "public_catalog"
  | "user_playlist"
  | "subscription"
  | "drm"
  | "unverified"
  | "unavailable";

export interface IptvStream {
  stream_id: string;
  url: string;
  stream_type: "hls" | "dash";
  source_name: string;
  source_type: "official" | "cdn" | "provider" | "free-tv" | "catalog";
  is_official: boolean;
  permission: IptvPermission;
  source_page: string | null;
  reserve: boolean;
  priority: number;
  resolution: string | null;
  height: number | null;
  bitrate: number | null;
  availability: "online" | "offline" | "unknown";
  last_checked: string | null;
}

export interface IptvChannel {
  id: string;
  name: string;
  group: string | null;
  logo: string | null;
  url: string;
  source: "provider" | "catalog" | "free-tv";
  source_name: string;
  is_official: boolean;
  permission: IptvPermission;
  source_page: string | null;
  availability: "online" | "offline" | "unknown";
  last_checked: string | null;
  streams: IptvStream[];
  quality: string | null;
  bitrate: number | null;
  format: "hls" | "dash";
  tvg_id: string | null;
  now: IptvProgram | null;
  next: IptvProgram | null;
}

export interface IptvGuideChannel {
  id: string;
  name: string;
  group: string | null;
  logo: string | null;
  url: string;
  source: "provider" | "catalog";
  programs: IptvProgram[];
}

export interface IptvGuideSource {
  name: string;
  type: "official" | "xmltv";
  is_official: boolean;
  url: string;
  tvg_id: string | null;
}

export interface IptvGuide {
  date: string;
  timezone: string;
  sources: IptvGuideSource[];
  channels: IptvGuideChannel[];
}

export interface IptvSettings {
  playlist_url: string;
  epg_url: string;
  catalog_enabled: boolean;
  configured: boolean;
  timezone: string;
}

export interface IptvCheckState {
  running: boolean;
  started_at: string | null;
  finished_at: string | null;
  total: number;
  done: number;
  ok: number;
  failed: number;
  current: string | null;
}

export interface PreviewSettingsState {
  enabled: boolean;
  max_total_gb: number;
  build_time: string;
  used_bytes: number;
  clips: number;
}

export interface ReleaseCheckState {
  running: boolean;
  started_at: string | null;
  finished_at: string | null;
  total: number;
  done: number;
  checked: number;
  current: string | null;
  schedule_time: string;
  timezone: string;
}

export interface SettingsOut {
  services: ServiceSettings[];
  media: MediaSettings;
}

export interface SetupStatus {
  complete: boolean;
  configured: boolean;
  mock_mode: boolean;
}

export interface SetupState {
  complete: boolean;
  configured: boolean;
  mock_mode: boolean;
  last_step: string | null;
  services: ServiceSettings[];
}

export interface SetupReportItem {
  id: string;
  title: string;
  service?: string;
  status: "ok" | "skipped" | "error";
  message: string | null;
}

export interface SetupReport {
  ok: boolean;
  items: SetupReportItem[];
}

export interface ArrAdminResult {
  state: SetupState;
  items: SetupReportItem[];
  saved: boolean;
}

export interface ArrAuthResult {
  items: SetupReportItem[];
  saved: boolean;
  services: ServiceSettings[];
}

export interface QbittorrentSetupState {
  url: string;
  username: string;
  password_set: boolean;
  download: number;
  upload: number;
  reachable: boolean;
  message: string | null;
}

export interface SearchResponse {
  query: string;
  scope: string;
  results: Card[];
  degraded: boolean;
  warning: string | null;
  page: number;
  total_pages: number;
  total_results: number;
  has_more: boolean;
}

export interface Genre {
  id: number;
  name: string;
}

export interface QualityProfile {
  id: string;
  label: string;
}

export interface Config {
  app_name: string;
  mock_mode: boolean;
  genres: Genre[];
  quality_profiles: QualityProfile[];
  feature_flags: Record<string, boolean>;
  score_weights: Record<string, number>;
  preflight_budget: number;
  default_user: string;
}

export interface CalendarItem {
  tmdb_id: number;
  media_type: "movie" | "tv";
  title: string;
  year: number | null;
  poster_url: string | null;
  overview: string | null;
  release_date: string;
  rating: number | null;
  vote_count: number;
  can_request: boolean;
}

export interface CatalogItem {
  tmdb_id: number;
  media_type: "movie" | "tv";
  title: string;
  original_title?: string | null;
  year: number | null;
  poster_url: string | null;
  overview?: string | null;
  release_date?: string | null;
  rating: number | null;
  vote_count: number;
  genres?: string[];
}

export interface CatalogPage {
  items: CatalogItem[];
  total: number;
  offset: number;
  has_more: boolean;
}

export interface SessionFilters {
  released_only: boolean;
  include_watched: boolean;
  only_in_library: boolean;
}

export interface SessionOut {
  id: string;
  mode: "genre" | "similar";
  genres: number[];
  content_types: ContentType[];
  seed_tmdb_id: number | null;
  seed_title: string | null;
  quality_profile: string;
  filters: SessionFilters;
  status: string;
  selected_title_id: string | null;
  error: string | null;
  created_at: string;
}

export interface CandidatesOut {
  session_id: string;
  status: string;
  cards: Card[];
  warning: string | null;
}

export interface DownloadItem {
  id: string;
  title: string;
  media_type: string;
  tmdb_id: number | null;
  progress: number;
  size: number;
  sizeleft: number;
  size_human: string;
  left_human: string;
  done_human: string;
  paused: boolean;
  state: string | null;
  source: string | null;
  client: string | null;
  speed: number | null;
  speed_human: string | null;
  eta_seconds: number | null;
  eta_human: string | null;
  status: string;
  completed_at?: string | null;
  season?: number | null;
  series_id?: number;
  episodes?: {
    season: number;
    episode: number;
    id: number;
    size_human?: string;
    progress?: number;
    done_human?: string;
    status?: string;
    source?: string | null;
    client?: string | null;
    speed_human?: string | null;
    eta_human?: string | null;
    paused?: boolean;
    completed_at?: string | null;
  }[];
}

export interface QualityOption {
  id: string;
  label: string;
  profile: string;
}

export interface RequestPlan {
  target: string;
  quality: string;
  indexers: string[];
  audio: string | null;
  qualities: QualityOption[];
}

export interface PendingDownload {
  id: string;
  title: string;
  media_type: "movie" | "tv";
  tmdb_id: number | null;
  target: string;
  since: string;
  waiting_release: boolean;
  digital_release: string | null;
  in_cinemas: string | null;
}

export interface RequestOut {
  id: string;
  title_id: string;
  title: string | null;
  target: string;
  external_id: string | null;
  status: string;
  quality?: string | null;
  progress: number;
  download?: DownloadItem | null;
  waiting_release?: boolean;
  digital_release?: string | null;
  in_cinemas?: string | null;
  created_at: string;
  updated_at: string;
}

export interface HistoryItem {
  id: string;
  created_at: string;
  mode: string;
  quality_profile: string;
  status: string;
  selected: Card | null;
  cards: Card[];
}

export interface ServiceCheck {
  ok: boolean | null;
  message?: string;
  latency_ms?: number;
  download_limit?: number;
  upload_limit?: number;
  series_id?: number;
  episode?: string;
}

export interface ServiceChecks {
  checked_at?: string;
  qbittorrent?: ServiceCheck;
  sonarr_episode?: ServiceCheck;
}

export interface ConnectivityHost {
  id: string;
  name: string;
  host: string;
  url: string;
  role: "baseline" | "required" | "companion" | "optional";
  ips: string[];
  ok: boolean;
  status: number | null;
  latency_ms: number;
  message: string | null;
}

export interface ConnectivityResult {
  checked_at: string;
  hosts: ConnectivityHost[];
}

export interface SetupCheckResult {
  ok: boolean;
  message: string;
  kind: string;
  status: number | null;
  hint: string | null;
}

export interface IndexerSchemaSummary {
  id: number;
  name: string;
  definition_name: string;
  description: string;
  language: string;
  privacy: string;
  protocol: string;
  supports_search: boolean;
  implementation: string;
}

export interface IndexerFieldOption {
  value: unknown;
  name: string;
}

export interface IndexerField {
  name: string;
  label: string | null;
  help_text: string | null;
  type: string;
  value: unknown;
  advanced: boolean;
  privacy: string | null;
  unit: string | null;
  is_float: boolean;
  select_options: IndexerFieldOption[];
  text: string | null;
  has_value?: boolean;
}

export interface IndexerSchemaDetail {
  id: number;
  name: string;
  definition_name: string;
  description: string;
  language: string;
  privacy: string;
  info_link: string | null;
  fields: IndexerField[];
}

export interface IndexerEdit {
  id: number;
  name: string;
  definition_name: string;
  description: string;
  privacy: string;
  language: string;
  enable: boolean;
  priority: number;
  info_link: string | null;
  fields: IndexerField[];
}

export interface IndexerProxy {
  enabled?: boolean;
  slug: string;
  media: string;
  profile: string;
  channel_title: string;
  priority: number;
  watch: boolean;
}

export interface InstalledIndexer {
  id: number;
  name: string;
  enable: boolean;
  privacy: string;
  protocol: string;
  implementation: string;
  supports_search: boolean;
  auth_fields: string[];
  proxy: IndexerProxy[];
  is_proxy: boolean;
  base_url: string;
  torznab_slug?: string | null;
  source_indexer_id?: number | null;
}

export interface IndexerIssue {
  id: number;
  name: string;
  reason: string;
  detail: string;
  disabled_till: string;
  escalation_level: number;
}

export interface IndexerStatus {
  disabled: IndexerIssue[];
  health: { source: string | null; type: string | null; message: string | null }[];
}


export interface PairingCodeOut {
  code: string;
  expires_at: string;
}

export interface PairedDevice {
  id: string;
  name: string;
  username: string;
  created_at: string;
  last_seen_at: string | null;
  revoked: boolean;
}


export interface QuickConnectStart {
  code: string;
  secret: string;
}

export interface QuickConnectPoll {
  status: "pending" | "ok";
  user_id: string | null;
  user_name: string | null;
}


export interface JellyfinLinkStatus {
  linked: boolean;
  user_name: string | null;
}


export interface QuickConnectApprove {
  ok: boolean;
}


export interface DiagnosticSetting {
  where: string;
  name: string;
  value: string;
}

export interface DiagnosticRecommendation {
  title: string;
  why: string;
  actions: string[];
  settings: DiagnosticSetting[];
}

export interface IndexerDiagnosticEvent {
  id: string;
  tmdb_id: number;
  media_type: string;
  title_name: string;
  stage: "search" | "download" | "import";
  reason_code: string;
  message: string | null;
  indexer: string | null;
  occurrences: number;
  first_seen_at: string;
  last_seen_at: string;
  resolved: boolean;
  recommendation: DiagnosticRecommendation;
}


export interface WatchHistoryItem {
  tmdb_id: number;
  media_type: string;
  season: number;
  title: string;
  year: number | null;
  poster_url: string | null;
  poster_url_small: string | null;
  watched: boolean;
  progress: number;
  watched_at: string | null;
  last_played_at: string | null;
  last_activity_at: string | null;
  updated_at: string;
  play_count: number;
  rating: number | null;
  episodes_total: number | null;
  episodes_watched: number | null;
  last_position_seconds: number | null;
  duration_seconds: number | null;
}

export interface WatchHistoryPage {
  items: WatchHistoryItem[];
  total: number;
  offset: number;
  limit: number;
  has_more: boolean;
}

export interface RatingPrompt {
  tmdb_id: number;
  media_type: string;
  season: number;
  title: string;
  year: number | null;
  poster_url: string | null;
  watched_at: string | null;
}
