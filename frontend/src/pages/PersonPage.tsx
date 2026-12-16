import { useEffect, useRef, useState, type MouseEvent, type ReactNode } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { api } from "../api";
import MiniTitleCard from "../components/MiniTitleCard";
import { ageLabel, formatPersonDate } from "../person";
import type {
  Card,
  PersonAward,
  PersonExtras,
  PersonFilmography,
  PersonOut,
  PersonRelation,
} from "../types";

// Страница персоны собирается тремя частями: шапка (TMDb), карточки
// фильмографии и медленные данные Wikidata/Wikipedia. Каждая часть
// кэшируется отдельно: шапка появляется сразу, остальное догружается.
// В WebView приставки sessionStorage переживает перезагрузку документа,
// а серверный кэш подстраховывает после смерти процесса.
const PERSON_CACHE_PREFIX = "cinepick:person:v5:";
const personMemoryCache = new Map<string, unknown>();

function headCacheKey(personId: string): string {
  return `${personId}:head`;
}

function filmsCacheKey(personId: string, page: number): string {
  return `${personId}:films:${page}`;
}

function extrasCacheKey(personId: string): string {
  return `${personId}:extras`;
}

function readCache<T>(key: string): T | null {
  const inMemory = personMemoryCache.get(key);
  if (inMemory) return inMemory as T;
  try {
    const raw = sessionStorage.getItem(PERSON_CACHE_PREFIX + key);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as T;
    personMemoryCache.set(key, parsed);
    return parsed;
  } catch {
    return null;
  }
}

function writeCache<T>(key: string, payload: T): void {
  personMemoryCache.set(key, payload);
  try {
    sessionStorage.setItem(PERSON_CACHE_PREFIX + key, JSON.stringify(payload));
  } catch {
    /* без кэша страница тоже работает */
  }
}

const DEPARTMENT_LABELS: Record<string, string> = {
  Acting: "Актёр",
  Directing: "Режиссёр",
  Writing: "Сценарист",
  Production: "Продюсер",
  Sound: "Звук",
  Art: "Художник",
  Camera: "Оператор",
  "Costume & Make-Up": "Костюмы и грим",
  Editing: "Монтаж",
  "Visual Effects": "Визуальные эффекты",
  Crew: "Съёмочная группа",
  Lighting: "Свет",
};

function departmentLabel(person: PersonOut): string {
  const raw = person.known_for_department;
  if (!raw) return "";
  if (raw === "Acting") {
    return person.gender === 1 ? "Актриса" : "Актёр";
  }
  return DEPARTMENT_LABELS[raw] ?? raw;
}

interface PersonLink {
  label: string;
  url: string;
}

/**
 * Внешняя ссылка:
 * - браузер/PWA — новая вкладка (iOS открывает Safari);
 * - APK — нативный мост openExternal, системный браузер.
 */
function ExternalLink({
  href,
  className,
  children,
}: {
  href: string;
  className?: string;
  children: ReactNode;
}) {
  const handleClick = (event: MouseEvent<HTMLAnchorElement>) => {
    const bridge = (
      window as unknown as {
        CinePickNative?: { openExternal?: (url: string) => boolean };
      }
    ).CinePickNative;
    if (bridge?.openExternal) {
      event.preventDefault();
      bridge.openExternal(href);
    }
  };
  return (
    <a
      href={href}
      className={className}
      target="_blank"
      rel="noopener noreferrer"
      onClick={handleClick}
    >
      {children}
    </a>
  );
}

function personLinks(person: PersonOut): PersonLink[] {
  const ids = person.external_ids ?? {};
  const links: PersonLink[] = [];
  const imdb = ids.imdb_id || person.imdb_id;
  if (imdb) {
    links.push({ label: "IMDb", url: `https://www.imdb.com/name/${imdb}/` });
  }
  if (ids.wikidata_id) {
    links.push({
      label: "Wikidata",
      url: `https://www.wikidata.org/wiki/${ids.wikidata_id}`,
    });
  }
  if (ids.instagram_id) {
    links.push({
      label: "Instagram",
      url: `https://www.instagram.com/${ids.instagram_id}/`,
    });
  }
  if (ids.twitter_id) {
    links.push({ label: "X", url: `https://x.com/${ids.twitter_id}` });
  }
  if (ids.facebook_id) {
    links.push({
      label: "Facebook",
      url: `https://www.facebook.com/${ids.facebook_id}`,
    });
  }
  if (ids.tiktok_id) {
    links.push({
      label: "TikTok",
      url: `https://www.tiktok.com/@${ids.tiktok_id}`,
    });
  }
  if (person.homepage && /^https?:\/\//i.test(person.homepage)) {
    links.push({ label: "Официальный сайт", url: person.homepage });
  }
  return links;
}

