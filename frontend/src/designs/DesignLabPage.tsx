import { lazy, Suspense, useState } from "react";
import { Link } from "react-router-dom";
import { Check, ExternalLink, X } from "lucide-react";
import { DESIGNS } from "./registry";
import { useDesign } from "./DesignProvider";

const CinematicHome = lazy(() => import("./homes/CinematicHome"));
const GlassHome = lazy(() => import("./homes/GlassHome"));
const BoldHome = lazy(() => import("./homes/BoldHome"));
const MinimalHome = lazy(() => import("./homes/MinimalHome"));

function Preview() {
  const { design } = useDesign();
  if (design === "current") {
    return (
      <div className="dl-preview-empty">
        Текущий дизайн открывается на главной странице — он не перерисовывается здесь,
        чтобы не дублировать разметку.
        <Link className="dl-link" to="/">
          Открыть главную <ExternalLink size={14} aria-hidden />
        </Link>
      </div>
    );
  }
  const Screen =
    design === "cinematic"
      ? CinematicHome
      : design === "glass"
        ? GlassHome
        : design === "bold"
          ? BoldHome
          : MinimalHome;
  return (
    <div className={`dl-preview-frame dl-preview-${design}`}>
      <Suspense fallback={<div className="dl-preview-loading">Загружаем предпросмотр…</div>}>
        <Screen />
      </Suspense>
    </div>
  );
}

const DEV_BUILD = Boolean(
  (import.meta as unknown as { env?: { DEV?: boolean } }).env?.DEV,
);
const LAB_KEY = "cinepick.designlab";

function labUnlocked(): boolean {
  if (DEV_BUILD) return true;
  try {
    return localStorage.getItem(LAB_KEY) === "1";
  } catch {
    return false;
  }
}

export default function DesignLabPage() {
  const { design, setDesign } = useDesign();
  const [dialog, setDialog] = useState(false);
  const [unlocked, setUnlocked] = useState(labUnlocked);

  if (!unlocked) {
    return (
      <div className="dl dl-locked">
        <p className="dl-eyebrow">Design Lab</p>
        <h1>Инструмент разработки</h1>
        <p className="dl-sub">
          Страница сравнения оформлений не входит в обычный интерфейс. Откройте её
          для этого браузера — выбор сохранится только здесь.
        </p>
        <div className="dl-row">
          <button
            type="button"
            className="dl-btn dl-btn-primary"
            onClick={() => {
              try {
                localStorage.setItem(LAB_KEY, "1");
              } catch {
                /* приватный режим */
              }
              setUnlocked(true);
            }}
          >
            Открыть Design Lab
          </button>
          <Link className="dl-btn" to="/">
            На главную
          </Link>
        </div>
      </div>
    );
  }

  return (
    <div className="dl">
      <header className="dl-head">
        <p className="dl-eyebrow">Design Lab · инструмент разработки</p>
        <h1>Оформление интерфейса</h1>
        <p className="dl-sub">
          Пять вариантов одного и того же приложения на реальных данных. Выбор сохраняется
          в браузере и не влияет на бизнес-логику.
        </p>
      </header>

      <section className="dl-designs">
        {DESIGNS.map((item) => (
          <button
            key={item.id}
            type="button"
            className={`dl-design${item.id === design ? " is-active" : ""}`}
            onClick={() => setDesign(item.id)}
          >
            <span className="dl-design-swatch" style={{ background: item.swatch }} />
            <span className="dl-design-text">
              <strong>{item.name}</strong>
              <small>{item.tagline}</small>
            </span>
            {item.id === design && <Check size={18} aria-hidden />}
          </button>
        ))}
      </section>

      <section className="dl-section">
        <h2>Предпросмотр главной</h2>
        <nav className="dl-screen-links" aria-label="Экраны для проверки выбранного оформления">
          <Link to="/">Главная</Link>
          <Link to="/movies">Каталог фильмов</Link>
          <Link to="/title/68718?type=movie">Страница фильма</Link>
          <Link to="/search">Поиск</Link>
          <Link to="/settings">Настройки</Link>
        </nav>
        <Preview />
      </section>

      <section className="dl-section">
        <h2>Компоненты</h2>
        <div className="dl-grid">
          <div className="dl-cell">
            <h3>Кнопки</h3>
            <div className="dl-row">
              <button type="button" className="dl-btn dl-btn-primary">
                Смотреть
              </button>
              <button type="button" className="dl-btn">
                В избранное
              </button>
              <button type="button" className="dl-btn" disabled>
                Недоступно
              </button>
            </div>
          </div>
          <div className="dl-cell">
            <h3>Поля и поиск</h3>
            <input className="dl-input" placeholder="Название фильма" />
            <div className="dl-row">
              <span className="dl-chip is-active">Фильмы</span>
              <span className="dl-chip">Сериалы</span>
              <span className="dl-chip">4K</span>
            </div>
          </div>
          <div className="dl-cell">
            <h3>Диалог</h3>
            <button type="button" className="dl-btn" onClick={() => setDialog(true)}>
              Открыть окно
            </button>
            <p className="dl-note">Проверка тени, blur и анимации появления.</p>
          </div>
          <div className="dl-cell">
            <h3>Загрузка</h3>
            <div className="dl-skeleton">
              <span />
              <span />
              <span />
            </div>
          </div>
        </div>
      </section>

      {dialog && (
        <div className="dl-modal-backdrop" onClick={() => setDialog(false)} role="presentation">
          <div className="dl-modal" role="dialog" aria-modal="true" aria-label="Пример окна">
            <button type="button" className="dl-modal-close" onClick={() => setDialog(false)} aria-label="Закрыть">
              <X size={18} aria-hidden />
            </button>
            <h2>Пример модального окна</h2>
            <p>
              Оформление берётся из выбранного дизайна: фон, радиус, тень, типографика и
              анимация появления.
            </p>
            <div className="dl-row">
              <button type="button" className="dl-btn dl-btn-primary" onClick={() => setDialog(false)}>
                Понятно
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
