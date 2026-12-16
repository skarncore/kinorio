import { useEffect, useState } from "react";

interface Health {
  version?: string;
}

export default function AboutSection() {
  const [version, setVersion] = useState<string | null>(null);

  useEffect(() => {
    fetch("/api/health")
      .then((response) => (response.ok ? (response.json() as Promise<Health>) : null))
      .then((data) => setVersion(data?.version ?? null))
      .catch(() => setVersion(null));
  }, []);

  return (
    <section className="title-section">
      <h2>О программе</h2>
      <p className="muted">
        CinePick (репозиторий Kinorio) — self-hosted помощник выбора фильма для
        домашнего медиасервера. Не заменяет Jellyfin, Radarr, Sonarr или
        Prowlarr, а собирает их в один TV-friendly интерфейс.
      </p>
      <dl className="about-grid">
        <dt>Версия</dt>
        <dd>{version ?? "—"}</dd>
        <dt>Лицензия</dt>
        <dd>MIT</dd>
        <dt>Исходный код</dt>
        <dd>
          <a href="https://github.com/skarncore/kinorio" rel="noreferrer">
            github.com/skarncore/kinorio
          </a>
        </dd>
        <dt>Сервисы</dt>
        <dd>Jellyfin, Radarr, Sonarr, Prowlarr, Jellyseerr, qBittorrent</dd>
        <dt>Данные</dt>
        <dd>TMDb</dd>
      </dl>
      <p className="hint">
        Названия, постеры и метаданные предоставлены TMDb. CinePick не связан с
        TMDb и не одобрен ею. Постеры принадлежат их правообладателям.
      </p>
    </section>
  );
}
