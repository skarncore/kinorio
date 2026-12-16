from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base
from .utils import utcnow, uuid4


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(120))
    jellyfin_user_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    role: Mapped[str] = mapped_column(String(20), default="admin")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Title(Base):
    __tablename__ = "titles"
    __table_args__ = (UniqueConstraint("tmdb_id", "media_type", name="uq_titles_tmdb"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uuid4)
    tmdb_id: Mapped[int] = mapped_column(Integer, index=True)
    media_type: Mapped[str] = mapped_column(String(16), default="movie")
    # TVDB ID для сериалов: заполняется из TMDb/Sonarr lookup и после
    # ручного подтверждения кандидата, чтобы не спрашивать заново.
    tvdb_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    title: Mapped[str] = mapped_column(String(300))
    original_title: Mapped[str | None] = mapped_column(String(300), nullable=True)
    year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    overview: Mapped[str | None] = mapped_column(Text, nullable=True)
    poster_path: Mapped[str | None] = mapped_column(String(255), nullable=True)
    genres_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    # язык оригинала и признак аниме; NULL — ещё не считали (см. D-083)
    original_language: Mapped[str | None] = mapped_column(String(8), nullable=True)
    is_anime: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    runtime: Mapped[int | None] = mapped_column(Integer, nullable=True)
    release_date: Mapped[str | None] = mapped_column(String(20), nullable=True)
    digital_release_date: Mapped[str | None] = mapped_column(String(20), nullable=True)
    vote_average: Mapped[float] = mapped_column(Float, default=0.0)
    popularity: Mapped[float] = mapped_column(Float, default=0.0)
    collection_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    collection_name: Mapped[str | None] = mapped_column(String(300), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    trailers: Mapped[list["Trailer"]] = relationship(back_populates="title_rel", cascade="all, delete-orphan")


class Watchlist(Base):
    """P1 — table and CRUD interface exist, UI behind FEATURE_WATCHLIST."""

    __tablename__ = "watchlist"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uuid4)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    title_id: Mapped[str] = mapped_column(ForeignKey("titles.id"), index=True)
    source: Mapped[str] = mapped_column(String(30), default="manual")
    status: Mapped[str] = mapped_column(String(30), default="want")
    priority: Mapped[int] = mapped_column(Integer, default=3)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class WatchedTitle(Base):
    """Watched titles, kept forever regardless of Jellyfin rescans."""

    __tablename__ = "watched_titles"
    __table_args__ = (
        UniqueConstraint("user_id", "tmdb_id", name="uq_watched_user_tmdb"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uuid4)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    tmdb_id: Mapped[int] = mapped_column(Integer, index=True)
    media_type: Mapped[str] = mapped_column(String(10), default="movie")
    title: Mapped[str] = mapped_column(String(300), default="")
    source: Mapped[str] = mapped_column(String(20), default="jellyfin")
    watched_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class SeriesFollow(Base):
    """Подписка на сериал: какие сезоны скачаны и следить ли за новыми."""

    __tablename__ = "series_follows"
    __table_args__ = (UniqueConstraint("user_id", "tmdb_id", name="uq_series_follow"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uuid4)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    tmdb_id: Mapped[int] = mapped_column(Integer, index=True)
    tvdb_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    sonarr_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    title: Mapped[str] = mapped_column(String(300), default="")
    year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    quality: Mapped[str] = mapped_column(String(10), default="1080p")
    follow: Mapped[bool] = mapped_column(Boolean, default=True)
    seasons_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    last_seen_season: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class WatchProgress(Base):
    """История просмотра и позиция: хранится бессрочно."""

    __tablename__ = "watch_progress"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "tmdb_id",
            "media_type",
            "season",
            "episode",
            name="uq_watch_progress",
        ),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uuid4)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    tmdb_id: Mapped[int] = mapped_column(Integer, index=True)
    media_type: Mapped[str] = mapped_column(String(10), default="movie")
    season: Mapped[int] = mapped_column(Integer, default=0)
    episode: Mapped[int] = mapped_column(Integer, default=0)
    position_seconds: Mapped[int] = mapped_column(Integer, default=0)
    duration_seconds: Mapped[int] = mapped_column(Integer, default=0)
    play_count: Mapped[int] = mapped_column(Integer, default=0)
    # Снимок метаданных: история должна читаться, даже если тайтл удалён
    # из медиатеки и TMDb-кэш очищен.
    title: Mapped[str] = mapped_column(String(300), default="")
    year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    poster_path: Mapped[str | None] = mapped_column(String(255), nullable=True)
    watched: Mapped[bool] = mapped_column(Boolean, default=False)
    last_played_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    watched_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class DownloadRecord(Base):
    """Recently finished downloads, kept for a week after leaving the queue."""

    __tablename__ = "downloads_history"

    id: Mapped[str] = mapped_column(String(80), primary_key=True)
    title: Mapped[str] = mapped_column(String(300), default="")
    media_type: Mapped[str] = mapped_column(String(10), default="movie")
    tmdb_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    source: Mapped[str | None] = mapped_column(String(120), nullable=True)
    client: Mapped[str | None] = mapped_column(String(60), nullable=True)
    size: Mapped[float] = mapped_column(Float, default=0.0)
    progress: Mapped[float] = mapped_column(Float, default=0.0)
    status: Mapped[str] = mapped_column(String(20), default="downloading")
    first_seen: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    last_seen: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class ViewingSession(Base):
    __tablename__ = "sessions"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uuid4)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    mode: Mapped[str] = mapped_column(String(20), default="genre")
    seed_title_id: Mapped[str | None] = mapped_column(ForeignKey("titles.id"), nullable=True)
    genres_json: Mapped[list[int]] = mapped_column(JSON, default=list)
    quality_profile: Mapped[str] = mapped_column(String(40), default="1080p_ru")
    filters_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(20), default="draft")
    scheduled_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    shown_title_ids_json: Mapped[list[str]] = mapped_column(JSON, default=list)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    selected_title_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    candidates: Mapped[list["SessionCandidate"]] = relationship(
        back_populates="session", cascade="all, delete-orphan"
    )


