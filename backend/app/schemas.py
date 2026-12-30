from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

Status = Literal[
    "in_library",
    "imported",
    "failed",
    "library_low_quality",
    "requestable",
    "requested",
    "downloading",
    "upcoming",
    "no_release",
    "quality_unknown",
]
Action = Literal["play", "request", "request_upgrade", "watch_status", "remind", "none"]
QualityProfile = Literal["1080p_ru", "4k_hdr_ru", "original_subs", "any"]
SessionMode = Literal["genre", "similar"]
ContentType = Literal["movies", "series", "cartoons", "anime"]


class Genre(BaseModel):
    id: int
    name: str


class TrailerCandidate(BaseModel):
    youtube_key: str
    type: str
    language: str | None = None
    official: bool = True


class AudioTrack(BaseModel):
    language: str | None = None
    title: str | None = None
    codec: str | None = None
    channels: int | None = None


class Card(BaseModel):
    title_id: str
    tmdb_id: int
    title: str
    original_title: str | None = None
    media_type: str = "movie"
    year: int | None = None
    poster_url: str | None = None
    poster_url_small: str | None = None
    overview: str | None = None
    reason: str = ""
    in_library: bool = False
    library_quality: str | None = None
    audio_tracks: list[AudioTrack] = Field(default_factory=list)
    quality_matches_profile: bool | None = None
    release_status: str = "unknown"
    request_state: str | None = None
    status: Status = "no_release"
    action: Action = "none"
    warning: str | None = None
    source: str = "tmdb"
    jellyfin_url: str | None = None
    jellyfin_item_id: str | None = None
    preview_url: str | None = None
    score: float | None = None
    rating: float | None = None
    watched: bool = False
    genre_names: list[str] = Field(default_factory=list)
    audio_verified: bool | None = None
    source_found: bool = False
    release_state: str | None = None
    trailer_candidates: list[TrailerCandidate] = Field(default_factory=list)


class PlaybackPlan(BaseModel):
    item_id: str
    title: str
    url: str
    mime: str | None = None
    position_ms: int = 0
    duration_ms: int | None = None
    played: bool = False
    fallback_url: str | None = None
    # номер сезона и серии, если играем эпизод (нативный плеер показывает их)
    season: int | None = None
    episode: int | None = None
    # идентификатор HLS-сессии Jellyfin: им плеер останавливает старый транскод
    play_session_id: str | None = None


class PlaybackProgress(BaseModel):
    item_id: str
    position_ms: int = 0
    played: bool = False


class PlaybackStop(BaseModel):
    item_id: str
    play_session_id: str


class CastMember(BaseModel):
    id: int | None = None
    name: str
    character: str | None = None
    profile_url: str | None = None


class PersonRelation(BaseModel):
    name: str
    role: str
    tmdb_id: int | None = None
    wikidata_id: str | None = None
    start: str | None = None
    end: str | None = None
    photo_url: str | None = None


class PersonAward(BaseModel):
    name: str
    year: str | None = None
    work: str | None = None
    work_tmdb_id: int | None = None


class PersonOut(BaseModel):
    id: int
    name: str
    profile_url: str | None = None
    biography: str = ""
    biography_url: str | None = None
    birthday: str | None = None
    deathday: str | None = None
    place_of_birth: str | None = None
    also_known_as: list[str] = Field(default_factory=list)
    imdb_id: str | None = None
    known_for_department: str | None = None
    homepage: str | None = None
    gender: int | None = None
    external_ids: dict[str, str] = Field(default_factory=dict)
    images: list[str] = Field(default_factory=list)
    relations: list[PersonRelation] = Field(default_factory=list)
    awards: list[PersonAward] = Field(default_factory=list)


class PersonFilmography(BaseModel):
    """Второй этап страницы персоны: карточки фильмографии и «Известен по»."""

    items: list["Card"] = Field(default_factory=list)
    known_for: list["Card"] = Field(default_factory=list)
    page: int = 1
    limit: int = 24
    total: int = 0
    has_more: bool = False


class PersonExtras(BaseModel):
    """Третий этап: медленные данные из Wikidata/Wikipedia, не блокируют шапку."""

    biography: str = ""
    biography_url: str | None = None
    relations: list[PersonRelation] = Field(default_factory=list)
    awards: list[PersonAward] = Field(default_factory=list)


