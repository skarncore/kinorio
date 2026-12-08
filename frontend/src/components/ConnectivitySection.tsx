import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api";
import { formatMoment } from "../format";
import type { ConnectivityHost, ConnectivityResult } from "../types";

interface Props {
  setup?: boolean;
}

interface DeviceProbe {
  id: string;
  name: string;
  host: string;
  ok: boolean;
  latency_ms: number;
}

const REFRESH_MS = 60_000;
const PROBE_TIMEOUT = 4_000;

// YouTube грузит браузер и телевизор, а не сервер CinePick. Проверяем
// картинкой: чужому домену браузер не покажет HTTP-код, но факт загрузки
// доказывает, что DNS, сеть и TLS на этом устройстве работают.
const DEVICE_HOSTS = [
  {
    id: "youtube",
    name: "YouTube",
    host: "www.youtube.com",
    probe: "https://www.youtube.com/favicon.ico",
  },
  {
    id: "youtube_thumbs",
    name: "Превью трейлеров",
    host: "i.ytimg.com",
    probe: "https://i.ytimg.com/vi/dQw4w9WgXcQ/hqdefault.jpg",
  },
];

function probeImage(url: string): Promise<{ ok: boolean; latency_ms: number }> {
  return new Promise((resolve) => {
    const started = performance.now();
    const image = new Image();
    let settled = false;
    const finish = (ok: boolean) => {
      if (settled) return;
      settled = true;
      image.onload = null;
      image.onerror = null;
      resolve({ ok, latency_ms: Math.round(performance.now() - started) });
    };
    const timer = window.setTimeout(() => finish(false), PROBE_TIMEOUT);
    image.onload = () => {
      window.clearTimeout(timer);
      finish(true);
    };
    image.onerror = () => {
      window.clearTimeout(timer);
      finish(false);
    };
    image.src = `${url}${url.includes("?") ? "&" : "?"}probe=${Date.now()}`;
  });
}

async function probeDevice(): Promise<DeviceProbe[]> {
  return Promise.all(
    DEVICE_HOSTS.map(async (host) => ({
      id: host.id,
      name: host.name,
      host: host.host,
      ...(await probeImage(host.probe)),
    })),
  );
}

function hostLabel(host: ConnectivityHost): string {
  if (!host.ips.length) return "IP не определился";
  return host.ips.join(", ");
}

interface Summary {
  tone: "ok" | "warn" | "fail";
  title: string;
  text: string;
}

function summarize(hosts: ConnectivityHost[]): Summary | null {
  if (!hosts.length) return null;
  const baseline = hosts.filter((host) => host.role === "baseline");
  const required = hosts.filter((host) => host.role === "required");
  const internet = baseline.some((host) => host.ok);
  const tmdb = required.find((host) => host.id === "tmdb_api")?.ok ?? false;

  if (internet && tmdb) {
    return {
      tone: "ok",
      title: "Интернет работает, TMDb доступен",
      text: "Сервер видит и контрольные сайты, и TMDb. Можно вставлять ключ.",
    };
  }
  if (internet && !tmdb) {
    return {
      tone: "fail",
      title: "Интернет работает, но TMDb недоступен",
      text:
        "Google или Яндекс отвечают, а api.themoviedb.org — нет. Обычно это " +
        "блокировка на стороне провайдера, DNS-заглушка или фильтрация. " +
        "Именно поэтому ключ не проходит проверку.",
    };
  }
  if (!internet && tmdb) {
    return {
      tone: "warn",
      title: "TMDb доступен, но Google и Яндекс не отвечают",
      text:
        "На работу CinePick это не влияет: TMDb нужен, а контрольные сайты — " +
        "только для диагностики.",
    };
  }
  return {
    tone: "fail",
    title: "Сервер не видит интернет",
    text:
      "Ни Google, ни Яндекс не ответили. Проверьте сеть, DNS, VPN или прокси " +
      "на сервере CinePick.",
  };
}

function ServerRow({ host }: { host: ConnectivityHost }) {
  return (
    <div className={`connectivity-row ${host.ok ? "is-ok" : "is-fail"}`}>
      <div className="connectivity-name">
        <strong>{host.name}</strong>
        <span className="muted">{host.host}</span>
      </div>
      <div className="connectivity-ips muted">{hostLabel(host)}</div>
      <div className="connectivity-status">
        {host.ok ? (
          <span className="connectivity-code">HTTP {host.status}</span>
        ) : (
          <span className="connectivity-fail">нет ответа</span>
        )}
        <span className="muted">{host.latency_ms} мс</span>
      </div>
      {!host.ok && host.message && (
        <div className="connectivity-reason">{host.message}</div>
      )}
    </div>
  );
}