const RELATION_ORDER = [
  "супруг(а)",
  "ребёнок",
  "отец",
  "мать",
  "брат/сестра",
  "родственник",
];

function groupRelations(
  relations: PersonRelation[],
): [string, PersonRelation[]][] {
  const groups = new Map<string, PersonRelation[]>();
  for (const relation of relations) {
    const role = relation.role || "родственник";
    if (!groups.has(role)) groups.set(role, []);
    groups.get(role)?.push(relation);
  }
  return [...groups.entries()].sort(([left], [right]) => {
    const leftIndex = RELATION_ORDER.indexOf(left);
    const rightIndex = RELATION_ORDER.indexOf(right);
    return (leftIndex < 0 ? 99 : leftIndex) - (rightIndex < 0 ? 99 : rightIndex);
  });
}

function imageWithSize(url: string, size: string): string {
  if (!url.startsWith("/api/images?")) return url;
  return `${url}&size=${size}`;
}

function relationDates(relation: PersonRelation): string {
  const start = relation.start ? formatPersonDate(relation.start) : "";
  const end = relation.end ? formatPersonDate(relation.end) : "";
  if (start && end) return ` · ${start} — ${end}`;
  if (start) return ` · с ${start}`;
  if (end) return ` · до ${end}`;
  return "";
}

