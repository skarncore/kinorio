import { useEffect, useState } from "react";
import { api } from "../api";
import {
  applyScale,
  applyTextSize,
  localScale,
  localTextSize,
  rememberLocally,
} from "../uiScale";
import type { TextSize, UiScale } from "../uiScale";

/** Параметры экрана: нужны, чтобы проверить масштаб и WebView на ТВ. */
const UI_SCALES = [
  { id: "compact", label: "Компактный", factor: "0.5" },
  { id: "normal", label: "Обычный", factor: "1" },
  { id: "medium", label: "Средний", factor: "0.75" },
] as const;

const TEXT_SIZES = [
  { id: "small", label: "Мелкий", factor: "22" },
  { id: "normal", label: "Обычный", factor: "24" },
  { id: "large", label: "Крупный", factor: "26" },
  { id: "xlarge", label: "Очень крупный", factor: "28" },
  { id: "xxlarge", label: "Максимальный", factor: "30" },
] as const;

export default function ScreenDiagnostics() {
  const [scale, setScale] = useState<UiScale>(
    () =>
      localScale() ??
      (document.documentElement.dataset.scale as UiScale) ??
      "normal",
  );

  useEffect(() => {
    // серверное значение — общее для устройств; локальный выбор важнее
    api
      .uiSettings()
      .then((value) => {
        if (!localScale()) {
          applyScale(value.scale);
          setScale(value.scale);
        }
        if (!localTextSize()) {
          applyTextSize(value.text_size);
          setTextSize(value.text_size);
        }
      })
      .catch(() => undefined);
  }, []);

  // выбор применяется только на этом устройстве; «для всех» — отдельно
  const persist = (nextScale: UiScale, nextText: TextSize) => {
    applyScale(nextScale);
    applyTextSize(nextText);
    rememberLocally(nextScale, nextText);
  };

  const shareForAll = () => {
    api
      .setUiSettings({ scale, text_size: textSize })
      .then(() => setShared(true))
      .catch(() => undefined);
  };

  const chooseScale = (value: UiScale) => {
    setScale(value);
    persist(value, textSize);
  };
  const [textSize, setTextSize] = useState<TextSize>(
    () =>
      localTextSize() ??
      (document.documentElement.dataset.text as TextSize) ??
      "normal",
  );
  const chooseTextSize = (value: TextSize) => {
    setTextSize(value);
    persist(scale, value);
  };
  const [shared, setShared] = useState(false);
  const [logBusy, setLogBusy] = useState(false);
  const [logError, setLogError] = useState<string | null>(null);

  const downloadLogs = async () => {
    setLogBusy(true);
    setLogError(null);
    try {
      const response = await fetch("/api/settings/diagnostics/logs");
      if (!response.ok) {
        throw new Error(`Не удалось собрать логи (HTTP ${response.status})`);
      }
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = "cinepick-logs.zip";
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(url);
    } catch (err) {
      setLogError(
        err instanceof Error ? err.message : "Не удалось собрать логи",
      );
    } finally {
      setLogBusy(false);
    }
  };
  const [db, setDb] = useState<{
    queries: number;
    slow: number;
    locked: number;
    max_ms: number;
    file_bytes?: number | null;
  } | null>(null);
  useEffect(() => {
    api.dbStats().then(setDb).catch(() => setDb(null));
  }, []);
  const [size, setSize] = useState({
    width: window.innerWidth,
    height: window.innerHeight,
  });
  useEffect(() => {
    const onResize = () =>
      setSize({ width: window.innerWidth, height: window.innerHeight });
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, []);
  const ua = navigator.userAgent;
  const chrome = /Chrome\/(\d+)/.exec(ua)?.[1] ?? "неизвестно";
  const dvh =
    typeof CSS !== "undefined" && CSS.supports
      ? CSS.supports("height", "100dvh")
      : false;
  return (
    <section className="title-section">
      <h2>Диагностика экрана</h2>
      <p className="muted">
        Значения этого окна: по ним настраивается масштаб интерфейса для 4K и
        проверяется поддержка WebView.
      </p>
      <div className="quality-choice">
        <span className="field-label">Масштаб интерфейса</span>
        <div className="chips">
          {UI_SCALES.map((item) => (
            <button
              key={item.id}
              type="button"
              className={`chip ${scale === item.id ? "selected" : ""}`}
              onClick={() => chooseScale(item.id)}
            >
              {item.label}
              <span className="muted"> {item.factor}</span>
            </button>
          ))}
        </div>
        <p className="muted">
          Сохраняется в этом браузере. «Компактный» — самый плотный,
          «Средний» — промежуточный между обычным и компактным.
        </p>
      </div>
      <div className="quality-choice">
        <span className="field-label">Размер текста</span>
        <div className="chips">
          {TEXT_SIZES.map((item) => (
            <button
              key={item.id}
              type="button"
              className={`chip ${textSize === item.id ? "selected" : ""}`}
              onClick={() => chooseTextSize(item.id)}
            >
              {item.label}
              <span className="muted"> {item.factor}px</span>
            </button>
          ))}
        </div>
        <p className="muted">
          Корневой размер шрифта. Не зависит от плотности: можно выбрать
          плотную сетку и крупный текст одновременно.
        </p>
        <button type="button" className="btn btn-ghost btn-small" onClick={shareForAll}>
          {shared ? "Сохранено для всех устройств" : "Применить для всех устройств"}
        </button>
        <p className="muted">
          По умолчанию выбор действует только в этом браузере. Кнопка выше
          делает его общим для устройств, где ещё не выбирали вручную.
        </p>
      </div>
      <dl className="release-grid">
        <div>
          <dt>Корневой шрифт</dt>
          <dd>
            {getComputedStyle(document.documentElement).fontSize}
            {scale !== "normal" && (
              <span className="muted">
                {" "}
                (на экране{" "}
                {Math.round(
                  parseFloat(
                    getComputedStyle(document.documentElement).fontSize,
                  ) *
                    (parseFloat(getComputedStyle(document.documentElement).zoom) || 1),
                )}
                px)
              </span>
            )}
          </dd>
        </div>
        <div>
          <dt>Viewport</dt>
          <dd>
            {size.width} × {size.height}
          </dd>
        </div>
        <div>
          <dt>Device pixel ratio</dt>
          <dd>{window.devicePixelRatio}</dd>
        </div>
        <div>
          <dt>WebView / Chrome</dt>
          <dd>{chrome}</dd>
        </div>
        <div>
          <dt>100dvh</dt>
          <dd>{dvh ? "поддерживается" : "нет"}</dd>
        </div>
        <div>
          <dt>База данных</dt>
          <dd>
            {db
              ? `${db.queries} запросов · медленных ${db.slow} · locked ${db.locked} · макс ${Math.round(db.max_ms)} мс`
              : "—"}
          </dd>
        </div>
        <div>
          <dt>User-Agent</dt>
          <dd className="diag-ua">{ua}</dd>
        </div>
      </dl>
      <div className="settings-row recheck-row">
        <div className="settings-head">
          <strong>Логи для поддержки</strong>
        </div>
        <p className="hint">
          Архив с логами CinePick, Prowlarr, Radarr, Sonarr, Jellyfin и
          qBittorrent. Секреты и токены перед упаковкой вырезаются.
        </p>
        {logError && <p className="form-error">{logError}</p>}
        <div className="settings-actions">
          <button
            className="btn btn-primary"
            type="button"
            onClick={() => void downloadLogs()}
            disabled={logBusy}
          >
            {logBusy ? "Собираем…" : "Скачать логи"}
          </button>
        </div>
      </div>
    </section>
  );
}