class SessionCandidate(Base):
    __tablename__ = "session_candidates"
    __table_args__ = (Index("ix_candidates_session_rank", "session_id", "rank"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uuid4)
    session_id: Mapped[str] = mapped_column(ForeignKey("sessions.id"), index=True)
    title_id: Mapped[str] = mapped_column(ForeignKey("titles.id"), index=True)
    rank: Mapped[int | None] = mapped_column(Integer, nullable=True)
    score: Mapped[float] = mapped_column(Float, default=0.0)
    reason: Mapped[str] = mapped_column(String(300), default="")
    status: Mapped[str] = mapped_column(String(30), default="no_release")
    action: Mapped[str] = mapped_column(String(30), default="none")
    release_info_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    trailer_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    meta_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    session: Mapped[ViewingSession] = relationship(back_populates="candidates")
    title_rel: Mapped[Title] = relationship()


class Trailer(Base):
    __tablename__ = "trailers"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uuid4)
    title_id: Mapped[str] = mapped_column(ForeignKey("titles.id"), index=True)
    youtube_key: Mapped[str] = mapped_column(String(32))
    type: Mapped[str] = mapped_column(String(30), default="Trailer")
    language: Mapped[str | None] = mapped_column(String(10), nullable=True)
    official: Mapped[bool] = mapped_column(Boolean, default=True)
    is_fallback: Mapped[bool] = mapped_column(Boolean, default=False)
    priority: Mapped[int] = mapped_column(Integer, default=100)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    title_rel: Mapped[Title] = relationship(back_populates="trailers")


class MediaRequest(Base):
    __tablename__ = "requests"
    __table_args__ = (
        # Одна открытая заявка на тайтл; гонка двух POST решается БД.
        Index(
            "uq_requests_active_title",
            "title_id",
            unique=True,
            sqlite_where=text(
                "status IN ('requested','searching','downloading','available')"
            ),
            postgresql_where=text(
                "status IN ('requested','searching','downloading','available')"
            ),
        ),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uuid4)
    session_id: Mapped[str | None] = mapped_column(ForeignKey("sessions.id"), nullable=True)
    title_id: Mapped[str] = mapped_column(ForeignKey("titles.id"), index=True)
    target: Mapped[str] = mapped_column(String(20), default="jellyseerr")
    # запрошенное качество: 720p | 1080p | 4k
    quality: Mapped[str] = mapped_column(String(10), default="1080p")
    external_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(30), default="requested", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    title_rel: Mapped[Title] = relationship()


class Event(Base):
    __tablename__ = "events"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uuid4)
    request_id: Mapped[str] = mapped_column(ForeignKey("requests.id"), index=True)
    status: Mapped[str] = mapped_column(String(30))
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Rating(Base):
    """Оценка 0–10: фильм или сезон сериала.

    Ключ — tmdb_id + media_type + season, а не локальный title_id: оценка
    должна переживать удаление тайтла и работать для сезонов.
    """

    __tablename__ = "ratings"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "tmdb_id",
            "media_type",
            "season",
            name="uq_rating_subject",
        ),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uuid4)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    title_id: Mapped[str | None] = mapped_column(
        ForeignKey("titles.id"), index=True, nullable=True
    )
    tmdb_id: Mapped[int | None] = mapped_column(Integer, index=True, nullable=True)
    media_type: Mapped[str] = mapped_column(String(10), default="movie")
    season: Mapped[int] = mapped_column(Integer, default=0)
    value: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, onupdate=utcnow
    )


