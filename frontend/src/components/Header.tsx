import { useEffect, useRef, useState } from "react";
import { Link, NavLink, useLocation } from "react-router-dom";
import SearchPanel from "./SearchPanel";

const SECTIONS = [
  { to: "/", label: "Главная", end: true },
  { to: "/pick", label: "1 из 3", cta: true },
  { to: "/movies", label: "Фильмы" },
  { to: "/series", label: "Сериалы" },
  { to: "/cartoons", label: "Мультфильмы" },
  { to: "/anime", label: "Аниме" },
  { to: "/calendar", label: "Календарь" },
  { to: "/tv", label: "ТВ" },
  { to: "/library", label: "Медиатека" },
  { to: "/downloads", label: "Загрузки" },
  { to: "/following", label: "Слежу" },
  { to: "/history", label: "История просмотра" },
];

export default function Header() {
  const [menu, setMenu] = useState(false);
  const menuRef = useRef<HTMLDivElement>(null);
  const location = useLocation();

  // переход по ссылке закрывает меню
  useEffect(() => {
    setMenu(false);
  }, [location.pathname]);

  useEffect(() => {
    if (!menu) return;
    const onDown = (event: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(event.target as Node)) {
        setMenu(false);
      }
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setMenu(false);
    };
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [menu]);

  return (
    <header className="header">
      <Link className="logo" to="/" aria-label="Kinorio">
        <img src="/logo.png" alt="Kinorio" />
      </Link>
      <SearchPanel />
      <nav className="nav">
        <div className="nav-inner">
        <NavLink to="/" end>
          Главная
        </NavLink>
        <NavLink to="/pick" className="nav-cta">
          1 из 3
        </NavLink>
        <NavLink to="/movies">Фильмы</NavLink>
        <NavLink to="/series">Сериалы</NavLink>
        <NavLink to="/cartoons">Мультфильмы</NavLink>
        <NavLink to="/anime">Аниме</NavLink>
        <NavLink to="/calendar">Календарь</NavLink>
        <NavLink to="/tv">ТВ</NavLink>
        <NavLink to="/library">Медиатека</NavLink>
        <NavLink to="/downloads">Загрузки</NavLink>
        <NavLink to="/following">Слежу</NavLink>
        <NavLink to="/history">История просмотра</NavLink>
        <NavLink
          to="/settings"
          className="nav-icon"
          aria-label="Настройки"
          title="Настройки"
        >
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden>
            <circle cx="12" cy="12" r="3.2" />
            <path d="M19.4 15a1.7 1.7 0 0 0 .34 1.87l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.7 1.7 0 0 0-1.87-.34 1.7 1.7 0 0 0-1.03 1.56V21a2 2 0 1 1-4 0v-.09a1.7 1.7 0 0 0-1.11-1.56 1.7 1.7 0 0 0-1.87.34l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06A1.7 1.7 0 0 0 4.6 15a1.7 1.7 0 0 0-1.56-1.03H3a2 2 0 1 1 0-4h.09A1.7 1.7 0 0 0 4.6 8.86a1.7 1.7 0 0 0-.34-1.87l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06A1.7 1.7 0 0 0 8.96 4.5a1.7 1.7 0 0 0 1.03-1.56V3a2 2 0 1 1 4 0v.09a1.7 1.7 0 0 0 1.03 1.56 1.7 1.7 0 0 0 1.87-.34l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.7 1.7 0 0 0-.34 1.87V9a1.7 1.7 0 0 0 1.56 1.03H21a2 2 0 1 1 0 4h-.09A1.7 1.7 0 0 0 19.4 15Z" />
          </svg>
        </NavLink>
        </div>
      </nav>
      <div className="profile" title="Локальный профиль">
        <span className="avatar">Л</span>
      </div>

      {/* на телефоне разделы прячутся в бургер справа */}
      <div className="nav-mobile" ref={menuRef}>
        <button
          type="button"
          className="nav-burger"
          aria-label="Разделы"
          aria-expanded={menu}
          onClick={() => setMenu((value) => !value)}
        >
          <span />
          <span />
          <span />
        </button>
        {menu && (
          <div className="nav-menu" role="menu">
            {SECTIONS.map((item) => (
              <NavLink
                key={item.to}
                to={item.to}
                end={item.end}
                className={item.cta ? "nav-cta" : undefined}
                role="menuitem"
              >
                {item.label}
              </NavLink>
            ))}
            <NavLink to="/settings" role="menuitem">
              Настройки
            </NavLink>
          </div>
        )}
      </div>
    </header>
  );
}