class PersonPage(BaseModel):
    person: PersonOut
    items: list["Card"] = Field(default_factory=list)
    known_for: list["Card"] = Field(default_factory=list)
    page: int = 1
    limit: int = 24
    total: int = 0
    has_more: bool = False


class CollectionOut(BaseModel):
    id: int
    name: str
    parts: list["Card"] = Field(default_factory=list)


class LibraryPage(BaseModel):
    items: list["Card"] = Field(default_factory=list)
    page: int = 1
    limit: int = 24
    total: int = 0
    has_more: bool = False
    # годы выхода, доступные для фильтра (по текущему типу)
    years: list[int] = Field(default_factory=list)


class UniverseOut(BaseModel):
    id: int
    name: str
    parts: list["Card"] = Field(default_factory=list)


class EpisodeOut(BaseModel):
    number: int
    name: str | None = None
    air_date: str | None = None
    overview: str | None = None
    # состояние в медиатеке и просмотр — из Jellyfin
    in_library: bool = False
    watched: bool = False
    progress: float | None = None
    item_id: str | None = None
    jellyfin_url: str | None = None


class SeasonOut(BaseModel):
    number: int
    name: str | None = None
    episodes: int | None = None
    air_date: str | None = None


class ReleaseOption(BaseModel):
    title: str | None = None
    indexer: str | None = None
    seeders: int | None = None
    size_human: str | None = None
    eta_human: str | None = None
    resolution: str | None = None
    hdr: bool = False
    codec: str | None = None
    bit_depth: int | None = None
    audio_codec: str | None = None
    audio_channels: str | None = None
    audio_kind: str | None = None
    studio: str | None = None
    subtitles: str | None = None
    edition: list[str] = Field(default_factory=list)
    cam: bool = False
    source: str | None = None
    audio_language: str | None = None


class ReleaseDownloadIn(BaseModel):
    title: str
    indexer: str | None = None


class ReleaseCheck(BaseModel):
    state: str
    title: str | None = None
    resolution: str | None = None
    hdr: bool = False
    audio_language: str | None = None
    source: str | None = None
    indexer: str | None = None
    seeders: int | None = None
    size_bytes: int | None = None
    size_human: str | None = None
    eta_seconds: int | None = None
    eta_human: str | None = None
    speed_limit_mbps: int | None = None
    codec: str | None = None
    bit_depth: int | None = None
    audio_codec: str | None = None
    audio_channels: str | None = None
    audio_kind: str | None = None
    studio: str | None = None
    subtitles: str | None = None
    edition: list[str] = Field(default_factory=list)
    cam: bool = False
    release_group: str | None = None
    releases: list[ReleaseOption] = Field(default_factory=list)


class TitleDetail(Card):
    # true — карточка собрана из сохранённых данных, полная версия ещё
    # готовится в фоне: фронт перечитывает её сам
    partial: bool = False
    runtime: int | None = None
    genres: list[Genre] = Field(default_factory=list)
    cast: list[CastMember] = Field(default_factory=list)
    directors: list[PersonOut] = Field(default_factory=list)
    producers: list[PersonOut] = Field(default_factory=list)
    collection: CollectionOut | None = None
    universe: UniverseOut | None = None
    recommendations: list[Card] = Field(default_factory=list)
    release: ReleaseCheck | None = None
    availability: str | None = None
    seasons: int | None = None
    episodes: int | None = None
    last_air_date: str | None = None
    next_air_date: str | None = None
    next_episode_label: str | None = None
    tv_status: str | None = None
    seasons_detail: list[SeasonOut] = Field(default_factory=list)


class SearchResponse(BaseModel):
    query: str
    scope: str
    results: list[Card]
    degraded: bool = False
    warning: str | None = None
    page: int = 1
    total_pages: int = 1
    total_results: int = 0
    has_more: bool = False


class SessionFilters(BaseModel):
    released_only: bool = True
    include_watched: bool = False
    only_in_library: bool = False


class SessionCreate(BaseModel):
    mode: SessionMode = "genre"
    genres: list[int] = Field(default_factory=list, max_length=2)
    content_types: list[ContentType] = Field(default_factory=lambda: ["movies"])
    seed_tmdb_id: int | None = None
    quality_profile: QualityProfile = "1080p_ru"
    filters: SessionFilters = Field(default_factory=SessionFilters)

    @model_validator(mode="after")
    def _validate_mode(self) -> "SessionCreate":
        if not self.content_types:
            raise ValueError("select at least one content type")
        if len(set(self.content_types)) != len(self.content_types):
            raise ValueError("content types must be unique")
        if self.mode == "similar" and not self.seed_tmdb_id:
            raise ValueError("similar mode requires seed_tmdb_id")
        return self