class RatingPrompt(Base):
    """Состояние попапа оценки после просмотра."""

    __tablename__ = "rating_prompts"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "tmdb_id",
            "media_type",
            "season",
            name="uq_rating_prompt",
        ),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uuid4)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    tmdb_id: Mapped[int] = mapped_column(Integer, index=True)
    media_type: Mapped[str] = mapped_column(String(10), default="movie")
    season: Mapped[int] = mapped_column(Integer, default=0)
    dismissed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    snoozed_until: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Notification(Base):
    """P1 — table exists, delivery behind FEATURE_NOTIFICATIONS."""

    __tablename__ = "notifications"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uuid4)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    type: Mapped[str] = mapped_column(String(40))
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    read_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class ApiCache(Base):
    __tablename__ = "api_cache"

    key: Mapped[str] = mapped_column(String(255), primary_key=True)
    service: Mapped[str] = mapped_column(String(40), index=True)
    value_json: Mapped[str] = mapped_column(Text)
    expires_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Setting(Base):
    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    value_json: Mapped[str] = mapped_column(Text)


class IndexerEvent(Base):
    """Агрегированная проблема индексатора/скачивания/импорта."""

    __tablename__ = "indexer_events"
    __table_args__ = (
        UniqueConstraint(
            "tmdb_id", "media_type", "stage", "reason_code",
            name="uq_indexer_event",
        ),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uuid4)
    tmdb_id: Mapped[int] = mapped_column(Integer, index=True)
    media_type: Mapped[str] = mapped_column(String(10), default="movie")
    title_name: Mapped[str] = mapped_column(String(300), default="")
    stage: Mapped[str] = mapped_column(String(20), default="search")
    reason_code: Mapped[str] = mapped_column(String(40), index=True)
    message: Mapped[str | None] = mapped_column(String(500), nullable=True)
    indexer: Mapped[str | None] = mapped_column(String(120), nullable=True)
    details_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    occurrences: Mapped[int] = mapped_column(Integer, default=1)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class PairingCode(Base):
    """Одноразовый код подключения нового устройства."""

    __tablename__ = "pairing_codes"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uuid4)
    code_hash: Mapped[str] = mapped_column(String(64), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    device_name: Mapped[str | None] = mapped_column(String(120), nullable=True)


class Device(Base):
    """Устройство с отдельными Basic-учётными данными."""

    __tablename__ = "devices"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(120))
    username: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    revoked: Mapped[bool] = mapped_column(Boolean, default=False)


class IndexerCheck(Base):
    """Результаты периодической проверки доступности индексатора."""

    __tablename__ = "indexer_checks"
    __table_args__ = (
        Index("ix_indexer_checks_lookup", "indexer", "checked_at"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uuid4)
    indexer: Mapped[str] = mapped_column(String(40), index=True)
    checked_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    ok: Mapped[bool] = mapped_column(Boolean, default=False)
    message: Mapped[str | None] = mapped_column(String(500), nullable=True)


class TitlePreview(Base):
    """Очередь и готовая нарезка превью-клипа тайтла (D-108).

    Заполняется ночным планировщиком из медиатеки Jellyfin; нарезает
    отдельный preview-процесс с ffmpeg (доступ к /media только у него).
    """

    __tablename__ = "title_previews"
    __table_args__ = (
        UniqueConstraint("tmdb_id", "media_type", name="uq_title_previews_tmdb"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uuid4)
    tmdb_id: Mapped[int] = mapped_column(Integer, index=True)
    media_type: Mapped[str] = mapped_column(String(16), default="movie")
    # pending | processing | ready | failed | evicted
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    # хэш манифеста из Jellyfin: какие файлы и метаданные участвуют в клипе
    source_key: Mapped[str] = mapped_column(String(64), default="")
    # пути и метаданные источников (Jellyfin-пути, до маппинга)
    manifest_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    # отпечаток реальных файлов (путь/размер/mtime), посчитан preview-процессом
    fingerprint: Mapped[str | None] = mapped_column(String(128), nullable=True)
    file_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    duration: Mapped[float | None] = mapped_column(Float, nullable=True)
    segments_count: Mapped[int] = mapped_column(Integer, default=0)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class PackDownload(Base):
    """Загрузка одного фильма из пака (трилогия/коллекция).

    Radarr такие релизы не берёт: ему нужен один фильм. Поэтому CinePick
    добавляет торрент на паузе, оставляет только файл нужного фильма и
    после загрузки отдаёт его Radarr через Manual Import.
    """

    __tablename__ = "pack_downloads"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uuid4)
    request_id: Mapped[str | None] = mapped_column(ForeignKey("requests.id"), nullable=True)
    title_id: Mapped[str] = mapped_column(ForeignKey("titles.id"), index=True)
    tmdb_id: Mapped[int] = mapped_column(Integer, index=True)
    torrent_hash: Mapped[str] = mapped_column(String(64), index=True)
    torrent_name: Mapped[str] = mapped_column(String(300), default="")
    indexer: Mapped[str] = mapped_column(String(100), default="")
    kind: Mapped[str] = mapped_column(String(20), default="pack")
    file_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    file_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="downloading")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(String(300), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
