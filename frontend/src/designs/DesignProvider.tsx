import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { api } from "../api";
import {
  DESIGN_STORAGE_KEY,
  isDesignId,
  type DesignId,
} from "./registry";

interface DesignContextValue {
  design: DesignId;
  setDesign: (next: DesignId) => void;
}

const DesignContext = createContext<DesignContextValue>({
  design: "current",
  setDesign: () => undefined,
});

function readStored(): DesignId | null {
  try {
    const value = localStorage.getItem(DESIGN_STORAGE_KEY);
    if (isDesignId(value)) return value;
  } catch {
    // localStorage может быть недоступен (приватный режим WebView)
  }
  return null;
}

export function DesignProvider({ children }: { children: ReactNode }) {
  const initialLocal = useRef<DesignId | null>(readStored());
  const userChanged = useRef(false);
  const [design, setDesignState] = useState<DesignId>(
    () => initialLocal.current ?? "current",
  );

  // локального выбора нет — берём оформление по умолчанию с сервера
  useEffect(() => {
    if (initialLocal.current) return;
    api
      .uiSettings()
      .then((value) => {
        if (userChanged.current || !isDesignId(value.design)) return;
        setDesignState(value.design);
        try {
          localStorage.setItem(DESIGN_STORAGE_KEY, value.design);
        } catch {
          // выбор с сервера останется в памяти до закрытия страницы
        }
      })
      .catch(() => undefined);
  }, []);

  useEffect(() => {
    // data-design на <html>: все стили вариантов живут под этим атрибутом
    document.documentElement.dataset.design = design;
    document.body.dataset.design = design;
    // Не записываем временный fallback "current" до того, как пришёл сервер.
    if (initialLocal.current === null && !userChanged.current) return;
    try {
      localStorage.setItem(DESIGN_STORAGE_KEY, design);
    } catch {
      // не критично: выбор просто не переживёт перезагрузку
    }
  }, [design]);

  const setDesign = useCallback((next: DesignId) => {
    userChanged.current = true;
    setDesignState(next);
    // запоминаем на сервере как значение по умолчанию для новых устройств
    api.setUiDesign(next).catch(() => undefined);
  }, []);

  const value = useMemo(() => ({ design, setDesign }), [design, setDesign]);
  return <DesignContext.Provider value={value}>{children}</DesignContext.Provider>;
}

export function useDesign(): DesignContextValue {
  return useContext(DesignContext);
}
