import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api";
import TvPlayer from "../components/TvPlayer";
import type {
  IptvChannel,
  IptvGuide,
  IptvProbe,
  IptvSettings,
  IptvStream,
} from "../types";
import { permissionBadge, qualityLabel } from "../tvQuality";
import ChannelLogo from "../components/ChannelLogo";

type Tab = "channels" | "favorites" | "guide";

function GuideSkeleton() {
  return (
    <div className="tv-guide-scroll" aria-hidden="true">
      <div className="tv-guide-inner tv-guide-skeleton">
        <div className="tv-guide-ruler">
          <span className="tv-guide-corner" />
          <div className="tv-guide-hours tv-guide-hours-skeleton">
            {[0, 20, 40, 60, 80].map((left) => (
              <span
                key={left}
                className="skeleton-line"
                style={{ left: `${left}%` }}
              />
            ))}
          </div>
        </div>
        <div className="tv-guide-skeleton-rows">
          {Array.from({ length: 3 }).map((_, row) => (
            <div className="tv-guide-skeleton-row skeleton-block" key={row} />
          ))}
        </div>
      </div>
    </div>
  );
}

function ChannelSkeleton() {
  return (
    <div className="tv-card tv-card-skeleton" aria-hidden="true">
      <span className="tv-logo skeleton-block" />
      <span className="tv-card-body">
        <span className="skeleton-line" style={{ width: "70%", height: 15 }} />
        <span className="skeleton-line" style={{ width: "45%", height: 12 }} />
        <span className="skeleton-line" style={{ width: "90%", height: 12 }} />
        <span className="skeleton-line" style={{ width: "100%", height: 6 }} />
        <span className="skeleton-line" style={{ width: "60%", height: 12 }} />
      </span>
    </div>
  );
}

const WINDOW_BEFORE_MS = 30 * 60_000;
const DAY_MS = 86_400_000;
// на экране одновременно видно 2,5 часа программы
const VISIBLE_HOURS = 2.5;
const NAME_COL_PX = 240;
const FAVORITES_KEY = "kinorio.iptv.favorites";

function mskToday(): string {
  return new Intl.DateTimeFormat("sv-SE", { timeZone: "Europe/Moscow" }).format(
    new Date(),
  );
}

function mskTime(value: string): string {
  return new Date(value).toLocaleTimeString("ru-RU", {
    hour: "2-digit",
    minute: "2-digit",
    timeZone: "Europe/Moscow",
  });
}

function progress(program: { start: string; stop: string }): number {
  const start = new Date(program.start).getTime();
  const stop = new Date(program.stop).getTime();
  if (!start || stop <= start) return 0;
  return Math.max(0, Math.min(1, (Date.now() - start) / (stop - start)));
}

