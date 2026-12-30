import { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { ApiError, api } from "../api";
import TitleDiagnostics from "../components/TitleDiagnostics";
import RatingPromptModal from "../components/RatingPromptModal";
import MiniTitleCard from "../components/MiniTitleCard";
import StatusBadge from "../components/StatusBadge";
import TrailerModal from "../components/TrailerModal";
import TitlePreview from "../components/TitlePreview";
import WatchRing from "../components/WatchRing";
import SeriesStatus from "../components/SeriesStatus";
import { audioLabel } from "../audio";
import {
  nativeItemPlaybackAvailable,
  openJellyfinCard,
  playJellyfinStereoItem,
  playOrOpenJellyfin,
} from "../nativePlayer";
import { askPlaybackChoice } from "../playbackChoice";
import { subscribePlayerReturn } from "../playerReturn";
import type { SeasonOut } from "../types";
import {
  applyRequest,
  isQualityUpgrade,
  libraryQualityChoice,
  libraryQualityRank,
  useRequestTracking,
} from "../requests";
import type { RequestQuality } from "../requests";
import SeriesDownloadSection from "../components/SeriesDownloadSection";
import type {
  EpisodeOut,
  ReleaseOption,
  RequestPlan,
  SeriesFollow,
  SeriesSeasons,
  TitleDetail,
} from "../types";

function plural(count: number, one: string, few: string, many: string): string {
  const mod10 = count % 10;
  const mod100 = count % 100;
  if (mod10 === 1 && mod100 !== 11) return `${count} ${one}`;
  if (mod10 >= 2 && mod10 <= 4 && (mod100 < 12 || mod100 > 14)) return `${count} ${few}`;
  return `${count} ${many}`;
}

const SOURCE_LABELS: Record<string, string> = {
  "web-dl": "WEB-DL",
  webrip: "WEBRip",
  bluray: "Blu-ray",
  bdrip: "BDRip",
  brrip: "BDRip",
  bdremux: "BDRemux",
  remux: "REMUX",
  hdtv: "HDTV",
  dvdrip: "DVDRip",
  dvd: "DVD",
};

const TV_STATUS: Record<string, string> = {
  "Returning Series": "Продолжается",
  Ended: "Завершён",
  Canceled: "Отменён",
  "In Production": "В производстве",
  Planned: "Запланирован",
  Pilot: "Пилот",
};

function todayIso(): string {
  return new Intl.DateTimeFormat("sv-SE").format(new Date());
}

function formatDay(value: string | null | undefined): string | null {
  if (!value) return null;
  const date = new Date(`${value}T00:00:00`);
  if (Number.isNaN(date.getTime())) return null;
  return date.toLocaleDateString("ru-RU", { day: "numeric", month: "long", year: "numeric" });
}

function ReleaseMeta({
  item,
  speedLimit,
}: {
  item: ReleaseOption;
  speedLimit: number | null;
}) {
  const fields: [string, string][] = [
    ["Источник", item.indexer ?? "—"],
    ["Сеятели", item.seeders != null ? String(item.seeders) : "—"],
    ["Размер", item.size_human ?? "—"],
    [
      "Время",
      item.eta_human
        ? `${item.eta_human}${speedLimit ? ` при ${speedLimit} Мбит/с` : ""}`
        : "—",
    ],
    [
      "Кодек",
      [item.codec, item.bit_depth ? `${item.bit_depth} бит` : null]
        .filter(Boolean)
        .join(" · ") || "—",
    ],
    ["HDR", item.hdr ? "HDR / Dolby Vision" : "SDR"],
    [
      "Аудио",
      [item.audio_codec, item.audio_channels].filter(Boolean).join(" · ") || "—",
    ],
    [
      "Озвучка",
      item.audio_kind ?? (item.audio_language === "ru" ? "Русская" : "—"),
    ],
    ["Студия", item.studio ?? "—"],
    ["Субтитры", item.subtitles ?? "—"],
    ["Издание", item.edition?.length ? item.edition.join(" · ") : "—"],
    [
      "Качество источника",
      item.cam
        ? "Экранка"
        : (item.source && SOURCE_LABELS[item.source]) || item.source || "—",
    ],
  ];
  return (
    <dl className="release-grid">
      {fields.map(([label, value]) => (
        <div key={label}>
          <dt>{label}</dt>
          <dd>{value}</dd>
        </div>
      ))}
    </dl>
  );
}

interface TitlePageProps {
  onDetailLoaded?: (detail: TitleDetail) => void;
}

export default function TitlePage({ onDetailLoaded }: TitlePageProps = {}) {
  const { tmdbId = "" } = useParams();
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const [detail, setDetail] = useState<TitleDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notFound, setNotFound] = useState(false);
  const [toast, setToast] = useState<string | null>(null);
  const [trailerOpen, setTrailerOpen] = useState(false);
  const [plan, setPlan] = useState<RequestPlan | null>(null);
  const [quality, setQuality] = useState<RequestQuality>("1080p");
  const qualitySync = useRef("");
  const autoTrailer = searchParams.get("trailer") === "1";
  const mediaType: "movie" | "tv" =
    searchParams.get("type") === "tv" || searchParams.get("media_type") === "tv"
      ? "tv"
      : "movie";
  const [downloadBusy, setDownloadBusy] = useState(false);
  const [requestBusy, setRequestBusy] = useState(false);
  const [checkingRelease, setCheckingRelease] = useState(false);
  const [releaseBusy, setReleaseBusy] = useState<string | null>(null);
  const [seasonEpisodes, setSeasonEpisodes] = useState<Record<number, EpisodeOut[]>>({});
  const [seasonLoading, setSeasonLoading] = useState<number | null>(null);
  const [episodeBusy, setEpisodeBusy] = useState<string | null>(null);
  const [seriesFollow, setSeriesFollow] = useState<SeriesFollow | null>(null);
  const [seriesView, setSeriesView] = useState<SeriesSeasons | null>(null);
  const [seasonBusy, setSeasonBusy] = useState<number | null>(null);
  const [confirmSeason, setConfirmSeason] = useState<number | null>(null);
  const [openSeason, setOpenSeason] = useState<number | null>(null);
  const seasonEpisodesRef = useRef<Record<number, EpisodeOut[]>>({});
  const openSeasonRef = useRef<number | null>(null);
  const seriesSubmitRef = useRef<(() => Promise<boolean>) | null>(null);
  const registerSeriesSubmit = useCallback(
    (submit: (() => Promise<boolean>) | null) => {
      seriesSubmitRef.current = submit;
    },
    [],
  );
  const [episodeQueued, setEpisodeQueued] = useState<Record<string, boolean>>({});
  const { requests, track } = useRequestTracking();

  useEffect(() => {
    setDetail(null);
    setError(null);
    setNotFound(false);
    api
      .title(Number(tmdbId), mediaType)
      .then((next) => {
        setDetail(next);
        onDetailLoaded?.(next);
      })
      .catch((err) => {
        setNotFound(err instanceof ApiError && err.status === 404);
        setError(err.message || "Не удалось загрузить фильм");
      });
  }, [tmdbId, mediaType, onDetailLoaded]);

  // Карточка может прийти «быстрой» (partial): без состава, трейлеров и
  // рекомендаций, пока фон собирает полную версию. Перечитываем её сами —
  // данные появляются без ухода со страницы и повторного захода. Заодно
  // подхватываем результат фоновой проверки релиза.
  useEffect(() => {
    if (!detail) return;
    const partial = Boolean(detail.partial);
    const needsRelease =
      !detail.release && !detail.in_library && detail.release_status === "released";
    if (!partial && !needsRelease) return;
    let cancelled = false;
    let attempts = 0;
    let timer: number | undefined;
    const poll = async () => {
      attempts += 1;
      try {
        const next = await api.title(Number(tmdbId), mediaType);
        if (cancelled) return;
        setDetail(next);
        onDetailLoaded?.(next);
        const stillPartial = Boolean(next.partial);
        const stillNeedsRelease =
          !next.release && !next.in_library && next.release_status === "released";
        if ((!stillPartial && !stillNeedsRelease) || attempts >= 8) return;
        timer = window.setTimeout(poll, stillPartial ? 2000 : 5000);
      } catch {
        if (attempts >= 4) return;
        timer = window.setTimeout(poll, 5000);
      }
    };
    timer = window.setTimeout(poll, partial ? 1500 : 4000);
    return () => {
      cancelled = true;
      if (timer !== undefined) window.clearTimeout(timer);
    };
  }, [
    detail?.partial,
    detail?.release,
    detail?.release_status,
    detail?.in_library,
    tmdbId,
    mediaType,
    onDetailLoaded,
  ]);

  useEffect(() => {
    if (!detail) return;
    api
      .requestByTitle(detail.title_id)
      .then((list) => {
        const active = list.find((item) => item.status !== "available");
        if (active) track(active);
      })
      .catch(() => undefined);
  }, [detail?.title_id]);

  const mediaTypeValue = detail?.media_type;

  const reloadSeries = useCallback(async () => {
    if (mediaTypeValue !== "tv" || !detail) {
      setSeriesFollow(null);
      setSeriesView(null);
      return;
    }
    try {
      const list = await api.seriesFollows();
      const row = list.find((item) => item.tmdb_id === detail.tmdb_id) ?? null;
      setSeriesFollow(row);
      setSeriesView(row ? await api.seriesSeasons(detail.tmdb_id) : null);
    } catch {
      setSeriesFollow(null);
      setSeriesView(null);
    }
  }, [detail?.tmdb_id, mediaTypeValue]);

  useEffect(() => {
    void reloadSeries();
  }, [reloadSeries]);

  useEffect(() => {
    if (!seriesView) return;
    if (!["searching", "downloading"].includes(seriesView.state)) return;
    const timer = window.setTimeout(() => void reloadSeries(), 30000);
    return () => window.clearTimeout(timer);
  }, [seriesView, reloadSeries]);

  useEffect(() => {
    if (!detail) return;
    api
      .requestPlan(detail.media_type)
      .then(setPlan)
      .catch(() => setPlan(null));
  }, [detail?.media_type]);

  useEffect(() => {
    if (autoTrailer && detail && detail.trailer_candidates.length > 0) {
      setTrailerOpen(true);
    }
  }, [autoTrailer, detail]);

  useEffect(() => {
    if (!toast) return;
    const timer = window.setTimeout(() => setToast(null), 3500);
    return () => window.clearTimeout(timer);
  }, [toast]);

  const release = detail?.release ?? null;
  const releaseWarn =
    release?.audio_language === "other" || release?.state === "no_release";
  const releaseText = !release
    ? ""
    : release.audio_language === "other"
      ? `Русской озвучки нет — в индексаторах только оригинал${
          release.resolution ? ` (${release.resolution})` : ""
        }.`
      : release.state === "no_release"
        ? "Подходящий релиз в индексаторах не найден — заявка может остаться без загрузки."
        : release.state === "unavailable"
          ? "Проверка релиза в индексаторах недоступна."
          : release.state !== "ok"
            ? "Найден релиз, но русская озвучка не подтверждена."
            : `В индексаторах: ${release.resolution ?? "качество неизвестно"}${
              release.hdr ? " HDR" : ""
            } · ${
              release.audio_language === "ru"
                ? "русская озвучка"
                : "русская озвучка не подтверждена"
            }`;

  const request = detail ? requests[detail.title_id] : undefined;
  const displayed: TitleDetail | null = detail
    ? { ...detail, ...applyRequest(detail, request) }
    : null;

  const libraryQuality = displayed?.library_quality ?? null;
  const seriesUpgrade = Boolean(seriesView?.upgrade ?? seriesFollow?.upgrade);
  const activeRequestQuality =
    request &&
    ["requested", "searching", "downloading", "upgrading"].includes(request.status) &&
    request.quality
      ? (request.quality as RequestQuality)
      : null;
  const upgradeTarget =
    request?.quality ?? seriesView?.quality ?? seriesFollow?.quality ?? quality;
  const upgradeLibrary =
    libraryQuality ?? seriesView?.library_quality ?? seriesFollow?.library_quality ?? null;
  // Пока заявка активна, «лучше» считается от её целевого качества, а не
  // только от файла в медиатеке: иначе у заявки 720p нельзя выбрать 1080p.
  const upgradeBaseline =
    (libraryQualityRank(activeRequestQuality) ?? -1) >
    (libraryQualityRank(libraryQuality) ?? -1)
      ? activeRequestQuality
      : libraryQuality;
  const upgradeSelected = isQualityUpgrade(quality, upgradeBaseline);
  const inLibrary = Boolean(libraryQuality);

  useEffect(() => {
    if (!displayed || !libraryQuality) return;
    const key = `${displayed.title_id}:${libraryQuality}`;
    if (qualitySync.current === key) return;
    qualitySync.current = key;
    const choice = libraryQualityChoice(libraryQuality);
    if (choice) setQuality(choice);
  }, [displayed?.title_id, libraryQuality]);

  useEffect(() => {
    if (!activeRequestQuality) return;
    if (
      (libraryQualityRank(activeRequestQuality) ?? -1) >=
      (libraryQualityRank(libraryQuality) ?? -1)
    ) {
      setQuality(activeRequestQuality);
    }
  }, [displayed?.title_id, activeRequestQuality, libraryQuality]);

  useEffect(() => {
    seasonEpisodesRef.current = seasonEpisodes;
  }, [seasonEpisodes]);

  useEffect(() => {
    openSeasonRef.current = openSeason;
  }, [openSeason]);

  const loadSeason = async (seasonNumber: number) => {
    if (seasonEpisodes[seasonNumber] || seasonLoading === seasonNumber) return;
    setSeasonLoading(seasonNumber);
    try {
      const episodes = await api.season(Number(tmdbId), seasonNumber);
      setSeasonEpisodes((prev) => ({ ...prev, [seasonNumber]: episodes }));
    } catch {
      setSeasonEpisodes((prev) => ({ ...prev, [seasonNumber]: [] }));
    } finally {
      setSeasonLoading(null);
    }
  };

  // Возврат из плеера: перечитываем статусы серий, иначе кольца прогресса
  // остаются прежними до перезагрузки страницы.
  const refreshEpisodes = useCallback(async () => {
    if (!detail || detail.media_type !== "tv") return;
    const seasons = new Set<number>();
    if (openSeasonRef.current != null) seasons.add(openSeasonRef.current);
    for (const key of Object.keys(seasonEpisodesRef.current)) {
      const seasonNumber = Number(key);
      if (Number.isFinite(seasonNumber)) seasons.add(seasonNumber);
    }
    if (!seasons.size) return;
    const id = detail.tmdb_id;
    await Promise.all(
      [...seasons].map(async (seasonNumber) => {
        try {
          const episodes = await api.season(id, seasonNumber, true);
          setSeasonEpisodes((prev) => ({ ...prev, [seasonNumber]: episodes }));
        } catch {
          // тихо: обновимся при следующем возврате
        }
      }),
    );
  }, [detail?.tmdb_id, detail?.media_type]);

  useEffect(() => {
    if (detail?.media_type !== "tv") return;
    return subscribePlayerReturn(() => {
      void refreshEpisodes();
    });
  }, [detail?.media_type, detail?.tmdb_id, refreshEpisodes]);

  useEffect(() => {
    if (!detail || detail.media_type !== "tv" || !detail.seasons_detail?.length) return;
    const seasons = detail.seasons_detail.filter((season) => season.number > 0);
    const fallback = seasons[0]?.number ?? detail.seasons_detail[0].number;
    setSeasonEpisodes({});
    setOpenSeason(fallback);
    void loadSeason(fallback);
    api
      .seriesResume(detail.tmdb_id)
      .then((point) => {
        if (point?.season && point.season !== fallback) {
          setOpenSeason(point.season);
          void loadSeason(point.season);
        }
      })
      .catch(() => undefined);
  }, [detail?.title_id]);

  const requestEpisode = async (season: number, episode: number) => {
    const key = `${season}:${episode}`;
    setEpisodeBusy(key);
    try {
      await api.downloadEpisode(Number(tmdbId), season, episode, quality);
      setEpisodeQueued((prev) => ({ ...prev, [key]: true }));
      setToast(
        `Серия S${String(season).padStart(2, "0")}E${String(episode).padStart(2, "0")} добавлена в очередь`,
      );
    } catch (err) {
      setToast(
        err instanceof Error ? err.message : "Не удалось включить серию",
      );
    } finally {
      setEpisodeBusy(null);
    }
  };

  const toggleSeasonMonitor = async (season: number, monitored: boolean) => {
    setSeasonBusy(season);
    try {
      const updated = await api.setSeasonMonitor(
        Number(tmdbId),
        season,
        monitored,
      );
      setSeriesView(updated);
    } catch (err) {
      setToast(
        err instanceof Error ? err.message : "Не удалось изменить мониторинг",
      );
    } finally {
      setSeasonBusy(null);
    }
  };

  const removeSeasonFiles = async (season: number) => {
    setSeasonBusy(season);
    try {
      const result = await api.deleteSeriesSeason(Number(tmdbId), season);
      setConfirmSeason(null);
      await reloadSeries();
      setToast(
        result.deleted_files
          ? `Сезон ${season}: удалено файлов ${result.deleted_files}`
          : `Сезон ${season}: файлов не было`,
      );
    } catch (err) {
      setToast(
        err instanceof Error ? err.message : "Не удалось удалить сезон",
      );
    } finally {
      setSeasonBusy(null);
    }
  };

  const refreshRequest = async () => {
    if (!detail) return;
    try {
      const list = await api.requestByTitle(detail.title_id);
      const active = list.find((item) => item.title_id === detail.title_id);
      if (active) track(active);
    } catch {
      /* ignore */
    }
  };

  const toggleDownload = async () => {
    const dl = request?.download;
    if (!dl) return;
    setDownloadBusy(true);
    try {
      if (dl.paused) await api.startDownload(dl.id);
      else await api.stopDownload(dl.id);
      await refreshRequest();
    } catch (err) {
      setToast(err instanceof Error ? err.message : "Не удалось изменить загрузку");
    } finally {
      setDownloadBusy(false);
    }
  };

  const requestTitle = async () => {
    if (!displayed || requestBusy) return;
    setRequestBusy(true);
    try {
      // сериал запрашивается с выбранными сезонами — логика в блоке загрузки
      if (displayed.media_type === "tv" && seriesSubmitRef.current) {
        const ok = await seriesSubmitRef.current();
        if (ok) setToast(`Сериал «${displayed.title}» добавлен в Sonarr`);
        return;
      }
      const created = await api.createRequest(
        displayed.title_id,
        undefined,
        quality,
        upgradeSelected,
      );
      track(created);
      if (upgradeSelected) {
        qualitySync.current = "";
        setQuality(libraryQualityChoice(libraryQuality) ?? quality);
      }
      setToast(`Заявка на «${displayed.title}» создана`);
    } catch (err) {
      setToast(err instanceof Error ? err.message : "Не удалось создать заявку");
    } finally {
      setRequestBusy(false);
    }
  };

  const checkRelease = async () => {
    setCheckingRelease(true);
    try {
      await api.checkTitle(Number(tmdbId), mediaType);
      const next = await api.title(Number(tmdbId), mediaType);
      setDetail(next);
      onDetailLoaded?.(next);
      setToast("Проверка релиза выполнена");
    } catch (err) {
      setToast(err instanceof Error ? err.message : "Проверка не удалась");
    } finally {
      setCheckingRelease(false);
    }
  };

  const releaseKey = (title: string | null, indexer: string | null) =>
    `${title ?? ""}|${indexer ?? ""}`;

  const downloadRelease = async (
    title: string | null | undefined,
    indexer: string | null | undefined,
  ) => {
    if (!title) return;
    const key = releaseKey(title, indexer ?? null);
    setReleaseBusy(key);
    try {
      const result = await api.downloadRelease(Number(tmdbId), mediaType, {
        title,
        indexer: indexer ?? null,
      });
      setToast(
        result.direct
          ? "Релиз скачивается — файлы сразу попадут в медиатеку"
          : "Релиз добавлен в загрузку",
      );
      if (mediaType === "tv") await reloadSeries();
    } catch (err) {
      setToast(
        err instanceof Error ? err.message : "Не удалось скачать релиз",
      );
    } finally {
      setReleaseBusy(null);
    }
  };

  if (error) {
    return (
      <div className="page-center">
        <h2>{notFound ? "Фильм не найден" : "TMDb недоступен"}</h2>
        <p className="form-error">{error}</p>
        <button className="btn btn-primary" onClick={() => navigate("/")}>
          На главную
        </button>
      </div>
    );
  }

  if (!displayed) {
    return (
      <div className="title-page">
        <div className="title-layout title-skeleton" aria-busy="true">
          <div className="title-poster skeleton-block" />
          <div className="title-info">
            <span className="skeleton-line skeleton-line-sm" />
            <span className="skeleton-line skeleton-line-lg" />
            <span className="skeleton-line skeleton-line-md" />
            <span className="skeleton-line skeleton-line-full" />
            <span className="skeleton-line skeleton-line-full" />
            <span className="skeleton-line skeleton-line-short" />
            <div className="skeleton-actions">
              <span className="skeleton-button" />
              <span className="skeleton-button" />
            </div>
          </div>
        </div>
        <p className="muted skeleton-hint">Загружаем карточку из TMDb…</p>
      </div>
    );
  }

  // Сезоны показываем как в Sonarr, если разбивка расходится с TMDb:
  // аниме TMDb часто склеивает курсы в один сезон, а Sonarr делит по годам.
  const sonarrSeasons = (seriesView?.seasons ?? []).filter((item) => item.season > 0);
  const tmdbSeasons = (displayed.seasons_detail ?? []).filter((item) => item.number > 0);
  const numberingDiffers =
    sonarrSeasons.length > 0 &&
    (sonarrSeasons.length !== tmdbSeasons.length ||
      sonarrSeasons.some((season) => {
        const tmdbSeason = tmdbSeasons.find((item) => item.number === season.season);
        if (!tmdbSeason) return true;
        const tmdbCount = tmdbSeason.episodes ?? 0;
        return season.episodes > 0 && tmdbCount > 0 && season.episodes !== tmdbCount;
      }));
  const seasonTabs: SeasonOut[] = numberingDiffers
    ? sonarrSeasons.map((season) => ({
        number: season.season,
        name: `Сезон ${season.season}`,
        episodes: season.episodes,
        air_date: null,
      }))
    : tmdbSeasons;

  // при расхождении нумерации шапка тоже считает по Sonarr, иначе сверху
  // «1 сезон · 25 серий», а ниже три сезона
  const headerSeasons = numberingDiffers ? sonarrSeasons.length : displayed.seasons;
  const headerEpisodes = numberingDiffers
    ? sonarrSeasons.reduce((sum, season) => sum + (season.episodes || 0), 0)
    : displayed.episodes;

  const posterUrl = displayed.poster_url;
  const firstTrailer = displayed.trailer_candidates[0] ?? null;
  const hasRussian = displayed.trailer_candidates.some((item) => item.language === "ru");
  const languageCounts = new Map<string, number>();
  for (const trailer of displayed.trailer_candidates) {
    const language = (trailer.language ?? "?").toUpperCase();
    languageCounts.set(language, (languageCounts.get(language) ?? 0) + 1);
  }
  const activeRequest =
    displayed.request_state === "requested" ||
    displayed.request_state === "downloading" ||
    displayed.request_state === "upgrading";
  const canRequest =
    displayed.action === "request" ||
    displayed.action === "request_upgrade" ||
    upgradeSelected;

  return (
    <div className="title-page">
      <RatingPromptModal tmdbId={Number(tmdbId)} mediaType={mediaType} />
      {displayed.preview_url && (
        <TitlePreview src={displayed.preview_url} title={displayed.title} />
      )}
      <button className="btn btn-ghost title-back" onClick={() => navigate(-1)}>
        ← Назад
      </button>

      <div className="title-layout">
        <div className="title-poster">
          {posterUrl ? (
            <img
              src={posterUrl}
              alt={displayed.title}
              onError={(event) => {
                const image = event.currentTarget;
                if (image.dataset.retried) return;
                image.dataset.retried = "1";
                image.src = `${posterUrl}${posterUrl.includes("?") ? "&" : "?"}retry=1`;
              }}
            />
          ) : (
            <div className="poster-empty">{displayed.title.slice(0, 1)}</div>
          )}
        </div>

        <div className="title-info">
          <p className="eyebrow">
            {displayed.availability === "in_cinemas"
              ? "В прокате"
              : displayed.availability === "announced" || displayed.availability === "tba"
                ? "Дата релиза не объявлена"
                : displayed.release_status === "released"
                  ? "Вышел"
                  : "Ещё не вышел"}{" "}
            · TMDb
          </p>
          <h1>{displayed.title}</h1>
          {displayed.original_title && displayed.original_title !== displayed.title && (
            <p className="title-original">{displayed.original_title}</p>
          )}

          <div className="title-meta">
            {displayed.year && <span>{displayed.year}</span>}
            {displayed.runtime && <span>{displayed.runtime} мин</span>}
            {displayed.rating != null && (
              <span className="rating-inline">★ {displayed.rating.toFixed(1)}</span>
            )}
            {displayed.media_type === "tv" && !!headerSeasons && (
              <span>{plural(headerSeasons, "сезон", "сезона", "сезонов")}</span>
            )}
            {displayed.media_type === "tv" && !!headerEpisodes && (
              <span>{plural(headerEpisodes, "серия", "серии", "серий")}</span>
            )}
            {request?.status === "upgrading" || seriesUpgrade ? (
              <span className="badge badge-library_low_quality">
                {upgradeLibrary ? `${upgradeLibrary} · ` : ""}
                ищем {upgradeTarget === "4k" ? "4K" : upgradeTarget}
              </span>
            ) : request?.download?.paused ? (
              <span className="badge badge-downloading">На паузе</span>
            ) : (
              <StatusBadge status={displayed.status} warning={displayed.warning} />
            )}
            {displayed.library_quality &&
              !seriesUpgrade &&
              request?.status !== "upgrading" && (
                <span className="badge badge-quality">{displayed.library_quality}</span>
              )}
            {displayed.audio_tracks?.slice(0, 3).map((track, index) => (
              <span className="badge badge-lang" key={`${track.language}-${index}`}>
                {audioLabel(track)}
              </span>
            ))}
          </div>

          {displayed.genres.length > 0 && (
            <div className="title-genres">
              {displayed.genres.map((genre) => (
                <span key={genre.id} className="genre-chip">
                  {genre.name}
                </span>
              ))}
            </div>
          )}

          {displayed.media_type === "tv" && (
            <p className="title-episodes muted">
              {displayed.tv_status
                ? TV_STATUS[displayed.tv_status] ?? displayed.tv_status
                : ""}
              {displayed.next_air_date
                ? ` · следующая серия ${formatDay(displayed.next_air_date)}${
                    displayed.next_episode_label ? ` (${displayed.next_episode_label})` : ""
                  }`
                : displayed.last_air_date
                  ? ` · последняя серия ${formatDay(displayed.last_air_date)}`
                  : ""}
            </p>
          )}

          <p className="title-overview">
            {displayed.overview || "Описание пока недоступно."}
          </p>

          {displayed.warning && <p className="notice">{displayed.warning}</p>}
          {!inLibrary && (
            <TitleDiagnostics tmdbId={Number(tmdbId)} mediaType={mediaType} />
          )}

          {activeRequest && (
            <div className="request-progress title-progress">
              <div className="workflow">
                {[
                  [
                    "Запрошено",
                    ["requested", "searching", "downloading", "upgrading", "available"],
                  ],
                  ["Поиск", ["searching", "downloading", "upgrading", "available"]],
                  ["Скачивание", ["downloading", "upgrading", "available"]],
                  ["Улучшение", ["upgrading", "available"]],
                  ["В библиотеке", ["available"]],
                ].map(([label, states]) => {
                  const active = (states as string[]).includes(displayed.request_state || "");
                  return (
                    <span key={label as string} className={`workflow-step ${active ? "active" : ""}`}>
                      {label as string}
                    </span>
                  );
                })}
              </div>
              {(() => {
                const dl = request?.download;
                if (request?.waiting_release && !dl) {
                  const cinemas = request.in_cinemas
                    ? new Date(request.in_cinemas).toLocaleDateString("ru-RU", {
                        day: "numeric",
                        month: "long",
                      })
                    : null;
                  const digital = request.digital_release
                    ? new Date(request.digital_release).toLocaleDateString("ru-RU", {
                        day: "numeric",
                        month: "long",
                        year: "numeric",
                      })
                    : null;
                  return (
                    <div className="request-waiting">
                      <span className="badge badge-upcoming">Ждём релиз</span>
                      {cinemas && <span>в прокате с {cinemas}</span>}
                      {digital && <span>цифровой релиз {digital}</span>}
                      {!digital && (
                        <span className="muted">цифровая дата не объявлена</span>
                      )}
                    </div>
                  );
                }
                const percent = Math.round(
                  (dl?.progress ?? request?.progress ?? 0.15) * 100,
                );
                return (
                  <>
                    <div className="progress-bar">
                      <div className="progress-fill" style={{ width: `${percent}%` }} />
                    </div>
                    <div className="request-progress-meta">
                      <span>{percent}%</span>
                      {dl?.size_human && (
                        <span>
                          {dl.done_human} из {dl.size_human}
                        </span>
                      )}
                      {dl?.paused && <span>на паузе</span>}
                      {dl?.speed_human && <span>{dl.speed_human}</span>}
                      {dl?.eta_human && <span>осталось {dl.eta_human}</span>}
                      {dl?.source && <span>{dl.source}</span>}
                      {!dl && displayed.request_state === "upgrading" && (
                        <span>
                          ищем {request?.quality === "4k" ? "4K" : request?.quality}
                        </span>
                      )}
                      {!dl &&
                        !["downloading", "upgrading"].includes(
                          displayed.request_state || "",
                        ) && <span>заявка в очереди</span>}
                      {dl && (
                        <button
                          type="button"
                          className="btn btn-ghost btn-small"
                          onClick={toggleDownload}
                          disabled={downloadBusy}
                        >
                          {downloadBusy ? "…" : dl.paused ? "Продолжить" : "Пауза"}
                        </button>
                      )}
                    </div>
                  </>
                );
              })()}
            </div>
          )}

          {(displayed.directors.length > 0 || displayed.producers.length > 0) && (
            <div className="title-crew">
              {displayed.directors.length > 0 && (
                <div className="crew-line">
                  <span className="crew-label">Режиссёр</span>
                  {displayed.directors.map((person) => (
                    <button
                      key={person.id}
                      type="button"
                      className="person-link"
                      onClick={() => navigate(`/person/${person.id}`)}
                    >
                      {person.name}
                    </button>
                  ))}
                </div>
              )}
              {displayed.producers.length > 0 && (
                <div className="crew-line">
                  <span className="crew-label">Продюсеры</span>
                  {displayed.producers.map((person) => (
                    <button
                      key={person.id}
                      type="button"
                      className="person-link"
                      onClick={() => navigate(`/person/${person.id}`)}
                    >
                      {person.name}
                    </button>
                  ))}
                </div>
              )}
            </div>
          )}

          {displayed.media_type === "tv" && seriesFollow && seriesView && (
            <SeriesStatus view={seriesView} />
          )}

          <div className="title-actions">
            {!!displayed.jellyfin_url && !upgradeSelected && (
                displayed.jellyfin_item_id && nativeItemPlaybackAvailable() ? (
                  <button
                    className="btn btn-primary btn-large"
                    onClick={() =>
                      askPlaybackChoice(displayed.title, (choice) => {
                        if (choice === "jellyfin") {
                          openJellyfinCard(displayed.jellyfin_url as string);
                          return;
                        }
                        if (choice === "cinepick-pcm") {
                          playJellyfinStereoItem(
                            displayed.jellyfin_item_id as string,
                          );
                          return;
                        }
                        playOrOpenJellyfin(
                          displayed.jellyfin_item_id as string,
                          displayed.title,
                          displayed.jellyfin_url,
                        );
                      })
                    }
                  >
                    Включить
                  </button>
                ) : (
                  <a
                    className="btn btn-primary btn-large"
                    href={displayed.jellyfin_url}
                  >
                    Включить
                  </a>
                )
              )}
            {displayed.action === "play" && !displayed.jellyfin_url && (
              <button className="btn btn-primary btn-large" disabled>
                Включить
              </button>
            )}
            {(displayed.action === "request" || upgradeSelected) &&
              !(displayed.media_type === "tv" && seriesFollow) && (
                <button
                  className="btn btn-primary btn-large"
                  onClick={requestTitle}
                  disabled={requestBusy}
                  aria-busy={requestBusy || undefined}
                >
                  {requestBusy
                    ? "Запрашиваю…"
                    : upgradeSelected
                      ? "Запросить лучшее"
                      : "Запросить"}
                </button>
              )}
            {displayed.action === "watch_status" && (
              <button className="btn btn-ghost btn-large" disabled>
                Заявка в работе
              </button>
            )}
            {displayed.action === "remind" && (
              <button className="btn btn-ghost btn-large" onClick={() => setToast("Напомним, когда появится релиз")}>
                Напомнить
              </button>
            )}
            <button
              className="btn btn-ghost btn-large"
              onClick={() => setTrailerOpen(true)}
              disabled={!firstTrailer}
              title={!firstTrailer ? "TMDb не вернул роликов" : undefined}
            >
              {firstTrailer
                ? `Смотреть трейлер · ${(firstTrailer.language ?? "?").toUpperCase()}`
                : "Трейлера нет"}
            </button>
            {displayed.release_status === "released" && !inLibrary && (
              <button
                className="btn btn-ghost btn-large"
                onClick={checkRelease}
                disabled={checkingRelease}
                title="Обойти кэш и проверить индексаторы для этого тайтла"
              >
                {checkingRelease ? "Проверяем…" : "Проверить сейчас"}
              </button>
            )}
          </div>

          {displayed.media_type === "tv" && (
            <SeriesDownloadSection
              tmdbId={displayed.tmdb_id}
              seasons={displayed.seasons_detail ?? []}
              qualities={plan?.qualities ?? []}
              quality={quality}
              follow={seriesFollow}
              view={seriesView}
              onQualityChange={setQuality}
              onChanged={reloadSeries}
              onRegister={registerSeriesSubmit}
            />
          )}

          {release && !displayed.availability && release.title && (
            <div className="release-card">
              <div className="release-card-head">
                <span className="eyebrow">Найденный релиз</span>
                {release.cam && <span className="badge badge-danger">Экранка</span>}
                {release.audio_language === "other" && (
                  <span className="badge badge-warning">Без русской озвучки</span>
                )}
              </div>
              <p className="release-card-title">{release.title}</p>
              <ReleaseMeta item={release} speedLimit={release.speed_limit_mbps} />
              {displayed.media_type === "tv" && !inLibrary && !release.cam && (
                <div className="release-actions">
                  <button
                    type="button"
                    className="btn btn-primary btn-small"
                    disabled={
                      releaseBusy ===
                      releaseKey(release.title, release.indexer ?? null)
                    }
                    onClick={() =>
                      void downloadRelease(release.title, release.indexer)
                    }
                  >
                    {releaseBusy ===
                    releaseKey(release.title, release.indexer ?? null)
                      ? "Добавляем…"
                      : "Скачать этот релиз"}
                  </button>
                </div>
              )}
              {(release.releases?.length ?? 0) > 1 && (
                <details className="release-more">
                  <summary>
                    Ещё {release.releases.length - 1} из{" "}
                    {new Set(release.releases.map((item) => item.indexer).filter(Boolean)).size}
                    {" "}индексаторов
                  </summary>
                  <div className="release-options">
                    {release.releases.slice(1).map((option, index) => (
                      <div
                        className={`release-option${option.cam ? " release-option-cam" : ""}`}
                        key={`${option.title}-${index}`}
                      >
                        <p className="release-card-title">{option.title}</p>
                        <ReleaseMeta
                          item={option}
                          speedLimit={release.speed_limit_mbps}
                        />
                        {displayed.media_type === "tv" &&
                          !inLibrary &&
                          !option.cam && (
                            <div className="release-actions">
                              <button
                                type="button"
                                className="btn btn-primary btn-small"
                                disabled={
                                  releaseBusy ===
                                  releaseKey(option.title, option.indexer)
                                }
                                onClick={() =>
                                  void downloadRelease(option.title, option.indexer)
                                }
                              >
                                {releaseBusy ===
                                releaseKey(option.title, option.indexer)
                                  ? "Добавляем…"
                                  : "Скачать этот релиз"}
                              </button>
                            </div>
                          )}
                      </div>
                    ))}
                  </div>
                </details>
              )}
            </div>
          )}

          {releaseText && !displayed.availability && !release?.title && (
            <p className={`release-note${releaseWarn ? " release-note-warn" : ""}`}>
              {releaseText}
            </p>
          )}

          {displayed.media_type === "movie" &&
            (canRequest || inLibrary || activeRequest) &&
            plan &&
            plan.qualities.length > 0 && (
            <div className="quality-choice">
              <span className="field-label">Качество</span>
              <div className="chips">
                {plan.qualities.map((option) => (
                  <button
                    key={option.id}
                    type="button"
                    className={`chip ${quality === option.id ? "selected" : ""}`}
                    onClick={() => setQuality(option.id as RequestQuality)}
                  >
                    {option.label}
                    <span className="muted"> {option.profile}</span>
                  </button>
                ))}
              </div>
            </div>
          )}

          {canRequest && plan && (
            <div className="request-plan">
              <span>
                Качество: <strong>{plan.qualities.find((q) => q.id === quality)?.profile ?? plan.quality}</strong>
              </span>
              {plan.audio && <span>{plan.audio}</span>}
              <span>
                Источники:{" "}
                {plan.indexers.length ? plan.indexers.join(", ") : "индексаторы Prowlarr"}
              </span>
              <span>
                Сервис:{" "}
                {plan.target === "jellyseerr"
                  ? "Jellyseerr"
                  : plan.target === "radarr"
                    ? "Radarr"
                    : "Sonarr"}
              </span>
            </div>
          )}

          <p className="hint title-trailers">
            {displayed.trailer_candidates.length
              ? `Доступные ролики: ${[...languageCounts.entries()]
                  .map(([language, count]) => `${language} × ${count}`)
                  .join(" · ")}`
              : "TMDb не вернул трейлеров для этого фильма."}
            {firstTrailer && !hasRussian ? " · русского трейлера нет" : ""}
          </p>
        </div>
      </div>

          {displayed.cast.length > 0 && (
            <section className="title-section">
              <h2>В ролях</h2>
              <div
                className={`cast-row ${
                  displayed.cast.length > 10 ? "cast-row-scroll" : "cast-row-fill"
                }`}
              >
                {displayed.cast.map((member) => (
                  <button
                    type="button"
                    className="cast-card"
                    key={`${member.id}-${member.name}`}
                    onClick={() => member.id && navigate(`/person/${member.id}`)}
                    disabled={!member.id}
                  >
                    {member.profile_url ? (
                      <img className="cast-photo" src={member.profile_url} alt={member.name} />
                    ) : (
                      <span className="cast-photo cast-initial">{member.name.slice(0, 1)}</span>
                    )}
                    <span className="cast-name">{member.name}</span>
                    {member.character && <span className="cast-role">{member.character}</span>}
                  </button>
                ))}
              </div>
            </section>
          )}

      {displayed.collection && displayed.collection.parts.length > 0 && (
        <section className="title-section">
          <h2>Из серии «{displayed.collection.name}»</h2>
          <div className="title-grid">
            {displayed.collection.parts.map((part) => (
              <MiniTitleCard
                key={part.title_id}
                card={part}
                onClick={(id, mediaType) => navigate(`/title/${id}?type=${mediaType}`)}
              />
            ))}
          </div>
        </section>
      )}

      {displayed.media_type === "tv" && seasonTabs.length > 0 && (
        <section className="title-section">
          <h2>Сезоны</h2>
          <div className="season-list">
            {seasonTabs.map((season) => {
              const episodes = seasonEpisodes[season.number];
              const inLibrary =
                episodes?.filter((episode) => episode.in_library).length ?? 0;
              const info = seriesView?.seasons.find(
                (item) => item.season === season.number,
              );
              return (
                <details
                  key={season.number}
                  className="season"
                  open={season.number === openSeason}
                  onToggle={(event) => {
                    if (event.currentTarget.open) {
                      setOpenSeason(season.number);
                      void loadSeason(season.number);
                    }
                  }}
                >
                  <summary>
                    <input
                      type="checkbox"
                      className="season-monitor"
                      checked={info?.monitored ?? false}
                      disabled={!seriesFollow || seasonBusy === season.number}
                      title={
                        seriesFollow
                          ? "Следить за сезоном: мониторинг и поиск"
                          : "Сначала запросите сериал"
                      }
                      onClick={(event) => event.stopPropagation()}
                      onChange={(event) => {
                        void toggleSeasonMonitor(
                          season.number,
                          event.target.checked,
                        );
                      }}
                    />
                    <strong>{season.name || `Сезон ${season.number}`}</strong>
                    <span className="muted">
                      {info?.episodes
                        ? plural(info.episodes, "серия", "серии", "серий")
                        : season.episodes
                          ? plural(season.episodes, "серия", "серии", "серий")
                          : ""}
                      {season.air_date ? ` · ${formatDay(season.air_date)}` : ""}
                      {info?.episodes
                        ? ` · ${info.with_file} из ${info.episodes} в медиатеке`
                        : episodes?.length
                          ? ` · ${inLibrary} из ${episodes.length} в медиатеке`
                          : ""}
                    </span>
                    {seriesFollow && (info?.with_file ?? 0) > 0 && (
                      <button
                        type="button"
                        className="btn btn-ghost btn-small"
                        onClick={(event) => {
                          event.preventDefault();
                          setConfirmSeason(season.number);
                        }}
                        disabled={seasonBusy === season.number}
                      >
                        Удалить файлы
                      </button>
                    )}
                  </summary>
                  {seasonLoading === season.number && !episodes && (
                    <p className="muted season-loading">Загружаем серии…</p>
                  )}
                  {episodes && (
                    <ul className="episode-list">
                      {episodes.map((episode) => {
                        const key = `${season.number}:${episode.number}`;
                        const aired =
                          !episode.air_date || episode.air_date <= todayIso();
                        return (
                          <li
                            key={episode.number}
                            className={`episode-row${episode.watched ? " is-watched" : ""}`}
                          >
                            <WatchRing
                              watched={episode.watched}
                              progress={episode.progress}
                            />
                            <span className="episode-code">
                              S{season.number}E{episode.number}
                            </span>
                            <span className="episode-name">
                              {episode.name || "Без названия"}
                            </span>
                            <span
                              className={`episode-library${episode.in_library ? " in-library" : ""}`}
                            >
                              {episode.in_library ? "В медиатеке" : "Нет файла"}
                            </span>
                            <span className="episode-date muted">
                              {formatDay(episode.air_date) ?? "дата неизвестна"}
                            </span>
                            {episode.in_library && episode.jellyfin_url ? (
                              episode.item_id && nativeItemPlaybackAvailable() ? (
                                <button
                                  className="btn btn-ghost episode-download"
                                  onClick={() =>
                                    askPlaybackChoice(
                                      episode.name ?? displayed.title,
                                      (choice) => {
                                        if (choice === "jellyfin") {
                                          window.location.assign(episode.jellyfin_url as string);
                                          return;
                                        }
                                        if (choice === "cinepick-pcm") {
                                          playJellyfinStereoItem(
                                            episode.item_id as string,
                                          );
                                          return;
                                        }
                                        playOrOpenJellyfin(
                                          episode.item_id as string,
                                          episode.name ?? "Эпизод",
                                          episode.jellyfin_url,
                                        );
                                      },
                                    )
                                  }
                                >
                                  Смотреть
                                </button>
                              ) : (
                                <a
                                  className="btn btn-ghost episode-download"
                                  href={episode.jellyfin_url}
                                  title={
                                    episode.item_id
                                      ? undefined
                                      : "Эпизод без номера сезона в Jellyfin — откроется карточка сериала"
                                  }
                                >
                                  {episode.item_id ? "Смотреть" : "Открыть сериал"}
                                </a>
                              )
                            ) : !episode.in_library && aired ? (
                              <button
                                className="btn btn-ghost episode-download"
                                disabled={
                                  episodeBusy === key || episodeQueued[key]
                                }
                                onClick={() =>
                                  requestEpisode(season.number, episode.number)
                                }
                              >
                                {episodeQueued[key]
                                  ? "В очереди"
                                  : episodeBusy === key
                                    ? "…"
                                    : "Скачать"}
                              </button>
                            ) : null}
                          </li>
                        );
                      })}
                    </ul>
                  )}
                </details>
              );
            })}
          </div>

          {confirmSeason != null && (
            <div className="series-confirm">
              <p>
                Удалить файлы сезона {confirmSeason}? Мониторинг будет снят,
                сезон больше не скачается. Новые серии продолжат приходить.
              </p>
              <div className="settings-actions">
                <button
                  className="btn btn-ghost"
                  onClick={() => setConfirmSeason(null)}
                >
                  Отмена
                </button>
                <button
                  className="btn btn-primary"
                  onClick={() => removeSeasonFiles(confirmSeason)}
                >
                  Удалить
                </button>
              </div>
            </div>
          )}
        </section>
      )}

      {displayed.universe && displayed.universe.parts.length > 0 && (
        <section className="title-section">
          <h2>Вселенная {displayed.universe.name}</h2>
          <div className="title-grid">
            {displayed.universe.parts.map((part) => (
              <MiniTitleCard
                key={part.title_id}
                card={part}
                onClick={(id, mediaType) => navigate(`/title/${id}?type=${mediaType}`)}
              />
            ))}
          </div>
        </section>
      )}

      {displayed.recommendations.length > 0 && (
        <section className="title-section">
          <h2>Похоже на «{displayed.title}»</h2>
          <div className="title-grid">
            {displayed.recommendations.map((card) => (
              <MiniTitleCard
                key={card.title_id}
                card={card}
                onClick={(id, mediaType) => navigate(`/title/${id}?type=${mediaType}`)}
              />
            ))}
          </div>
        </section>
      )}

      {toast && <div className="toast">{toast}</div>}
      {trailerOpen && (
        <TrailerModal
          card={displayed}
          trailers={displayed.trailer_candidates}
          onClose={() => setTrailerOpen(false)}
        />
      )}
    </div>
  );
}