class SessionOut(BaseModel):
    id: str
    mode: SessionMode
    genres: list[int]
    content_types: list[ContentType] = Field(default_factory=lambda: ["movies"])
    seed_tmdb_id: int | None = None
    seed_title: str | None = None
    quality_profile: QualityProfile
    filters: SessionFilters
    status: str
    selected_title_id: str | None = None
    error: str | None = None
    created_at: datetime


class CandidatesOut(BaseModel):
    session_id: str
    status: str
    cards: list[Card]
    warning: str | None = None


class SelectIn(BaseModel):
    title_id: str


class MoreOut(BaseModel):
    session_id: str
    status: str
    cards: list[Card]


class UiSettings(BaseModel):
    scale: Literal["compact", "normal", "medium"] = "normal"
    text_size: Literal["small", "normal", "large", "xlarge", "xxlarge"] = "normal"
    design: Literal["current", "cinematic", "glass", "bold", "minimal"] = "current"


class UiDesign(BaseModel):
    design: Literal["current", "cinematic", "glass", "bold", "minimal"] = "current"


class RequestCreate(BaseModel):
    title_id: str
    session_id: str | None = None
    target: Literal["auto", "jellyseerr", "radarr", "sonarr"] = "auto"
    quality: Literal["720p", "1080p", "4k"] = "1080p"
    # true — повысить качество у уже добавленного фильма/сериала
    upgrade: bool = False


class DownloadEpisode(BaseModel):
    season: int = 0
    episode: int = 0
    id: int = 0
    size_human: str = ""
    progress: float = 1.0
    done_human: str = ""
    status: str = "completed"
    source: str | None = None
    client: str | None = None
    speed_human: str | None = None
    eta_human: str | None = None
    paused: bool = False
    completed_at: str | None = None


class DownloadItem(BaseModel):
    id: str
    title: str
    media_type: str = "movie"
    tmdb_id: int | None = None
    progress: float = 0.0
    size: float = 0
    sizeleft: float = 0
    size_human: str = ""
    left_human: str = ""
    done_human: str = ""
    paused: bool = False
    state: str | None = None
    source: str | None = None
    client: str | None = None
    speed: int | None = None
    speed_human: str | None = None
    eta_seconds: int | None = None
    eta_human: str | None = None
    status: str = "downloading"
    completed_at: str | None = None
    season: int | None = None
    series_id: int | None = None
    episodes: list[DownloadEpisode] = Field(default_factory=list)


class QualityOption(BaseModel):
    id: str
    label: str
    profile: str


class RequestPlan(BaseModel):
    target: str
    quality: str
    indexers: list[str] = Field(default_factory=list)
    audio: str | None = None
    qualities: list[QualityOption] = Field(default_factory=list)


class RequestOut(BaseModel):
    id: str
    title_id: str
    title: str | None = None
    target: str
    external_id: str | None = None
    status: str
    quality: str | None = None
    progress: float = 0.0
    download: DownloadItem | None = None
    waiting_release: bool = False
    digital_release: str | None = None
    in_cinemas: str | None = None
    created_at: datetime
    updated_at: datetime


class DownloadProfile(BaseModel):
    quality: str
    sources: list[str] = Field(default_factory=list)
    codecs: list[str] = Field(default_factory=list)
    channels: str = "5.1"
    channels_only: bool = False
    lossless: bool = True
    lossless_only: bool = False


class DownloadStudio(BaseModel):
    id: str
    label: str


class PreviewSettingsIn(BaseModel):
    enabled: bool | None = None
    max_total_gb: float | None = None
    build_time: str | None = None


class PreviewSettingsOut(BaseModel):
    enabled: bool
    max_total_gb: float
    build_time: str
    used_bytes: int
    clips: int


class DownloadSettings(BaseModel):
    movie: DownloadProfile
    series: DownloadProfile
    profiles: dict[str, int] = Field(default_factory=dict)
    ru_studios: list[str] = Field(default_factory=list)
    ru_studio_options: list[DownloadStudio] = Field(default_factory=list)
    ru_types: list[str] = Field(default_factory=list)
    ru_type_options: list[DownloadStudio] = Field(default_factory=list)
    ru_priority_studios: list[str] = Field(default_factory=list)
    ru_priority_score: int = 20
    ru_dub_score: int = 20
    ru_mvo_score: int = 10
    ru_dvo_score: int = 5
    ru_avo_score: int = -20
    exclude_3d: bool = True


