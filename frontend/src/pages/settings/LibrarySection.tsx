import type { Dispatch, SetStateAction } from "react";
import type { SettingsOut } from "../../types";

interface Props {
  media: SettingsOut["media"];
  confirmLibrary: boolean;
  setConfirmLibrary: Dispatch<SetStateAction<boolean>>;
  refreshingLibrary: boolean;
  refreshLibrary: () => void;
}

export default function LibrarySection({
  media,
  confirmLibrary,
  setConfirmLibrary,
  refreshingLibrary,
  refreshLibrary,
}: Props) {
  return (
    <section className="title-section">
      <h2>Медиатека</h2>
      <div className="settings-media">
        <div>
          <h3>Jellyfin</h3>
          {media.jellyfin.length ? (
            <ul>
              {media.jellyfin.map((library) => (
                <li key={`${library.name}-${library.path}`}>
                  <strong>{library.name}</strong>
                  <code>{library.path}</code>
                </li>
              ))}
            </ul>
          ) : (
            <p className="muted">Библиотеки не найдены.</p>
          )}
        </div>
        <div>
          <h3>Radarr</h3>
          {media.radarr_roots.length ? (
            <ul>
              {media.radarr_roots.map((root) => (
                <li key={root}>
                  <code>{root}</code>
                </li>
              ))}
            </ul>
          ) : (
            <p className="muted">Пути не заданы.</p>
          )}
        </div>
        <div>
          <h3>Sonarr</h3>
          {media.sonarr_roots.length ? (
            <ul>
              {media.sonarr_roots.map((root) => (
                <li key={root}>
                  <code>{root}</code>
                </li>
              ))}
            </ul>
          ) : (
            <p className="muted">Пути не заданы.</p>
          )}
        </div>
      </div>
      <p className="muted">
        Пути задаются в Radarr, Sonarr и Jellyfin; здесь они только показываются.
      </p>
      <div className="library-refresh">
        <div>
          <strong>Обновление медиатеки</strong>
          <p className="muted">
            Jellyfin сам сканирует папки раз в 12 часов; CinePick держит
            список 5 минут. Если удалили фильм — запустите проверку вручную.
          </p>
        </div>
        {confirmLibrary ? (
          <div className="library-refresh-confirm">
            <span>Пересканировать библиотеку сейчас?</span>
            <button
              className="btn btn-primary"
              onClick={refreshLibrary}
              disabled={refreshingLibrary}
            >
              {refreshingLibrary ? "Запускаем…" : "Да, обновить"}
            </button>
            <button
              className="btn btn-ghost"
              onClick={() => setConfirmLibrary(false)}
              disabled={refreshingLibrary}
            >
              Отмена
            </button>
          </div>
        ) : (
          <button
            className="btn btn-ghost"
            onClick={() => setConfirmLibrary(true)}
          >
            Обновить медиатеку
          </button>
        )}
      </div>
    </section>
  );
}
