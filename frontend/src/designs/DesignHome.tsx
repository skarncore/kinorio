import { lazy, Suspense } from "react";
import { useDesign } from "./DesignProvider";

const CinematicHome = lazy(() => import("./homes/CinematicHome"));
const GlassHome = lazy(() => import("./homes/GlassHome"));
const BoldHome = lazy(() => import("./homes/BoldHome"));
const MinimalHome = lazy(() => import("./homes/MinimalHome"));

function DesignHomeFallback() {
  return (
    <div className="design-home-loading" role="status" aria-label="Загружаем дизайн">
      <span />
      <span />
      <span />
    </div>
  );
}

/** Главная выбранного дизайна; для «current» используется существующая HomePage. */
export default function DesignHome() {
  const { design } = useDesign();
  let Screen = CinematicHome;
  if (design === "glass") Screen = GlassHome;
  if (design === "bold") Screen = BoldHome;
  if (design === "minimal") Screen = MinimalHome;
  return (
    <Suspense fallback={<DesignHomeFallback />}>
      <Screen />
    </Suspense>
  );
}
