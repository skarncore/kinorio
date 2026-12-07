import type { ReactNode } from "react";
import { Link, NavLink } from "react-router-dom";
import { Search, Menu, Home, Film, Tv, Sparkles } from "lucide-react";
import DesignSwitcher from "./DesignSwitcher";
import { useDesign } from "./DesignProvider";

const NAV = [
  { to: "/", label: "Главная", end: true },
  { to: "/movies", label: "Фильмы" },
  { to: "/series", label: "Сериалы" },
  { to: "/cartoons", label: "Мультфильмы" },
  { to: "/anime", label: "Аниме" },
  { to: "/library", label: "Медиатека" },
  { to: "/calendar", label: "Календарь" },
  { to: "/tv", label: "ТВ" },
  { to: "/downloads", label: "Загрузки" },
];

function SearchLink() {
  return (
    <Link className="dc-search" to="/search" aria-label="Поиск">
      <Search size={18} aria-hidden />
    </Link>
  );
}

export function CinematicChrome({ children }: { children: ReactNode }) {
  return (
    <div className="dc dc-cinematic">
      <header className="dc-cine-head">
        <Link className="dc-cine-logo" to="/">
          KINORIO
        </Link>
        <nav className="dc-cine-nav">
          {NAV.slice(0, 6).map((item) => (
            <NavLink key={item.to} to={item.to} end={item.end}>
              {item.label}
            </NavLink>
          ))}
        </nav>
        <SearchLink />
        <DesignSwitcher compact />
      </header>
      <main className="dc-main">{children}</main>
    </div>
  );
}

export function GlassChrome({ children }: { children: ReactNode }) {
  const { setDesign } = useDesign();
  return (
    <div className="dc dc-glass">
      <aside className="dc-glass-rail">
        <Link className="dc-glass-logo" to="/">
          <Sparkles size={20} aria-hidden />
          <span>Kinorio</span>
        </Link>
        <nav className="dc-glass-nav">
          {NAV.slice(0, 6).map((item) => (
            <NavLink key={item.to} to={item.to} end={item.end}>
              <span className="dc-glass-dot" aria-hidden />
              {item.label}
            </NavLink>
          ))}
        </nav>
        <div className="dc-glass-rail-foot">
          <button type="button" className="dc-glass-link" onClick={() => setDesign("current")}>
            Текущий дизайн
          </button>
          <Link className="dc-glass-link" to="/design-lab">
            Design Lab
          </Link>
        </div>
      </aside>
      <div className="dc-glass-body">
        <div className="dc-glass-top">
          <span className="dc-glass-crumb">Kinorio · медиатека</span>
          <SearchLink />
          <DesignSwitcher compact />
        </div>
        <main className="dc-main">{children}</main>
      </div>
    </div>
  );
}

export function BoldChrome({ children }: { children: ReactNode }) {
  return (
    <div className="dc dc-bold">
      <header className="dc-bold-head">
        <Link className="dc-bold-logo" to="/">
          KIN<span>/</span>ORIO
        </Link>
        <nav className="dc-bold-nav">
          {NAV.slice(0, 6).map((item) => (
            <NavLink key={item.to} to={item.to} end={item.end}>
              {item.label}
            </NavLink>
          ))}
        </nav>
        <SearchLink />
        <DesignSwitcher compact />
      </header>
      <main className="dc-main">{children}</main>
    </div>
  );
}

export function MinimalChrome({ children }: { children: ReactNode }) {
  return (
    <div className="dc dc-minimal">
      <header className="dc-min-head">
        <Link className="dc-min-logo" to="/">
          Kinorio
        </Link>
        <nav className="dc-min-nav">
          {NAV.slice(0, 6).map((item) => (
            <NavLink key={item.to} to={item.to} end={item.end}>
              {item.label}
            </NavLink>
          ))}
        </nav>
        <div className="dc-min-tools">
          <SearchLink />
          <DesignSwitcher compact />
        </div>
      </header>
      <main className="dc-main">{children}</main>
    </div>
  );
}

export function DesignChrome({ children }: { children: ReactNode }) {
  const { design } = useDesign();
  if (design === "cinematic") return <CinematicChrome>{children}</CinematicChrome>;
  if (design === "glass") return <GlassChrome>{children}</GlassChrome>;
  if (design === "bold") return <BoldChrome>{children}</BoldChrome>;
  if (design === "minimal") return <MinimalChrome>{children}</MinimalChrome>;
  return <>{children}</>;
}

/** Значки для мобильного меню (используются в лаборатории). */
export const CHROME_ICONS = { Home, Film, Tv, Menu };