class QualityProfileOption(BaseModel):
    id: int
    name: str


class QualityProfiles(BaseModel):
    radarr: list[QualityProfileOption] = Field(default_factory=list)
    sonarr: list[QualityProfileOption] = Field(default_factory=list)


class SeriesRequestIn(BaseModel):
    seasons: list[int] = Field(default_factory=list)
    episodes: list[dict[str, int]] = Field(default_factory=list)
    quality: str = "1080p"
    follow: bool = True
    new_only: bool = False
    tvdb_id: int | None = Field(default=None, ge=1)


class SeriesQualityIn(BaseModel):
    quality: str = "1080p"


class SeriesFollowOut(BaseModel):
    tmdb_id: int
    title: str = ""
    year: int | None = None
    quality: str = "1080p"
    library_quality: str | None = None
    upgrade: bool = False
    follow: bool = True
    sonarr_id: int | None = None
    seasons: list[dict[str, Any]] = Field(default_factory=list)


class SeriesSeasonOut(BaseModel):
    season: int
    state: str
    episodes: int = 0
    selected_episodes: list[int] = Field(default_factory=list)
    with_file: int = 0
    monitored: bool = False
    size_bytes: int = 0


class IndexerScheduleIn(BaseModel):
    enabled: bool
    start: int = 0
    end: int = 24


class WebAuthOut(BaseModel):
    enabled: bool = False
    username: str = ""
    password_set: bool = False
    password_masked: str = ""


class WebAuthIn(BaseModel):
    username: str | None = None
    password: str | None = None


class SeriesResumeOut(BaseModel):
    season: int | None = None
    episode: int | None = None
    progress: float | None = None


class JellyfinUserOut(BaseModel):
    id: str
    name: str = ""
    is_admin: bool = False


class JellyfinUsersOut(BaseModel):
    users: list[JellyfinUserOut] = Field(default_factory=list)
    selected: str = ""


class JellyfinUserIn(BaseModel):
    user_id: str = ""


class SeriesTotalsOut(BaseModel):
    episodes: int = 0
    with_file: int = 0
    size_bytes: int = 0


class SeriesQueueOut(BaseModel):
    count: int = 0
    size: float = 0.0
    sizeleft: float = 0.0
    speed: float | None = None
    eta_seconds: int | None = None
    progress: float = 0.0


class SeriesSeasonsOut(BaseModel):
    tmdb_id: int
    follow: bool = True
    quality: str = "1080p"
    library_quality: str | None = None
    upgrade: bool = False
    seasons: list[SeriesSeasonOut] = Field(default_factory=list)
    totals: SeriesTotalsOut = Field(default_factory=SeriesTotalsOut)
    queue: SeriesQueueOut = Field(default_factory=SeriesQueueOut)
    state: str = "requested"


class SeriesMonitorIn(BaseModel):
    monitored: bool


class SeriesFollowIn(BaseModel):
    follow: bool


class IptvProgram(BaseModel):
    title: str
    desc: str | None = None
    category: str | None = None
    source: str | None = None
    source_type: str = "xmltv"
    is_official: bool = False
    start: str
    stop: str


class IptvStream(BaseModel):
    stream_id: str
    url: str
    stream_type: str = "hls"
    source_name: str = ""
    source_type: str = "catalog"
    is_official: bool = False
    permission: str = "public_catalog"
    source_page: str | None = None
    reserve: bool = False
    priority: int = 3
    resolution: str | None = None
    height: int | None = None
    bitrate: int | None = None
    availability: str = "unknown"
    last_checked: str | None = None


class IptvChannel(BaseModel):
    id: str
    name: str
    group: str | None = None
    logo: str | None = None
    url: str
    source: str = "provider"
    source_name: str = ""
    is_official: bool = False
    permission: str = "public_catalog"
    source_page: str | None = None
    availability: str = "unknown"
    last_checked: str | None = None
    streams: list[IptvStream] = Field(default_factory=list)
    quality: str | None = None
    bitrate: int | None = None
    format: str = "hls"
    tvg_id: str | None = None
    now: IptvProgram | None = None
    next: IptvProgram | None = None


