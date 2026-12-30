import { Suspense, lazy, useEffect } from "react";
import { Navigate, Route, Routes, useLocation } from "react-router-dom";
import Header from "./components/Header";
import PlaybackChooser from "./components/PlaybackChooser";
import HomePage from "./pages/HomePage";
import DesignTitleFrame from "./designs/DesignTitleFrame";
import { useDesign } from "./designs/DesignProvider";
import { api } from "./api";
import { useSpatialNavigation } from "./useSpatialNavigation";
import { useDragScroll } from "./useDragScroll";
import {
  applyScale,
  applyTextSize,
  localScale,
  localTextSize,
} from "./uiScale";

// страницы грузятся отдельными чанками: на ТВ важен каждый килобайт
const CalendarPage = lazy(() => import("./pages/CalendarPage"));
const CatalogPage = lazy(() => import("./pages/CatalogPage"));
const DownloadsPage = lazy(() => import("./pages/DownloadsPage"));
const FinalistPage = lazy(() => import("./pages/FinalistPage"));
const FollowingPage = lazy(() => import("./pages/FollowingPage"));
const HistoryPage = lazy(() => import("./pages/HistoryPage"));
const LibraryPage = lazy(() => import("./pages/LibraryPage"));
const PersonPage = lazy(() => import("./pages/PersonPage"));
const PickPage = lazy(() => import("./pages/PickPage"));
const ReelPage = lazy(() => import("./pages/ReelPage"));
const SearchPage = lazy(() => import("./pages/SearchPage"));
const SettingsPage = lazy(() => import("./pages/SettingsPage"));
const TvPage = lazy(() => import("./pages/TvPage"));
const TitlePage = lazy(() => import("./pages/TitlePage"));
const Top3Page = lazy(() => import("./pages/Top3Page"));
const DesignLabPage = lazy(() => import("./designs/DesignLabPage"));
const DesignHome = lazy(() => import("./designs/DesignHome"));
const DesignChrome = lazy(() =>
  import("./designs/Chrome").then((module) => ({ default: module.DesignChrome })),
);

/** Новый маршрут открывается с начала страницы, а не с прошлой прокрутки. */
function ScrollToTop() {
  const { pathname } = useLocation();
  useEffect(() => {
    window.scrollTo(0, 0);
  }, [pathname]);
  return null;
}

export default function App() {
  const { design } = useDesign();
  useSpatialNavigation();
  useDragScroll();
  useEffect(() => {
    // серверный масштаб по умолчанию, если на этом устройстве не выбирали
    if (localScale() && localTextSize()) return;
    api
      .uiSettings()
      .then((value) => {
        if (!localScale()) applyScale(value.scale);
        if (!localTextSize()) applyTextSize(value.text_size);
      })
      .catch(() => undefined);
  }, []);
  const { pathname } = useLocation();
  // реел — иммерсивный режим: без шапки и подвала, видео занимает экран
  const immersive = /\/session\/[^/]+\/reel$/.test(pathname);

  const altDesign = design !== "current";
  const routes = (
    <Suspense
      fallback={
        <div className="page-loading" role="status">
          Загружаем…
        </div>
      }
    >
      <Routes>
        <Route path="/" element={altDesign ? <DesignHome /> : <HomePage />} />
        <Route path="/design-lab" element={<DesignLabPage />} />
        <Route path="/pick" element={<PickPage />} />
        <Route path="/trending" element={<CatalogPage />} />
        <Route path="/movies" element={<Navigate to="/trending?kind=movies" replace />} />
        <Route path="/series" element={<Navigate to="/trending?kind=series" replace />} />
        <Route
          path="/cartoons"
          element={<Navigate to="/trending?kind=cartoons" replace />}
        />
        <Route path="/anime" element={<Navigate to="/trending?kind=anime" replace />} />
        <Route path="/calendar" element={<CalendarPage />} />
        <Route path="/tv" element={<TvPage />} />
        <Route path="/session/:id" element={<Top3Page />} />
        <Route path="/session/:id/reel" element={<ReelPage />} />
        <Route path="/session/:id/final" element={<FinalistPage />} />
        <Route
          path="/title/:tmdbId"
          element={
            altDesign ? (
              <DesignTitleFrame>
                {(onDetailLoaded) => <TitlePage onDetailLoaded={onDetailLoaded} />}
              </DesignTitleFrame>
            ) : (
              <TitlePage />
            )
          }
        />
        <Route path="/person/:personId" element={<PersonPage />} />
        <Route path="/search" element={<SearchPage />} />
        <Route path="/history" element={<HistoryPage />} />
        <Route path="/library" element={<LibraryPage />} />
        <Route path="/downloads" element={<DownloadsPage />} />
        <Route path="/following" element={<FollowingPage />} />
        <Route path="/settings" element={<SettingsPage />} />
        <Route path="/setup" element={<Navigate to="/" replace />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </Suspense>
  );

  return (
    <div className={`app${immersive ? " app-immersive" : ""}${altDesign ? " app-design" : ""}`}>
      <ScrollToTop />
      {!immersive && !altDesign && <Header />}
      <PlaybackChooser />
      {altDesign && !immersive ? (
        <Suspense
          fallback={
            <div className="page-loading" role="status">
              Загружаем оформление…
            </div>
          }
        >
          <DesignChrome>{routes}</DesignChrome>
        </Suspense>
      ) : (
        <main className={immersive ? "main main-immersive" : "main"}>{routes}</main>
      )}
      {!immersive && !altDesign && (
        <footer className="footer">
          <span>Kinorio · self-hosted · официальные API · трейлеры YouTube</span>
          <span>
            Jellyfin ·{" "}
            <a href="https://www.themoviedb.org/" target="_blank" rel="noreferrer">
              TMDb
            </a>{" "}
            · Prowlarr · Radarr/Sonarr
          </span>
          <span className="footer-attribution">
            This product uses the TMDB API but is not endorsed or certified by
            TMDB.
          </span>
        </footer>
      )}
    </div>
  );
}