function PersonAbout({
  person,
  total,
  knownFor,
  onOpenPerson,
  onOpenTitle,
}: {
  person: PersonOut;
  total: number;
  knownFor: Card[];
  onOpenPerson: (id: number) => void;
  onOpenTitle: (id: number, mediaType: string) => void;
}) {
  const [expanded, setExpanded] = useState(false);
  const [photoIndex, setPhotoIndex] = useState(0);
  const photos = (
    person.images?.length
      ? person.images
      : person.profile_url
        ? [person.profile_url]
        : []
  ).filter(Boolean);
  useEffect(() => {
    setPhotoIndex(0);
    setExpanded(false);
  }, [person.id]);
  // Первое перелистывание не должно ждать сеть: держим остальные кадры
  // в кэше браузера (ответы /api/images кэшируются на 7 дней). Запускаем
  // с задержкой, чтобы не отбирать канал у главного фото и карточек.
  const photosKey = photos.join("|");
  useEffect(() => {
    if (photos.length < 2) return;
    let cancelled = false;
    const timer = window.setTimeout(() => {
      for (const src of photos) {
        if (cancelled) return;
        const image = new Image();
        image.decoding = "async";
        (
          image as unknown as { fetchPriority?: string }
        ).fetchPriority = "low";
        image.src = src;
        // заранее декодируем, чтобы переключение не показывало пустой кадр
        image.decode?.().catch(() => undefined);
      }
    }, 150);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
    // photosKey меняется только вместе с содержимым галереи
  }, [photosKey]);
  const birthday = formatPersonDate(person.birthday);
  const deathday = formatPersonDate(person.deathday);
  const age = ageLabel(person.birthday, person.deathday);
  const biography = (person.biography || "").trim();
  // sessionStorage может хранить страницу, собранную до появления полей:
  // не падаем на undefined, а показываем то, что есть.
  const alsoKnownAs = person.also_known_as ?? [];
  const department = departmentLabel(person);
  const links = personLinks(person);
  const relations = person.relations ?? [];
  const relationGroups = groupRelations(relations);
  const awards: PersonAward[] = (person.awards ?? []).map((award) =>
    typeof award === "string"
      ? { name: award, year: null, work: null, work_tmdb_id: null }
      : award,
  );
  const short =
    biography.length > 520 && !expanded
      ? `${biography.slice(0, 520).trimEnd()}…`
      : biography;
  const currentPhoto = photos[photoIndex] ?? photos[0] ?? "";
  const stepPhoto = (delta: number) => {
    if (photos.length < 2) return;
    setPhotoIndex((value) => (value + delta + photos.length) % photos.length);
  };

  return (
    <>
      <section className="person-hero">
        <div className="person-hero-media">
          <div className="person-hero-frame">
            {currentPhoto ? (
              <img
                className="person-hero-photo person-hero-photo-main"
                src={currentPhoto}
                alt={person.name}
                // главное фото не должно стоять в очереди за постерами сетки
                {...({ fetchpriority: "high" } as Record<string, string>)}
              />
            ) : (
              <div className="person-hero-photo person-hero-fallback">
                {person.name.slice(0, 1)}
              </div>
            )}
            <div className="person-hero-shade" />
            {photos.length > 1 && (
              <>
                <button
                  type="button"
                  className="person-photo-nav person-photo-prev"
                  onClick={() => stepPhoto(-1)}
                  aria-label="Предыдущее фото"
                >
                  ‹
                </button>
                <button
                  type="button"
                  className="person-photo-nav person-photo-next"
                  onClick={() => stepPhoto(1)}
                  aria-label="Следующее фото"
                >
                  ›
                </button>
                <div className="person-photo-counter">
                  {photoIndex + 1} / {photos.length}
                </div>
              </>
            )}
            {photos.length > 1 && (
              <div className="person-hero-thumbs">
                {photos.slice(0, 8).map((src, index) => (
                  <button
                    key={`${src}-${index}`}
                    type="button"
                    className={index === photoIndex ? "active" : ""}
                    onClick={() => setPhotoIndex(index)}
                    aria-label={`Фото ${index + 1}`}
                  >
                    <img
                      src={imageWithSize(src, "w185")}
                      alt=""
                      loading="lazy"
                    />
                  </button>
                ))}
              </div>
            )}
          </div>
        </div>

        <div className="person-hero-body">
          <p className="eyebrow">Персона</p>
          <h1>{person.name}</h1>
          {total > 0 && (
            <p className="muted person-hero-count">
              {total} фильмов · по рейтингу
            </p>
          )}

          <div className="person-hero-facts">
            {(birthday || deathday) && (
              <p>
                <span className="muted">Дата рождения:</span>{" "}
                {birthday || "неизвестна"}
                {birthday && age ? ` (${age})` : ""}
              </p>
            )}
            {deathday && (
              <p>
                <span className="muted">Дата смерти:</span> {deathday}
              </p>
            )}
            {person.place_of_birth && (
              <p>
                <span className="muted">Место рождения:</span>{" "}
                {person.place_of_birth}
              </p>
            )}
            {department && (
              <p>
                <span className="muted">Чем известен:</span> {department}
              </p>
            )}
            {alsoKnownAs.length > 0 && (
              <p>
                <span className="muted">Также известен как:</span>{" "}
                {alsoKnownAs.join(", ")}
              </p>
            )}
          </div>

          {links.length > 0 && (
            <div className="person-hero-links">
              {links.map((link) => (
                <ExternalLink
                  key={link.url}
                  href={link.url}
                  className="person-link-chip"
                >
                  {link.label}
                </ExternalLink>
              ))}
            </div>
          )}

          {knownFor.length > 0 && (
            <div className="person-hero-known-for">
              <span className="muted">Известен по:</span>
              {knownFor.map((card) => (
                <button
                  key={card.title_id}
                  type="button"
                  className="person-known-for-chip"
                  onClick={() => onOpenTitle(card.tmdb_id, card.media_type)}
                >
                  {card.title}
                  {card.year ? <span className="muted"> ({card.year})</span> : null}
                </button>
              ))}
            </div>
          )}

          {biography && (
            <div className="person-hero-bio">
              <p className="person-bio-text">{short}</p>
              {biography.length > 520 && (
                <button
                  className="btn btn-ghost"
                  onClick={() => setExpanded((value) => !value)}
                >
                  {expanded ? "Свернуть" : "Читать далее"}
                </button>
              )}
              {person.biography_url && (
                <p className="person-bio-source muted">
                  Источник:{" "}
                  <ExternalLink href={person.biography_url}>
                    ru.wikipedia.org
                  </ExternalLink>
                </p>
              )}
            </div>
          )}
        </div>
      </section>

      {relations.length > 0 && (
        <div className="person-relations">
          <p className="eyebrow">
            Семья и отношения <span className="muted">· по данным Wikidata</span>
          </p>
          <p className="person-relations-hint muted">
            Карточки со стрелкой → открывают страницу персоны. У остальных
            есть ссылка Wikidata ↗ — это внешняя карточка, не наша страница.
          </p>
          <div className="person-relation-groups">
            {relationGroups.map(([role, items]) => (
              <div key={role} className="person-relation-group">
                <p className="person-relation-heading">{role}</p>
                <div className="person-relations-row">
                  {items.map((relation, index) => {
                    const clickable = Boolean(relation.tmdb_id);
                    const body = (
                      <>
                        <span className="person-relation-avatar">
                          {relation.photo_url ? (
                            <img src={relation.photo_url} alt="" loading="lazy" />
                          ) : (
                            relation.name.slice(0, 1)
                          )}
                        </span>
                        <span className="person-relation-text">
                          <span className="person-relation-name">
                            {relation.name}
                          </span>
                          <span className="person-relation-dates">
                            {relationDates(relation) || " "}
                          </span>
                        </span>
                        {clickable && (
                          <span className="person-relation-arrow" aria-hidden="true">
                            →
                          </span>
                        )}
                      </>
                    );
                    return clickable ? (
                      <button
                        key={`${relation.name}-${index}`}
                        type="button"
                        className="person-relation-card person-relation-link"
                        onClick={() => onOpenPerson(relation.tmdb_id as number)}
                        aria-label={`Открыть страницу: ${relation.name}`}
                      >
                        {body}
                      </button>
                    ) : (
                      <div
                        key={`${relation.name}-${index}`}
                        className="person-relation-card person-relation-static"
                      >
                        {body}
                        {relation.wikidata_id ? (
                          <ExternalLink
                            className="person-relation-wikidata"
                            href={`https://www.wikidata.org/wiki/${relation.wikidata_id}`}
                          >
                            Wikidata ↗
                          </ExternalLink>
                        ) : (
                          <span className="person-relation-muted">
                            нет карточки
                          </span>
                        )}
                      </div>
                    );
                  })}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {awards.length > 0 && (
        <div className="person-awards">
          <p className="eyebrow">Награды</p>
          <div className="person-awards-list">
            {awards.map((award, index) => {
              const text = [
                award.name,
                award.year ? `(${award.year})` : "",
                award.work ? `· ${award.work}` : "",
              ]
                .filter(Boolean)
                .join(" ");
              return award.work_tmdb_id ? (
                <button
                  key={`${award.name}-${index}`}
                  type="button"
                  className="person-award person-award-link"
                  onClick={() =>
                    onOpenTitle(award.work_tmdb_id as number, "movie")
                  }
                >
                  {text}
                </button>
              ) : (
                <span key={`${award.name}-${index}`} className="person-award">
                  {text}
                </span>
              );
            })}
          </div>
        </div>
      )}
    </>
  );
}

export default function PersonPage() {
  const { personId = "" } = useParams();
  const navigate = useNavigate();
  const [person, setPerson] = useState<PersonOut | null>(null);
  const [extras, setExtras] = useState<PersonExtras | null>(null);
  const [films, setFilms] = useState<PersonFilmography | null>(null);
  const [items, setItems] = useState<Card[]>([]);
  const [page, setPage] = useState(1);
  const [hasMore, setHasMore] = useState(false);
  const [loading, setLoading] = useState(false);
  const [initialLoading, setInitialLoading] = useState(true);
  const [filmsLoading, setFilmsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [filmsError, setFilmsError] = useState<string | null>(null);
  const sentinel = useRef<HTMLDivElement>(null);
  const loadingRef = useRef(false);

  useEffect(() => {
    const cachedHead = readCache<PersonOut>(headCacheKey(personId));
    const cachedExtras = readCache<PersonExtras>(extrasCacheKey(personId));
    const cachedFilms = readCache<PersonFilmography>(
      filmsCacheKey(personId, 1),
    );
    setPerson(cachedHead);
    setExtras(cachedExtras);
    setFilms(cachedFilms);
    setItems(cachedFilms?.items ?? []);
    setPage(cachedFilms?.page ?? 1);
    setHasMore(cachedFilms?.has_more ?? false);
    setError(null);
    setFilmsError(null);
    setInitialLoading(!cachedHead);
    setFilmsLoading(!cachedFilms);
    let cancelled = false;

    // Шапка — первый и самый быстрый запрос; фильмография идёт параллельно,
    // а Wikidata/Wikipedia запрашиваем после шапки, чтобы сервер не собирал
    // персону второй раз и не долбил Wikidata лишний раз.
    api
      .personHead(Number(personId))
      .then((payload) => {
        if (cancelled) return;
        writeCache(headCacheKey(personId), payload);
        setPerson(payload);
        return api.personExtras(Number(personId)).then((slow) => {
          if (cancelled) return;
          writeCache(extrasCacheKey(personId), slow);
          setExtras(slow);
        });
      })
      .catch((err) => {
        if (cancelled) return;
        // кэшированную шапку не прячем из-за сетевой ошибки
        if (!cachedHead) setError(err.message || "Не удалось загрузить персону");
      })
      .finally(() => {
        if (!cancelled) setInitialLoading(false);
      });

    api
      .personFilmography(Number(personId), 1)
      .then((payload) => {
        if (cancelled) return;
        writeCache(filmsCacheKey(personId, 1), payload);
        setFilms(payload);
        setItems(payload.items);
        setPage(payload.page);
        setHasMore(payload.has_more);
      })
      .catch((err) => {
        if (cancelled) return;
        if (!cachedFilms) {
          setFilmsError(err.message || "Не удалось загрузить фильмографию");
        }
      })
      .finally(() => {
        if (!cancelled) setFilmsLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [personId]);

  const loadMore = async () => {
    if (!films || loadingRef.current || !hasMore) return;
    loadingRef.current = true;
    setLoading(true);
    try {
      const next = await api.personFilmography(Number(personId), page + 1);
      setItems((prev) => {
        const seen = new Set(prev.map((card) => card.tmdb_id));
        return [...prev, ...next.items.filter((card) => !seen.has(card.tmdb_id))];
      });
      setPage(next.page);
      setHasMore(next.has_more);
    } catch (err) {
      setFilmsError(
        err instanceof Error ? err.message : "Не удалось загрузить ещё",
      );
    } finally {
      loadingRef.current = false;
      setLoading(false);
    }
  };
  const loadMoreRef = useRef(loadMore);
  loadMoreRef.current = loadMore;

  useEffect(() => {
    if (!hasMore || filmsLoading) return;
    const element = sentinel.current;
    if (!element) return;
    const observer = new IntersectionObserver(
      (entries) => {
        if (entries[0].isIntersecting) void loadMoreRef.current();
      },
      { rootMargin: "400px" },
    );
    observer.observe(element);
    return () => observer.disconnect();
  }, [hasMore, filmsLoading, page]);

  const knownFor = films?.known_for ?? [];
  // Медленные данные (Wikidata) дополняют шапку, когда приходят; до этого
  // показываем только то, что отдал TMDb.
  const personView: PersonOut | null = person
    ? {
        ...person,
        biography: person.biography || extras?.biography || "",
        biography_url: person.biography_url ?? extras?.biography_url ?? null,
        relations: extras?.relations ?? person.relations,
        awards: extras?.awards ?? person.awards,
      }
    : null;

  return (
    <div className="person-page">
      <button className="btn btn-ghost person-back" onClick={() => navigate(-1)}>
        ← Назад
      </button>

      {initialLoading && !person && (
        <div className="page-center">
          <div className="spinner" />
          <p>Загружаем персону…</p>
        </div>
      )}

      {error && <p className="form-error">{error}</p>}

      {personView && (
        <>
          <PersonAbout
            person={personView}
            total={films?.total ?? 0}
            knownFor={knownFor}
            onOpenPerson={(id) => navigate(`/person/${id}`)}
            onOpenTitle={(id, mediaType) =>
              navigate(`/title/${id}?type=${mediaType}`)
            }
          />

          {filmsError && <p className="form-error">{filmsError}</p>}

          {filmsLoading && items.length === 0 ? (
            <div className="page-center">
              <div className="spinner" />
              <p>Загружаем фильмографию…</p>
            </div>
          ) : items.length > 0 ? (
            <div className="person-grid">
              {items.map((card) => (
                <MiniTitleCard
                  key={card.title_id}
                  card={card}
                  onClick={(id, mediaType) => navigate(`/title/${id}?type=${mediaType}`)}
                  showReason
                />
              ))}
            </div>
          ) : (
            !filmsLoading && <p className="muted">Фильмов не найдено.</p>
          )}

          {hasMore && (
            <div className="person-sentinel" ref={sentinel}>
              {loading ? "Загружаем ещё…" : ""}
            </div>
          )}

          {hasMore ? (
            <button
              className="btn btn-ghost catalog-more"
              onClick={loadMore}
              disabled={loading}
            >
              {loading ? "Загружаем…" : "Показать ещё"}
            </button>
          ) : (
            items.length > 0 && <p className="muted">Все фильмы загружены.</p>
          )}
        </>
      )}
    </div>
  );
}
