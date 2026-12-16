import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../api";
import SeedPicker from "../components/SeedPicker";
import { useConfig } from "../config";
import type { Card, ContentType } from "../types";

const CONTENT_TYPES: { id: ContentType; label: string }[] = [
  { id: "movies", label: "Фильмы" },
  { id: "series", label: "Сериалы" },
  { id: "cartoons", label: "Мультфильмы" },
  { id: "anime", label: "Аниме" },
];

export default function PickPage() {
  const config = useConfig();
  const navigate = useNavigate();
  const [mode, setMode] = useState<"genre" | "similar">("genre");
  const [genres, setGenres] = useState<number[]>([]);
  const [contentTypes, setContentTypes] = useState<ContentType[]>(["movies"]);
  const [seed, setSeed] = useState<Card | null>(null);
  const [profile, setProfile] = useState("1080p_ru");
  const [releasedOnly, setReleasedOnly] = useState(true);
  const [includeWatched, setIncludeWatched] = useState(false);
  const [onlyInLibrary, setOnlyInLibrary] = useState(false);
  const [loading, setLoading] = useState(false);
  const [stage, setStage] = useState("");
  const [error, setError] = useState<string | null>(null);

  const toggleGenre = (id: number) => {
    setGenres((prev) => {
      if (prev.includes(id)) return prev.filter((item) => item !== id);
      if (prev.length >= 2) return prev;
      return [...prev, id];
    });
  };

  const toggleContentType = (id: ContentType) => {
    setContentTypes((prev) => {
      if (prev.includes(id)) {
        return prev.length > 1 ? prev.filter((item) => item !== id) : prev;
      }
      return [...prev, id];
    });
  };

  const valid = mode === "genre" ? contentTypes.length > 0 : seed !== null;

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!valid || loading) return;
    setLoading(true);
    setError(null);
    setStage("Собираем кандидатов из TMDb…");
    const stageTimer = window.setTimeout(
      () => setStage("Проверяем библиотеку и релизы (не больше 6 поисков)…"),
      900,
    );
    try {
      const session = await api.createSession({
        mode,
        genres: mode === "genre" ? genres : [],
        content_types: mode === "genre" ? contentTypes : ["movies"],
        seed_tmdb_id: seed?.tmdb_id ?? null,
        quality_profile: profile,
        filters: {
          released_only: releasedOnly,
          include_watched: includeWatched,
          only_in_library: onlyInLibrary,
        },
      });
      await api.generate(session.id);
      navigate(`/session/${session.id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Не удалось собрать тройку");
    } finally {
      window.clearTimeout(stageTimer);
      setLoading(false);
      setStage("");
    }
  };

  return (
    <div className="pick">
      <div className="page-head">
        <div>
          <p className="eyebrow">Три трейлера — один выбор</p>
          <h1>1 из 3</h1>
          <p className="muted">
            Задайте направление — Kinorio найдёт три фильма или сериала, покажет
            трейлеры и приведёт к финалисту.
          </p>
        </div>
      </div>

      <div className="home-main">
      <form className="panel criteria" onSubmit={submit}>
      <div className="field">
        <span className="field-label">Режим</span>
        <div className="mode-toggle">
          <button
            type="button"
            className={mode === "genre" ? "active" : ""}
            onClick={() => setMode("genre")}
          >
            По жанру
          </button>
          <button
            type="button"
            className={mode === "similar" ? "active" : ""}
            onClick={() => setMode("similar")}
          >
            Похоже на…
          </button>
        </div>
      </div>

      {mode === "genre" && (
        <div className="field">
          <span className="field-label">Что ищем</span>
          <div className="chips">
            {CONTENT_TYPES.map((type) => {
              const selected = contentTypes.includes(type.id);
              return (
                <button
                  key={type.id}
                  type="button"
                  className={`chip ${selected ? "selected" : ""}`}
                  onClick={() => toggleContentType(type.id)}
                >
                  {type.label}
                </button>
              );
            })}
          </div>
          <p className="hint">
            Можно несколько: «Сериалы + Мультфильмы» — отдельная выдача.
            Мультфильмы — полный и короткий метр, аниме — японская анимация.
          </p>
        </div>
      )}

      {mode === "genre" ? (
        <div className="field">
          <span className="field-label">Жанры · до двух · необязательно</span>
          <div className="chips">
            {config.genres.filter((genre) => genre.id !== 16).map((genre) => {
              const selected = genres.includes(genre.id);
              const disabled = !selected && genres.length >= 2;
              return (
                <button
                  key={genre.id}
                  type="button"
                  className={`chip ${selected ? "selected" : ""}`}
                  onClick={() => toggleGenre(genre.id)}
                  disabled={disabled}
                >
                  {genre.name}
                </button>
              );
            })}
          </div>
        </div>
      ) : (
        <div className="field">
          <span className="field-label">Фильм-ориентир</span>
          <SeedPicker onPick={setSeed} placeholder="Например, «Прибытие»" />
          {seed && (
            <p className="hint">
              Ищем похожее на <strong>{seed.title}</strong> ({seed.year ?? "—"})
            </p>
          )}
        </div>
      )}

      <div className="field">
        <span className="field-label">Профиль качества</span>
        <div className="profile-options">
          {config.quality_profiles.map((option) => (
            <label key={option.id} className={profile === option.id ? "selected" : ""}>
              <input
                type="radio"
                name="profile"
                value={option.id}
                checked={profile === option.id}
                onChange={() => setProfile(option.id)}
              />
              {option.label}
            </label>
          ))}
        </div>
      </div>

      <div className="field">
        <span className="field-label">Фильтры</span>
        <div className="checks">
          <label>
            <input
              type="checkbox"
              checked={releasedOnly}
              onChange={(event) => setReleasedOnly(event.target.checked)}
            />
            Уже вышло
          </label>
          <label>
            <input
              type="checkbox"
              checked={includeWatched}
              onChange={(event) => setIncludeWatched(event.target.checked)}
            />
            Показывать просмотренное
          </label>
          <label>
            <input
              type="checkbox"
              checked={onlyInLibrary}
              onChange={(event) => setOnlyInLibrary(event.target.checked)}
            />
            Только в библиотеке
          </label>
        </div>
      </div>

      {error && <p className="form-error">{error}</p>}

      <div className="submit-row">
        <button className="btn btn-primary btn-large" type="submit" disabled={!valid || loading}>
          {loading ? "Собираем тройку…" : "Показать три фильма"}
        </button>
        {loading && (
          <div className="loading-stage">
            <div className="spinner" />
            <span>{stage}</span>
          </div>
        )}
      </div>

      <p className="hint">
        Поиск доступен всегда — в шапке, независимо от текущей сессии. Prowlarr
        опрашивается только при подборе, не на каждый рендер.
      </p>
    </form>
      </div>
    </div>
  );
}
