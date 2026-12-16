import type { Dispatch, SetStateAction } from "react";
import { formatMoment } from "../../format";
import type { IptvCheckState, IptvSettings } from "../../types";
import type { IptvDraft } from "./types";

interface Props {
  iptv: IptvSettings | null;
  iptvDraft: IptvDraft;
  setIptvDraft: Dispatch<SetStateAction<IptvDraft>>;
  savingIptv: boolean;
  saveIptv: () => void;
  iptvCheck: IptvCheckState | null;
  startingIptvCheck: boolean;
  startIptvCheck: () => void;
}

export default function IptvSection({
  iptv,
  iptvDraft,
  setIptvDraft,
  savingIptv,
  saveIptv,
  iptvCheck,
  startingIptvCheck,
  startIptvCheck,
}: Props) {
  return (
    <section className="title-section">
      <h2>Телевидение (IPTV)</h2>
      <p className="muted">
        Плейлист провайдера (M3U) и программа передач (XMLTV). Каналы
        играют напрямую в браузере, сервер видео не проксирует.
      </p>
      <div className="settings-row">
        <label className="settings-field">
          <span>Плейлист M3U</span>
          <input
            className="input"
            value={iptvDraft.playlist_url}
            placeholder="https://provider.example/playlist.m3u"
            onChange={(event) =>
              setIptvDraft((prev) => ({ ...prev, playlist_url: event.target.value }))
            }
          />
        </label>
        <label className="settings-field">
          <span>Программа передач (XMLTV)</span>
          <input
            className="input"
            value={iptvDraft.epg_url}
            placeholder="https://provider.example/epg.xml"
            onChange={(event) =>
              setIptvDraft((prev) => ({ ...prev, epg_url: event.target.value }))
            }
          />
        </label>
        <label className="settings-check">
          <input
            type="checkbox"
            checked={iptvDraft.catalog_enabled}
            onChange={(event) =>
              setIptvDraft((prev) => ({
                ...prev,
                catalog_enabled: event.target.checked,
              }))
            }
          />
          Показывать каталог iptv-org (открытые ссылки, не проверены)
        </label>
        <div className="settings-actions">
          <button
            className="btn btn-primary"
            onClick={saveIptv}
            disabled={savingIptv}
          >
            {savingIptv ? "Сохраняем…" : "Сохранить"}
          </button>
        </div>
      </div>
      <p className="hint">
        {iptv?.configured
          ? "Плейлист настроен. Каналы доступны в разделе «ТВ»."
          : "Без плейлиста раздел «ТВ» покажет только подсказку."}
      </p>

      <div className="settings-row recheck-row">
        <div className="settings-head">
          <strong>
            {iptvCheck?.running
              ? `Проверка потоков · ${iptvCheck.done} из ${iptvCheck.total}`
              : "Проверка потоков не выполняется"}
          </strong>
          {iptvCheck?.running && (
            <span className="badge badge-quality">
              ок {iptvCheck.ok} · сбоев {iptvCheck.failed}
            </span>
          )}
        </div>
        {iptvCheck?.running && (
          <div className="recheck-progress">
            <div className="progress-bar">
              <div
                className="progress-fill"
                style={{
                  width: `${
                    iptvCheck.total
                      ? Math.round((iptvCheck.done / iptvCheck.total) * 100)
                      : 0
                  }%`,
                }}
              />
            </div>
            {iptvCheck.current && (
              <span className="muted">сейчас: {iptvCheck.current}</span>
            )}
          </div>
        )}
        <div className="recheck-dates">
          <span>Запуск: {formatMoment(iptvCheck?.started_at)}</span>
          <span>Завершение: {formatMoment(iptvCheck?.finished_at)}</span>
        </div>
        <p className="hint">
          Проверяет доступность и реальное качество каждого потока раз в
          6 часов. Пауза 3–6 секунд между запросами, проход занимает
          около 35–40 минут. Поток скрывается после двух неудач подряд,
          каналы остаются в источнике.
        </p>
        <div className="settings-actions">
          <button
            className="btn btn-ghost"
            onClick={startIptvCheck}
            disabled={startingIptvCheck || !!iptvCheck?.running}
          >
            {iptvCheck?.running
              ? "Проверка идёт…"
              : startingIptvCheck
                ? "Запускаем…"
                : "Проверить потоки"}
          </button>
        </div>
      </div>
    </section>
  );
}
