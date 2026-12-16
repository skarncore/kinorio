import { useCallback, useState, type CSSProperties, type ReactNode } from "react";
import type { TitleDetail } from "../types";
import { useDesign } from "./DesignProvider";

/**
 * Каркас страницы фильма для альтернативных дизайнов.
 *
 * Сама страница (бизнес-логика, заявки, серии) остаётся общей — здесь только
 * подложка-постер и переменные, по которым CSS строит hero в духе выбранного
 * варианта.
 */
export default function DesignTitleFrame({
  children,
}: {
  children: (onDetailLoaded: (detail: TitleDetail) => void) => ReactNode;
}) {
  const { design } = useDesign();
  const [poster, setPoster] = useState<string | null>(null);

  // Получаем постер из того же запроса, который и так делает TitlePage:
  // не добавляем второй вызов к TMDb/backend.
  const onDetailLoaded = useCallback((detail: TitleDetail) => {
    setPoster(detail.poster_url ?? null);
  }, []);

  const style = poster
    ? ({ "--dtitle-poster": `url("${poster}")` } as CSSProperties)
    : undefined;

  return (
    <div className={`dtitle dtitle-${design}`} style={style}>
      {children(onDetailLoaded)}
    </div>
  );
}