function loadFavorites(): string[] {
  try {
    const raw = localStorage.getItem(FAVORITES_KEY);
    const parsed = raw ? JSON.parse(raw) : [];
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

export default function TvPage() {
  const [tab, setTab] = useState<Tab>("channels");
  const [channels, setChannels] = useState<IptvChannel[]>([]);
  const [guide, setGuide] = useState<IptvGuide | null>(null);
  const [guideLimit, setGuideLimit] = useState(12);
  const [settings, setSettings] = useState<IptvSettings | null>(null);
  const [date, setDate] = useState(mskToday());
  const [query, setQuery] = useState("");
  const [favorites, setFavorites] = useState<string[]>(loadFavorites);
  const [loading, setLoading] = useState(true);
  const [guideLoading, setGuideLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [now, setNow] = useState(() => Date.now());
  const [limit, setLimit] = useState(18);
  const [loadingMore, setLoadingMore] = useState(false);
  const moreRef = useRef<HTMLDivElement>(null);
  const guideScrollRef = useRef<HTMLDivElement>(null);
  const [guideWidth, setGuideWidth] = useState(0);

  useEffect(() => {
    api.iptvSettings().then(setSettings).catch(() => setSettings(null));
    api
      .iptvChannels()
      .then(setChannels)
      .catch((err) => setError(err.message || "Каналы недоступны"))
      .finally(() => setLoading(false));
  }, []);

  useEffect(() => {
    setLimit(18);
  }, [tab, query]);

  useEffect(() => {
    if (tab !== "guide") return;
    const timer = window.setInterval(() => setNow(Date.now()), 60_000);
    return () => window.clearInterval(timer);
  }, [tab]);

  useEffect(() => {
    if (tab !== "guide") return;
    setGuideLimit(12);
    setGuide(null);
    setGuideLoading(true);
    api
      .iptvGuide(date)
      .then(setGuide)
      .catch((err) => setError(err.message || "Программа недоступна"))
      .finally(() => setGuideLoading(false));
  }, [tab, date]);

  // открытие канала: если помечен недоступным — перепроверяем вживую,
  // чтобы список не держал ложный статус до следующего прохода
  const openChannel = (id: string) => {
    setActiveId(id);
    const channel = channels.find((item) => item.id === id);
    if (!channel || channel.availability !== "offline") return;
    void Promise.all(
      channel.streams.map(async (stream) => {
        try {
          const probe = await api.iptvProbe(stream.url, true);
          return { stream, probe };
        } catch {
          return null;
        }
      }),
    ).then((results) => {
      const best = results
        .filter((item): item is { stream: IptvStream; probe: IptvProbe } => !!item && item.probe.ok)
        .sort(
          (left, right) =>
            (right.probe.height ?? 0) - (left.probe.height ?? 0),
        )[0];
      if (!best) return;
      setChannels((prev) =>
        prev.map((item) =>
          item.id === id
            ? {
                ...item,
                availability: "online",
                url: best.stream.url,
                format: best.probe.format === "dash" ? "dash" : "hls",
                quality: best.probe.quality,
                bitrate: best.probe.bitrate,
                streams: item.streams.map((stream) =>
                  stream.url === best.stream.url
                    ? {
                        ...stream,
                        availability: "online" as const,
                        resolution: best.probe.quality,
                        height: best.probe.height,
                        bitrate: best.probe.bitrate,
                      }
                    : stream,
                ),
              }
            : item,
        ),
      );
    });
  };

  const toggleFavorite = (id: string) => {
    setFavorites((prev) => {
      const next = prev.includes(id) ? prev.filter((item) => item !== id) : [...prev, id];
      localStorage.setItem(FAVORITES_KEY, JSON.stringify(next));
      return next;
    });
  };

  const visible = useMemo(() => {
    const search = query.trim().toLowerCase();
    return channels.filter((channel) => {
      if (tab === "favorites" && !favorites.includes(channel.id)) return false;
      if (!search) return true;
      return (
        channel.name.toLowerCase().includes(search) ||
        (channel.group || "").toLowerCase().includes(search)
      );
    });
  }, [channels, query, tab, favorites]);

  const ordered = useMemo(() => {
    // каналы одной группы держим подряд: иначе подгрузка добавляет карточки
    // в уже показанную группу выше экрана и страница прыгает
    const firstSeen = new Map<string, number>();
    visible.forEach((channel, index) => {
      const key = channel.group || "Другие";
      if (!firstSeen.has(key)) firstSeen.set(key, index);
    });
    return visible
      .map((channel, index) => ({ channel, index }))
      .sort((left, right) => {
        const a = firstSeen.get(left.channel.group || "Другие") ?? 0;
        const b = firstSeen.get(right.channel.group || "Другие") ?? 0;
        return a - b || left.index - right.index;
      })
      .map((item) => item.channel);
  }, [visible]);

  const groups = useMemo(() => {
    const map = new Map<string, IptvChannel[]>();
    for (const channel of ordered) {
      const key = channel.group || "Другие";
      const list = map.get(key);
      if (list) list.push(channel);
      else map.set(key, [channel]);
    }
    // подгружаем группами целиком: новые карточки всегда встают после уже
    // показанных, и список не прыгает, когда срабатывает подгрузка
    const result: [string, IptvChannel[]][] = [];
    let shown = 0;
    for (const entry of map) {
      if (shown >= limit) break;
      result.push(entry);
      shown += entry[1].length;
    }
    return result;
  }, [ordered, limit]);

  const shownCount = useMemo(
    () => groups.reduce((sum, [, items]) => sum + items.length, 0),
    [groups],
  );
  const hasMore = shownCount < visible.length;

  useEffect(() => {
    if (tab === "guide") return;
    const node = moreRef.current;
    if (!node) return;
    if (!hasMore) return;
    const observer = new IntersectionObserver(
      (entries) => {
        if (!entries[0]?.isIntersecting || loadingMore) return;
        setLoadingMore(true);
        // короткая пауза, чтобы скелетон успел отрисоваться
        window.setTimeout(() => {
          setLimit((value) => value + 18);
          setLoadingMore(false);
        }, 180);
      },
      { rootMargin: "600px 0px" },
    );
    observer.observe(node);
    return () => observer.disconnect();
  }, [tab, hasMore, limit, loadingMore]);

  const active = channels.find((channel) => channel.id === activeId) || null;
  const activeIndex = visible.findIndex((channel) => channel.id === activeId);
  const step = (delta: number) => {
    if (!visible.length) return;
    const base = activeIndex >= 0 ? activeIndex : 0;
    const next = (base + delta + visible.length) % visible.length;
    setActiveId(visible[next].id);
  };

  const guideView = useMemo(() => {
    if (!guide) return null;
    const dayStart = new Date(`${guide.date}T00:00:00+03:00`).getTime();
    const live = guide.date === mskToday();
    const ticks: { key: number; left: number; label: string }[] = [];
    for (let at = dayStart; at <= dayStart + DAY_MS; at += 30 * 60_000) {
      ticks.push({
        key: at,
        left: ((at - dayStart) / DAY_MS) * 100,
        label: mskTime(new Date(at).toISOString()),
      });
    }
    return {
      live,
      start: dayStart,
      span: DAY_MS,
      ticks,
      nowLeft: live ? ((now - dayStart) / DAY_MS) * 100 : null,
      // каналы без программы в гиде не показываем
      channels: guide.channels
        .filter((channel) => channel.programs.length > 0)
        .sort((left, right) => left.name.localeCompare(right.name, "ru")),
    };
  }, [guide, now]);

  // ширина ленты подстраивается под экран: видно ровно 2,5 часа
  useEffect(() => {
    const scroll = guideScrollRef.current;
    if (tab !== "guide" || !scroll) return;
    const measure = () => setGuideWidth(scroll.clientWidth);
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(scroll);
    return () => observer.disconnect();
  }, [tab]);

  const pxPerHour =
    guideWidth > NAME_COL_PX + 100
      ? (guideWidth - NAME_COL_PX) / VISIBLE_HOURS
      : 640;
  const trackPx = Math.round(pxPerHour * 24);

  // при открытии программы ставим ленту на «сейчас −30 минут»
  useEffect(() => {
    const scroll = guideScrollRef.current;
    if (tab !== "guide" || !guide || !scroll) return;
    const dayStart = new Date(`${guide.date}T00:00:00+03:00`).getTime();
    const live = guide.date === mskToday();
    const offsetMs = live ? Date.now() - dayStart - WINDOW_BEFORE_MS : 0;
    scroll.scrollLeft = Math.max(0, (offsetMs / 3_600_000) * pxPerHour);
  }, [guide, tab, pxPerHour]);

  const scrollGuide = (hours: number) => {
    guideScrollRef.current?.scrollBy({
      left: hours * pxPerHour,
      behavior: "smooth",
    });
  };

  const scrollGuideToNow = () => {
    const scroll = guideScrollRef.current;
    if (!scroll) return;
    const dayStart = new Date(`${date}T00:00:00+03:00`).getTime();
    const offsetMs = Date.now() - dayStart - WINDOW_BEFORE_MS;
    scroll.scrollTo({
      left: Math.max(0, (offsetMs / 3_600_000) * pxPerHour),
      behavior: "smooth",
    });
  };

  const notConfigured = settings && !settings.configured;

  return (
    <div className="tv-page">
      <div className="page-head">
        <div>
          <p className="eyebrow">Прямой эфир</p>
          <h1>Телевидение</h1>
          <p className="muted">
            Российские каналы и программа передач — по московскому времени.
          </p>
        </div>
        <div className="head-actions">
          <div className="segmented" role="group" aria-label="Раздел ТВ">
            <button
              type="button"
              className={tab === "channels" ? "selected" : ""}
              onClick={() => setTab("channels")}
            >
              Все каналы
            </button>
            <button
              type="button"
              className={tab === "favorites" ? "selected" : ""}
              onClick={() => setTab("favorites")}
            >
              Избранное
            </button>
            <button
              type="button"
              className={tab === "guide" ? "selected" : ""}
              onClick={() => setTab("guide")}
            >
              Программа
            </button>
          </div>
        </div>
      </div>

      {notConfigured && (
        <p className="notice">
          Укажите ссылки на плейлист и программу передач в{" "}
          <Link to="/settings">настройках</Link> — раздел «Телевидение».
        </p>
      )}

      {error && <p className="form-error">{error}</p>}

      {tab !== "guide" && (
        <div className="tv-toolbar">
          <input
            className="input"
            placeholder="Поиск канала"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
          />
          <span className="muted">
            {loading
              ? "загружаем каналы…"
              : `${Math.min(visible.length, limit)} из ${visible.length} каналов · избранное хранится в этом браузере`}
          </span>
        </div>
      )}

      {loading && tab !== "guide" && (
        <div className="tv-groups" aria-hidden="true">
          <section className="tv-group">
            <div className="tv-grid">
              {Array.from({ length: 12 }).map((_, index) => (
                <ChannelSkeleton key={index} />
              ))}
            </div>
          </section>
        </div>
      )}

      {tab !== "guide" && (
        <div className="tv-groups">
          {groups.map(([group, items]) => (
            <section key={group} className="tv-group">
              <h2>{group}</h2>
              <div className="tv-grid">
                {items.map((channel) => (
                  <button
                    key={channel.id}
                    type="button"
                    className="tv-card"
                    onClick={() => openChannel(channel.id)}
                  >
                    <span
                      className={`tv-star ${favorites.includes(channel.id) ? "active" : ""}`}
                      role="button"
                      tabIndex={0}
                      aria-label="В избранное"
                      onClick={(event) => {
                        event.stopPropagation();
                        toggleFavorite(channel.id);
                      }}
                      onKeyDown={(event) => {
                        if (event.key === "Enter" || event.key === " ") {
                          event.stopPropagation();
                          toggleFavorite(channel.id);
                        }
                      }}
                    >
                      ★
                    </span>
                    <ChannelLogo name={channel.name} logo={channel.logo} eager />
                    <span className="tv-card-body">
                      <strong className="tv-card-name">{channel.name}</strong>
                      <span className="tv-badges">
                        <span className="tv-quality-badge">
                          {qualityLabel(channel.quality)}
                        </span>
                        <span
                          className="tv-source-badge"
                          title={
                            channel.last_checked
                              ? `Проверен: ${new Date(channel.last_checked).toLocaleString("ru-RU")}`
                              : "Поток ещё не проверялся"
                          }
                        >
                          {channel.availability === "offline"
                            ? "Недоступен"
                            : `${channel.source_name}${
                                channel.streams.length > 1
                                  ? ` · ${channel.streams.length} ист.`
                                  : ""
                              }`}
                        </span>
                        {permissionBadge(channel.permission) && (
                          <span
                            className="tv-permission-badge"
                            title={
                              channel.source_page
                                ? `Источник: ${channel.source_page}`
                                : "Открытый поток вещателя не подтверждён"
                            }
                          >
                            {permissionBadge(channel.permission)}
                          </span>
                        )}
                      </span>
                      <span className="tv-program">
                        {channel.now ? (
                          <>
                            <span className="tv-now" title={channel.now.title}>
                              {channel.now.title}
                            </span>
                            <span className="progress-bar">
                              <span
                                className="progress-fill"
                                style={{ width: `${progress(channel.now) * 100}%` }}
                              />
                            </span>
                            <span className="tv-time">
                              {mskTime(channel.now.start)}–{mskTime(channel.now.stop)}
                            </span>
                            {channel.next && (
                              <span className="tv-next" title={channel.next.title}>
                                далее: {channel.next.title}
                              </span>
                            )}
                          </>
                        ) : (
                          <span className="tv-program-empty">
                            Программа недоступна
                          </span>
                        )}
                      </span>
                    </span>
                  </button>
                ))}
              </div>
            </section>
          ))}
          {!loading && !visible.length && (
            <p className="muted">
              {tab === "favorites"
                ? "В избранном пока пусто — отметьте каналы звёздочкой."
                : "Каналы не найдены — проверьте плейлист в настройках."}
            </p>
          )}
          {hasMore && (
            <div className="tv-more" ref={moreRef}>
              {loadingMore && (
                <div className="tv-grid" aria-hidden="true">
                  {Array.from({ length: 6 }).map((_, index) => (
                    <ChannelSkeleton key={index} />
                  ))}
                </div>
              )}
            </div>
          )}
        </div>
      )}

      {tab === "guide" && (
        <div className="tv-guide">
          <div className="tv-guide-toolbar">
            <input
              className="input"
              type="date"
              value={date}
              onChange={(event) => setDate(event.target.value)}
            />
            <span className="muted">Время московское (UTC+3)</span>
            <div className="tv-guide-nav">
              <button
                type="button"
                className="btn btn-ghost"
                onClick={() => scrollGuide(-1)}
                aria-label="Час назад"
              >
                ←
              </button>
              <button
                type="button"
                className="btn btn-ghost"
                onClick={() => scrollGuide(1)}
                aria-label="Час вперёд"
              >
                →
              </button>
              <button
                type="button"
                className="btn btn-ghost"
                onClick={scrollGuideToNow}
                disabled={date !== mskToday()}
              >
                Сейчас
              </button>
            </div>
            {guide && guide.sources.length > 0 && (
              <span className="muted tv-guide-sources">
                Источники:{" "}
                {guide.sources
                  .map((source) =>
                    source.is_official ? `${source.name} (офиц.)` : source.name,
                  )
                  .join(" · ")}
              </span>
            )}
          </div>

          {guideLoading && <GuideSkeleton />}

          {guide && guideView && guideView.channels.length > 0 && (
            <>
            <div className="tv-guide-scroll" ref={guideScrollRef}>
              <div
                className="tv-guide-inner"
                style={{ width: `${NAME_COL_PX + trackPx}px` }}
              >
                <div className="tv-guide-ruler">
                  <span className="tv-guide-corner" />
                  <div className="tv-guide-hours">
                    {guideView.ticks.map((tick) => (
                      <span key={tick.key} style={{ left: `${tick.left}%` }}>
                        {tick.label}
                      </span>
                    ))}
                  </div>
                </div>
                {guideView.channels.slice(0, guideLimit).map((channel) => (
                  <div key={channel.id} className="tv-guide-row">
                    <span className="tv-guide-name">
                      <ChannelLogo
                        name={channel.name}
                        logo={channel.logo}
                        className="tv-guide-logo"
                      />
                      <span className="tv-guide-name-text">{channel.name}</span>
                    </span>
                    <div className="tv-guide-track">
                      {channel.programs.map((program) => {
                        const start = new Date(program.start).getTime();
                        const stop = new Date(program.stop).getTime();
                        const from = Math.max(start, guideView.start);
                        const to = Math.min(stop, guideView.start + guideView.span);
                        if (to <= from) return null;
                        return (
                          <button
                            key={`${channel.id}-${program.start}`}
                            type="button"
                            className={`tv-guide-program${program.is_official ? " official" : ""}`}
                            style={{
                              left: `${((from - guideView.start) / guideView.span) * 100}%`,
                              width: `${((to - from) / guideView.span) * 100}%`,
                            }}
                            title={`${program.desc || program.title}${
                              program.source ? ` · ${program.source}` : ""
                            }`}
                            onClick={() => openChannel(channel.id)}
                          >
                            <span className="tv-guide-title">{program.title}</span>
                            {program.desc && (
                              <span className="tv-guide-desc">{program.desc}</span>
                            )}
                            <span className="tv-guide-time">
                              {mskTime(program.start)}–{mskTime(program.stop)}
                            </span>
                          </button>
                        );
                      })}
                      {guideView.nowLeft != null && (
                        <span
                          className="tv-guide-now"
                          style={{ left: `${guideView.nowLeft}%` }}
                          aria-hidden
                        />
                      )}
                    </div>
                  </div>
                ))}
              </div>
            </div>
            {guideView.channels.length > guideLimit && (
              <div className="tv-more">
                <button
                  type="button"
                  className="btn btn-ghost"
                  onClick={() => setGuideLimit((value) => value + 12)}
                >
                  Показать ещё {Math.min(12, guideView.channels.length - guideLimit)} каналов
                </button>
              </div>
            )}
            </>
          )}

          {guideView && !guideView.channels.length && (
            <p className="muted">
              Программы нет — проверьте ссылку на XMLTV в настройках.
            </p>
          )}
        </div>
      )}

      {active && (
        <TvPlayer
          channel={active}
          onClose={() => setActiveId(null)}
          onPrev={() => step(-1)}
          onNext={() => step(1)}
        />
      )}
    </div>
  );
}