class IptvGuideChannel(BaseModel):
    id: str
    name: str
    group: str | None = None
    logo: str | None = None
    url: str = ""
    source: str = "provider"
    programs: list[IptvProgram] = Field(default_factory=list)


class IptvGuideSource(BaseModel):
    name: str
    type: str
    is_official: bool = False
    url: str = ""
    tvg_id: str | None = None


class IptvGuide(BaseModel):
    date: str
    timezone: str
    sources: list[IptvGuideSource] = Field(default_factory=list)
    channels: list[IptvGuideChannel] = Field(default_factory=list)


class IptvSettings(BaseModel):
    playlist_url: str = ""
    epg_url: str = ""
    catalog_enabled: bool = True
    configured: bool = False
    timezone: str = "Europe/Moscow"


class IptvSettingsIn(BaseModel):
    playlist_url: str | None = None
    epg_url: str | None = None
    catalog_enabled: bool | None = None


class PendingDownload(BaseModel):
    id: str
    title: str
    media_type: str
    tmdb_id: int | None = None
    target: str
    since: datetime
    waiting_release: bool = False
    digital_release: str | None = None
    in_cinemas: str | None = None


class CalendarItem(BaseModel):
    tmdb_id: int
    media_type: str = "movie"
    title: str
    year: int | None = None
    poster_url: str | None = None
    overview: str | None = None
    release_date: str
    rating: float | None = None
    vote_count: int = 0
    in_library: bool = False
    can_request: bool = False


class CatalogItem(BaseModel):
    tmdb_id: int
    media_type: str = "movie"
    title: str
    original_title: str | None = None
    year: int | None = None
    poster_url: str | None = None
    overview: str | None = None
    release_date: str | None = None
    rating: float | None = None
    vote_count: int = 0
    genres: list[str] = Field(default_factory=list)


class CatalogPage(BaseModel):
    items: list[CatalogItem] = Field(default_factory=list)
    total: int = 0
    offset: int = 0
    has_more: bool = False


class HistoryItem(BaseModel):
    id: str
    created_at: datetime
    mode: str
    quality_profile: str
    status: str
    selected: Card | None = None
    cards: list[Card] = Field(default_factory=list)


class WatchHistoryItem(BaseModel):
    tmdb_id: int
    media_type: str
    season: int = 0
    title: str
    year: int | None = None
    poster_url: str | None = None
    poster_url_small: str | None = None
    watched: bool
    progress: float
    watched_at: datetime | None = None
    last_played_at: datetime | None = None
    last_activity_at: datetime | None = None
    updated_at: datetime
    play_count: int = 0
    rating: int | None = None
    episodes_total: int | None = None
    episodes_watched: int | None = None
    last_position_seconds: int | None = None
    duration_seconds: int | None = None


class WatchHistoryPage(BaseModel):
    items: list[WatchHistoryItem] = Field(default_factory=list)
    total: int = 0
    offset: int = 0
    limit: int = 30
    has_more: bool = False


class RatingIn(BaseModel):
    tmdb_id: int
    media_type: str = "movie"
    season: int = 0
    value: int | None = Field(default=None, ge=0, le=10)


class RatingPromptOut(BaseModel):
    tmdb_id: int
    media_type: str
    season: int
    title: str
    year: int | None = None
    poster_url: str | None = None
    watched_at: datetime | None = None


class RatingPromptDismissIn(BaseModel):
    tmdb_id: int
    media_type: str = "movie"
    season: int = 0
    forever: bool = False


class WatchlistIn(BaseModel):
    title_id: str
    status: str = "want"
    priority: int = Field(default=3, ge=1, le=5)


class WatchlistOut(BaseModel):
    id: str
    title_id: str
    title: str | None = None
    poster_url: str | None = None
    year: int | None = None
    status: str
    priority: int
    created_at: datetime


class RequestEventOut(BaseModel):
    status: str
    created_at: datetime
    payload: dict = Field(default_factory=dict)


class HealthOut(BaseModel):
    status: str
    app: str
    version: str
    mock_mode: bool
    database: str
    upstreams: dict[str, str]


class ConfigOut(BaseModel):
    app_name: str
    mock_mode: bool
    genres: list[Genre]
    quality_profiles: list[dict[str, str]]
    feature_flags: dict[str, bool]
    score_weights: dict[str, float]
    preflight_budget: int
    default_user: str
