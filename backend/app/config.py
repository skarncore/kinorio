from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def data_root() -> Path:
    """Каталог общих файлов: рядом с SQLite-базой или DATA_DIR."""
    settings = get_settings()
    if settings.data_dir:
        return Path(settings.data_dir)
    url = str(settings.database_url)
    prefix = "sqlite:///"
    if url.startswith(prefix):
        return Path(url[len(prefix):]).parent
    return PROJECT_ROOT / "data"


class Settings(BaseSettings):
    """Application settings. Secrets live in .env only."""

    model_config = SettingsConfigDict(
        env_file=("../.env", ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "Kinorio"
    env: str = "development"
    host: str = "127.0.0.1"
    port: int = 8000
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    database_url: str = f"sqlite:///{PROJECT_ROOT / 'data' / 'cinepick.db'}"
    # Каталог для файлов рядом с базой (постеры, файловые блокировки).
    # Пусто — выводим из DATABASE_URL: рядом с SQLite-файлом, иначе ./data.
    # В docker-compose задаётся DATA_DIR=/data (общий том api и worker).
    data_dir: str = ""

    # auto = mock unless a TMDb credential is configured
    mock_mode: Literal["auto", "true", "false"] = "auto"
    mock_request_progress_seconds: int = 90
    default_user_id: str = "local"
    default_user_name: str = "Local"
    frontend_dist: str = str(PROJECT_ROOT / "frontend" / "dist")

    # TMDb
    tmdb_api_key: str = ""
    tmdb_access_token: str = ""
    tmdb_base_url: str = "https://api.themoviedb.org/3"
    tmdb_image_base: str = "https://image.tmdb.org/t/p"
    tmdb_language: str = "ru-RU"
    tmdb_region: str = "RU"
    # Семья/отношения и награды из Wikidata; включено после проверки
    # на Томе Холланде, Хаяо Миядзаки и Кристофере Нолане.
    person_wikidata_enabled: bool = True

    # Jellyfin
    jellyfin_url: str = ""
    jellyfin_external_url: str = ""
    jellyfin_api_key: str = ""
    # Токен пользователя Jellyfin, полученный через Quick Connect.
    # Используется как fallback, если отдельный API-ключ не задан.
    jellyfin_user_token: str = ""
    jellyfin_user_id: str = ""
    # Библиотеки, которые создаёт автообвязка мастера (D-109). Пути — как их
    # видит сам Jellyfin; в compose медиатека смонтирована в /media, а Radarr
    # и Sonarr видят свои подпапки как /movies и /tv.
    jellyfin_movies_path: str = "/media/movies"
    jellyfin_tv_path: str = "/media/tv"
    jellyfin_movies_name: str = "Movies"
    jellyfin_tv_name: str = "TV"

    # Prowlarr / Radarr / Sonarr / Jellyseerr
    prowlarr_url: str = ""
    prowlarr_api_key: str = ""
    prowlarr_web_username: str = ""
    prowlarr_web_password: str = ""
    prowlarr_web_auth_enabled: bool = False
    prowlarr_movie_categories: str = "2000,2010,2020,2030,2040,2045,2050,2060"
    prowlarr_tv_categories: str = "5000,5010,5020,5030,5040,5045,5050,5060,5070,5080"
    radarr_url: str = ""
    radarr_api_key: str = ""
    radarr_web_username: str = ""
    radarr_web_password: str = ""
    radarr_web_auth_enabled: bool = False
    # Профили загрузки: чекбоксы в настройках, размер считается в UI.
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""
    telegram_chat_ids: str = ""
    telegram_user_chats: dict[str, str] = {}
    telegram_notifications: bool = False
    download_movie_quality: str = "1080p"
    download_movie_sources: str = "web-dl,webrip,hdtv,bdrip"
    download_movie_codecs: str = "h264,h265"
    download_movie_channels: str = "5.1"
    download_movie_channels_only: bool = False
    download_movie_lossless: bool = True
    download_movie_lossless_only: bool = False
    download_series_quality: str = "1080p"
    download_series_sources: str = "web-dl,webrip,hdtv,bdrip"
    download_series_codecs: str = "h264,h265"
    download_series_channels: str = "5.1"
    download_series_channels_only: bool = False
    download_series_lossless: bool = False
    download_series_lossless_only: bool = False
    web_auth_user: str = "cinepick"
    web_auth_password: str = ""
    # Bootstrap-ключ первого запуска: разрешает /api/setup по сети до того,
    # как задан пароль веб-доступа. Локально (loopback) не требуется.
    setup_token: str = ""
    # Ключ шифрования секретов в runtime-настройках (Fernet). Пусто —
    # используется SETUP_TOKEN; если нет и его, секреты пишутся как раньше.
    secrets_key: str = ""
    # Без пароля админ-API доступен только с loopback.
    # true — осознанно разрешить анонимный доступ по сети.
    web_allow_anonymous: bool = False
    # Секрет вебхуков Radarr/Sonarr/Jellyfin (?token=… или X-CinePick-Token).
    # Пустой — вебхуки доступны только с loopback.
    webhook_token: str = ""
    torznab_api_key: str = "cinepick"
    # JSON-список Torznab-прокси: slug, indexer_id, media, profile, caps,
    # channel_title, priority, prowlarr_name, watch. Публичный дефолт пустой.
    torznab_indexers: str = "[]"
    # Какой slug следить через indexer_watch (пусто — первый watch).
    torznab_watch_slug: str = ""
    indexer_schedule_enabled: bool = False
    indexer_hours_start: int = 0
    indexer_hours_end: int = 24
    download_ru_studios: str = (
        "Red Head Sound,RHS,LostFilm,HDRezka,TVShows,LE-Production,Jaskier,"
        "RuDub,Кубик,Пифагор,Мосфильм,Невафильм,Кириллица,Sound Film,"
        "Gremlin Creative,Pluto Studio,Lucky Production,Flame,GHD,"
        "NewStudio,AlexFilm,AniLibria,AniDUB,AniStar,Kansai,StudioBand,"
        "CineLab,Focus Studio,Сербин,MovieDalen,Movie Dubbing,SC Produb,"
        "Flarrow Films,GoLTFilm,ColdFilm,ViruseProject,BaibaKo,"
        "Selena International,Амедиа,СВ-Дубль,IdeaFilm,SHIZA Project,AnimeVost"
    )
    # включённые типы озвучки: dub,mvo,dvo,avo
    download_ru_types: str = "dub,mvo,dvo,avo"
    # Приоритетные студии и веса озвучки. Базовая «Русская озвучка» = 100;
    # приоритетная студия и тип добавляют баллы, AVO может штрафоваться.
    download_ru_priority_studios: str = "LostFilm,HDRezka,RHS"
    download_ru_priority_score: int = 20
    download_ru_dub_score: int = 20
    download_ru_mvo_score: int = 10
    download_ru_dvo_score: int = 5
    download_ru_avo_score: int = -20
    download_exclude_3d: bool = True
    radarr_quality_profile_id: int = 1
    radarr_quality_profile_4k_id: int = 5
    radarr_quality_profile_animation_id: int = 0
    radarr_quality_profile_animation_4k_id: int = 0
    radarr_quality_profile_anime_id: int = 0
    radarr_quality_profile_anime_4k_id: int = 0
    radarr_root_folder: str = "/movies"
    sonarr_url: str = ""
    sonarr_api_key: str = ""
    sonarr_web_username: str = ""
    sonarr_web_password: str = ""
    sonarr_web_auth_enabled: bool = False
    sonarr_quality_profile_id: int = 1
    sonarr_quality_profile_720p_id: int = 0
    sonarr_quality_profile_4k_id: int = 5
    sonarr_quality_profile_anime_id: int = 0
    sonarr_quality_profile_anime_4k_id: int = 0
    sonarr_root_folder: str = "/tv"
    jellyseerr_url: str = ""
    jellyseerr_api_key: str = ""
    jellyseerr_web_username: str = ""
    jellyseerr_web_password: str = ""

    # P2 integrations (interfaces only)
    qbittorrent_url: str = ""
    qbittorrent_username: str = ""
    qbittorrent_password: str = ""
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""
    telegram_chat_ids: str = ""
    telegram_user_chats: dict[str, str] = {}
    home_assistant_url: str = ""
    home_assistant_token: str = ""
    # DDNS домашнего WAN для WireGuard: поддомен DuckDNS и токен (только .env).
    duckdns_subdomain: str = ""
    duckdns_token: str = ""
    public_ip_check_minutes: int = 10

    # TTL / budget / retries (see spec §5.10)
    tmdb_cache_ttl: int = 86400
    tmdb_meta_ttl: int = 604800
    tmdb_genres_ttl: int = 604800
    tmdb_videos_ttl: int = 604800
    tmdb_search_ttl: int = 3600
    tmdb_trending_ttl: int = 3600
    tmdb_calendar_ttl: int = 21600
    # Каталог «популярное по категориям»: сборка пула раз в сутки.
    catalog_ttl: int = 86400
    calendar_ttl: int = 600
    calendar_check_ttl: int = 86400
    # Как часто воркер пересобирает ленты главной (тренды фильмов и сериалов).
    home_feed_refresh_minutes: int = 30
    calendar_check_enabled: bool = True
    download_speed_limit_mbps: int = 120
    # оформление интерфейса, общее для устройств (переопределяется локально)
    ui_scale: str = "normal"  # compact | normal | medium
    text_size: str = "normal"  # small | normal | large | xlarge | xxlarge
    # вариант оформления по умолчанию (current | cinematic | glass | bold | minimal)
    design: str = "current"
    # Время суточного обхода индексаторов, московское (HH:MM).
    release_check_time: str = "03:30"
    # Авто-поиск: preflight нашёл релиз для висящей заявки → поиск в arr.
    auto_search_enabled: bool = True
    auto_search_cooldown_hours: int = 6
    # через сколько часов разрешаем взять релиз без русской озвучки;
    # 0 — fallback выключен: качаем только русскую озвучку, а тайтлы без
    # неё ждут ночной перепроверки
    auto_search_fallback_hours: int = 0
    auto_search_min_interval_seconds: int = 60
    # Время суточной перепроверки висящих заявок, московское (HH:MM).
    pending_recheck_time: str = "05:00"
    # IPTV: плейлист провайдера и программа передач (XMLTV).
    # Предзаполненных источников нет: пока пользователь не укажет плейлист,
    # раздел «ТВ» показывает только подсказку.
    iptv_playlist_url: str = ""
    iptv_epg_url: str = ""
    # IPTV-прокси: сегменты 4K бывают 18–20 МБ
    iptv_max_segment_bytes: int = 64 * 1024 * 1024
    iptv_max_manifest_bytes: int = 2 * 1024 * 1024
    iptv_channels_ttl: int = 86400
    iptv_epg_ttl: int = 43200
    # Открытый каталог iptv-org: публичные ссылки каналов, не проверены.
    # Выключен по умолчанию — публичная сборка не тащит чужие адреса.
    iptv_catalog_enabled: bool = False
    iptv_catalog_url: str = "https://iptv-org.github.io/iptv/countries/ru.m3u"
    iptv_catalog_ttl: int = 21600
    # Список Free-TV (федеральные каналы с открытых CDN). Пусто — не загружаем.
    iptv_free_tv_url: str = ""
    iptv_free_tv_ttl: int = 86400
    # Явно разрешённые хосты для IPTV-прокси (локальный плейлист провайдера):
    # список через запятую, например "iptv.local,192.0.2.10".
    iptv_allow_hosts: str = ""
    iptv_check_interval_minutes: int = 360
    jellyfin_library_ttl: int = 300
    jellyfin_history_ttl: int = 600
    jellyfin_search_ttl: int = 300
    # Preview-клипы на странице тайтла (D-108). Нарезка идёт в отдельном
    # preview-контейнере с ffmpeg: он читает медиатеку как /media:ro, пишет
    # клипы в общий /data/previews и не отдаёт медиа наружу.
    preview_enabled: bool = True
    # Пусто — <data_dir>/previews.
    preview_dir: str = ""
    # Соответствие путей Jellyfin ↔ контейнер: пары "от:до" через запятую.
    # По умолчанию пути совпадают: медиатека смонтирована как /media.
    preview_path_map: str = "/media:/media"
    # Время ночной сборки/обновления очереди, московское (HH:MM).
    preview_build_time: str = "02:30"
    preview_poll_seconds: int = 15
    preview_rescan_minutes: int = 360
    preview_max_attempts: int = 3
    # 24 ГБ: клипы 1080p весят ~40–80 МБ, библиотека на ~300 тайтлов
    # помещается целиком; 2 ГБ вытесняли уже готовые превью.
    preview_max_total_mb: int = 24576
    preview_crf: int = 21
    preview_preset: str = "medium"
    # Потолок CPU для ffmpeg (NAS не умеет cpus limit в compose): потоки
    # декодера/фильтров/x264 ограничены двумя.
    preview_threads: int = 2
    # Фоновый приоритет: Jellyfin (просмотр/карточки) обслуживается первым.
    # nice и idle-класс I/O наследуются дочерними ffmpeg; CPU affinity —
    # список ядер через запятую или диапазон "6,7"/"6-7"; пусто — все ядра.
    preview_nice: int = 19
    preview_io_idle: bool = True
    preview_cpu_affinity: str = ""
    prowlarr_cache_ttl: int = 900
    prowlarr_negative_ttl: int = 600
    prowlarr_concurrency: int = 1
    prowlarr_max_candidates: int = 6
    prowlarr_jitter_ms: int = 1500
    radarr_release_ttl: int = 600
    status_poll_interval: int = 60
    cache_purge_interval: int = 900
    download_history_ttl: int = 604800
    http_max_retries: int = 2
    http_timeout_seconds: float = 12.0
    # Поиск через Prowlarr идёт в прокси-индексаторы: первый запрос по
    # тайтлу читает карточки раздач и может занять десятки секунд.
    prowlarr_timeout_seconds: float = 60.0
    # Не чаще одного старта поиска в N секунд и не больше
    # prowlarr_concurrency одновременно: rtproxy обрабатывает поиски
    # последовательно (13–30 с), пачка запросов ставит очередь длиннее,
    # чем ждёт Prowlarr.
    prowlarr_min_interval_seconds: float = 2.0
    enable_worker: bool = False

    # Circuit breaker
    breaker_failure_threshold: int = 4
    breaker_cooldown_seconds: int = 600
    breaker_max_cooldown_seconds: int = 1800

    # Scoring weights (JSON, normalized at use time)
    rating_prior: float = 6.8
    rating_confidence_votes: int = 300
    rating_confidence_votes_tv: int = 150
    score_weights: str = (
        '{"similarity": 0.35, "genre": 0.25, "novelty": 0.20, '
        '"rating": 0.10, "diversity": 0.10}'
    )

    # P1/P2 feature flags — off by default, implemented behind interfaces
    feature_watchlist: bool = False
    feature_more_three: bool = False
    feature_quality_upgrade: bool = True
    feature_notifications: bool = False
    feature_profiles: bool = False
    feature_ratings: bool = False
    feature_cinema_evening: bool = False
    feature_analytics: bool = False
    feature_library_hygiene: bool = False
    feature_guests: bool = False
    feature_home_assistant: bool = False
    feature_download_control: bool = False
    feature_pwa: bool = False

    @field_validator(
        "tmdb_api_key",
        "tmdb_access_token",
        "jellyfin_url",
        "jellyfin_external_url",
        "jellyfin_api_key",
        "jellyfin_user_token",
        "jellyfin_user_id",
        "prowlarr_url",
        "prowlarr_api_key",
        "prowlarr_web_username",
        "prowlarr_web_password",
        "radarr_url",
        "radarr_api_key",
        "radarr_web_username",
        "radarr_web_password",
        "sonarr_url",
        "sonarr_api_key",
        "sonarr_web_username",
        "sonarr_web_password",
        "jellyseerr_url",
        "jellyseerr_api_key",
        "jellyseerr_web_username",
        "jellyseerr_web_password",
        "qbittorrent_url",
        "qbittorrent_username",
        "qbittorrent_password",
        "telegram_bot_token",
        "telegram_chat_id",
        "home_assistant_url",
        "home_assistant_token",
        "web_auth_user",
        "web_auth_password",
        "setup_token",
        "secrets_key",
        "webhook_token",
        "iptv_allow_hosts",
        mode="before",
    )
    @classmethod
    def _placeholder_to_empty(cls, value: object) -> object:
        """Treat copy-pasted .env.example placeholders as unset values."""
        if isinstance(value, str) and value.strip().startswith("<CHANGE_ME"):
            return ""
        return value

    @field_validator("score_weights")
    @classmethod
    def _validate_weights(cls, value: str) -> str:
        data = json.loads(value)
        if not isinstance(data, dict) or not data:
            raise ValueError("SCORE_WEIGHTS must be a non-empty JSON object")
        if any(not isinstance(v, (int, float)) or v < 0 for v in data.values()):
            raise ValueError("SCORE_WEIGHTS values must be non-negative numbers")
        return value

    @property
    def is_mock(self) -> bool:
        if self.mock_mode == "true":
            return True
        if self.mock_mode == "false":
            return False
        return not (self.tmdb_access_token or self.tmdb_api_key)

    @property
    def weights(self) -> dict[str, float]:
        return {k: float(v) for k, v in json.loads(self.score_weights).items()}

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def movie_category_ids(self) -> list[int]:
        return [int(x) for x in self.prowlarr_movie_categories.split(",") if x.strip()]

    @property
    def tv_category_ids(self) -> list[int]:
        return [int(x) for x in self.prowlarr_tv_categories.split(",") if x.strip()]

    def feature_flags(self) -> dict[str, bool]:
        return {
            "watchlist": self.feature_watchlist,
            "more_three": self.feature_more_three,
            "quality_upgrade": self.feature_quality_upgrade,
            "notifications": self.feature_notifications,
            "profiles": self.feature_profiles,
            "ratings": self.feature_ratings,
            "cinema_evening": self.feature_cinema_evening,
            "analytics": self.feature_analytics,
            "library_hygiene": self.feature_library_hygiene,
            "guests": self.feature_guests,
            "home_assistant": self.feature_home_assistant,
            "download_control": self.feature_download_control,
            "pwa": self.feature_pwa,
        }


@lru_cache
def get_settings() -> Settings:
    return Settings()


def reset_settings_cache() -> None:
    """Used by tests after overriding environment variables."""
    get_settings.cache_clear()