function DeviceRow({ host }: { host: DeviceProbe }) {
  return (
    <div className={`connectivity-row ${host.ok ? "is-ok" : "is-fail"}`}>
      <div className="connectivity-name">
        <strong>{host.name}</strong>
        <span className="muted">{host.host}</span>
      </div>
      <div className="connectivity-ips muted">проверено в браузере</div>
      <div className="connectivity-status">
        {host.ok ? (
          <span className="connectivity-code">ответ получен</span>
        ) : (
          <span className="connectivity-fail">нет ответа</span>
        )}
        <span className="muted">{host.latency_ms} мс</span>
      </div>
      {!host.ok && (
        <div className="connectivity-reason">
          Устройство не смогло загрузить файл с этого хоста
        </div>
      )}
    </div>
  );
}

export default function ConnectivitySection({ setup = false }: Props) {
  const [data, setData] = useState<ConnectivityResult | null>(null);
  const [device, setDevice] = useState<DeviceProbe[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [expanded, setExpanded] = useState(true);
  const busyRef = useRef(false);
  const userToggled = useRef(false);

  const load = useCallback(
    async (force = false) => {
      if (busyRef.current) return;
      busyRef.current = true;
      setBusy(true);
      setError(null);
      try {
        const serverPromise = setup
          ? api.setupConnectivity(force)
          : api.systemConnectivity(force);
        const [server, local] = await Promise.allSettled([
          serverPromise,
          probeDevice(),
        ]);
        if (server.status === "fulfilled") {
          setData(server.value);
        } else {
          setError(
            server.reason instanceof Error
              ? server.reason.message
              : "Проверка недоступна",
          );
        }
        if (local.status === "fulfilled") {
          setDevice(local.value);
        }
      } finally {
        busyRef.current = false;
        setBusy(false);
      }
    },
    [setup],
  );

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    const timer = window.setInterval(() => {
      if (document.visibilityState === "visible") void load();
    }, REFRESH_MS);
    const onVisible = () => {
      if (document.visibilityState === "visible") void load();
    };
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [load]);

  const hosts = data?.hosts ?? [];
  const summary = summarize(hosts);
  const summaryTone = summary?.tone;
  const baseline = hosts.filter((host) => host.role === "baseline");
  const required = hosts.filter((host) => host.role === "required");

  // Всё хорошо — подробности свёрнуты; есть проблема — раскрыты.
  // Ручной выбор пользователя автообновление не перебивает.
  useEffect(() => {
    if (!summaryTone || userToggled.current) return;
    setExpanded(summaryTone !== "ok");
  }, [summaryTone]);

  const toggle = () => {
    userToggled.current = true;
    setExpanded((value) => !value);
  };

  return (
    <section className="title-section setup-connectivity">
      <h2>Доступ к внешним адресам</h2>
      <p className="muted">
        Google и Яндекс — контрольные точки: если они отвечают, интернет на
        сервере есть. TMDb нужен CinePick, поэтому проверяется тоже с сервера.
        YouTube проверяется на этом устройстве: трейлеры играет браузер или
        телевизор, а не сервер.
      </p>
      {summary && (
        <div className={`connectivity-summary is-${summary.tone}`} role="status">
          <div className="connectivity-summary-head">
            <strong>{summary.title}</strong>
            <button
              type="button"
              className={`connectivity-toggle${expanded ? " is-open" : ""}`}
              onClick={toggle}
              aria-expanded={expanded}
              aria-controls="connectivity-details"
              aria-label={
                expanded ? "Скрыть подробности" : "Показать подробности"
              }
              title={expanded ? "Скрыть подробности" : "Показать подробности"}
            >
              <svg
                viewBox="0 0 24 24"
                width="16"
                height="16"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                strokeLinecap="round"
                strokeLinejoin="round"
                aria-hidden
              >
                <path d="M6 9l6 6 6-6" />
              </svg>
            </button>
          </div>
          <p>{summary.text}</p>
        </div>
      )}
      {expanded && (
      <>
      <div className="connectivity-list" id="connectivity-details">
        <div className="connectivity-group">Интернет на сервере</div>
        {baseline.map((host) => (
          <ServerRow key={host.id} host={host} />
        ))}

        <div className="connectivity-group">Нужно CinePick</div>
        {required.map((host) => (
          <ServerRow key={host.id} host={host} />
        ))}

        <div className="connectivity-group">Это устройство</div>
        {device.map((host) => (
          <DeviceRow key={host.id} host={host} />
        ))}

        {!data && busy && (
          <div className="page-center">
            <div className="spinner" />
          </div>
        )}
      </div>
      <div className="service-check-actions">
        <button
          type="button"
          className="btn btn-ghost"
          onClick={() => void load(true)}
          disabled={busy}
        >
          {busy ? "Проверяем…" : "Проверить"}
        </button>
        {data?.checked_at && (
          <span className="muted">проверено {formatMoment(data.checked_at)}</span>
        )}
      </div>
      </>
      )}
      {error && <p className="form-error">{error}</p>}
    </section>
  );
}
