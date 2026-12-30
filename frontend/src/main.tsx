import React, { useEffect, useState } from "react";
import ReactDOM from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import App from "./App";
import { installChunkReload } from "./chunkReload";
import { api } from "./api";
import { ConfigProvider } from "./config";
import SetupPage from "./pages/SetupPage";
import { DesignProvider } from "./designs/DesignProvider";
import { installWebosBridge } from "./webosBridge";
import "./styles.css";
import "./designs/designs.css";

// В webOS-оболочке страница открыта во фрейме: ставим мост до isTv,
// чтобы интерфейс сразу включил ТВ-режим и кнопки «Включить».
installWebosBridge();
installChunkReload();

// На ТВ интерфейс крупный (24px корень), на десктопе — плотнее (zoom 2/3).
// Мост CinePickNative есть только в WebView приложения для ТВ.
const isTv = Boolean((window as unknown as { CinePickNative?: unknown }).CinePickNative);
// Телефон: узкий экран с грубым указателем. На нём zoom не применяем —
// иначе вьюпорт становится шире экрана (390 → 585 CSS px), медиазапросы для
// узких экранов не срабатывают и появляется горизонтальная прокрутка.
// Планшеты и ноутбуки с тачскрином остаются в десктопном режиме.
const phoneAgent = /iPhone|iPod|Windows Phone|Android.*Mobile|Mobile.*Safari/i.test(
  navigator.userAgent,
);
const touchInput =
  navigator.maxTouchPoints > 0 ||
  window.matchMedia("(pointer: coarse)").matches;
const isPhone =
  !isTv &&
  (phoneAgent ||
    (touchInput && Math.min(window.innerWidth, window.innerHeight) <= 600));
document.documentElement.dataset.device = isTv ? "tv" : isPhone ? "mobile" : "web";

function Root() {
  const [setupComplete, setSetupComplete] = useState<boolean | null>(null);

  useEffect(() => {
    api
      .setupStatus()
      .then((state) => setSetupComplete(state.complete))
      .catch(() => {
        // Ошибка статуса не должна блокировать уже работающую установку.
        setSetupComplete(true);
      });
  }, []);

  if (setupComplete === null) {
    return (
      <div className="page-loading" role="status">
        Загружаем…
      </div>
    );
  }

  if (!setupComplete) {
    return (
      <SetupPage
        onDone={() => {
          // Пароль уже задан: перезагрузка заставляет браузер один раз
          // спросить логин и пароль и запомнить их для всего origin.
          // Иначе <img> и <video> остаются без заголовка и постеры
          // отвечают 401.
          window.location.assign("/");
        }}
      />
    );
  }

  return (
    <ConfigProvider>
      <DesignProvider>
        <App />
      </DesignProvider>
    </ConfigProvider>
  );
}

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <BrowserRouter>
      <Root />
    </BrowserRouter>
  </React.StrictMode>,
);
