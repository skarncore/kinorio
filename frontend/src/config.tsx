import { createContext, useContext, useEffect, useState } from "react";
import type { ReactNode } from "react";
import { ApiError, api } from "./api";
import type { Config } from "./types";

const ConfigContext = createContext<Config | null>(null);

export function ConfigProvider({ children }: { children: ReactNode }) {
  const [config, setConfig] = useState<Config | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [status, setStatus] = useState<number | null>(null);

  useEffect(() => {
    api
      .config()
      .then(setConfig)
      .catch((err) => {
        setStatus(err instanceof ApiError ? err.status : null);
        setError(String(err.message || err));
      });
  }, []);

  if (error) {
    const needsAuth = status === 401;
    return (
      <div className="boot boot-error">
        <h1>Kinorio</h1>
        {needsAuth ? (
          <>
            <p>Нужен вход по паролю.</p>
            <p>
              Браузер должен запросить логин и пароль. Если окно не появилось —
              обновите страницу и введите данные доступа.
            </p>
            <button
              className="btn btn-primary"
              type="button"
              onClick={() => window.location.reload()}
            >
              Обновить страницу
            </button>
          </>
        ) : (
          <>
            <p>Не удалось загрузить конфигурацию: {error}</p>
            <p>Проверьте, что backend запущен и доступен по /api.</p>
          </>
        )}
      </div>
    );
  }

  if (!config) {
    return (
      <div className="boot">
        <div className="boot-logo">Kinorio</div>
        <div className="spinner" />
      </div>
    );
  }

  return <ConfigContext.Provider value={config}>{children}</ConfigContext.Provider>;
}

export function useConfig(): Config {
  const config = useContext(ConfigContext);
  if (!config) throw new Error("ConfigProvider is missing");
  return config;
}
