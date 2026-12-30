import { useEffect, useRef, useState } from "react";
import { useBackHandler } from "../backHandler";
import {
  PlaybackChoice,
  cancelPlaybackChoice,
  pendingPlaybackTitle,
  resolvePlaybackChoice,
  subscribePlaybackChooser,
} from "../playbackChoice";
import { useFocusTrap } from "../useFocusTrap";

/**
 * Диалог «чем смотреть»: логотип своего плеера и Jellyfin.
 *
 * Появляется перед запуском фильма или эпизода на телевизоре: 4K-файлы
 * этому боксу не по зубам, и Jellyfin может отдать лёгкий поток.
 */
export default function PlaybackChooser() {
  const [open, setOpen] = useState(false);
  const [title, setTitle] = useState("");
  const dialogRef = useRef<HTMLDivElement>(null);
  const firstButton = useRef<HTMLButtonElement>(null);

  useEffect(
    () =>
      subscribePlaybackChooser((next) => {
        setOpen(next);
        if (next) setTitle(pendingPlaybackTitle());
      }),
    [],
  );

  useBackHandler(() => {
    if (!open) return false;
    cancelPlaybackChoice();
    return true;
  });
  useFocusTrap(dialogRef, open);

  useEffect(() => {
    if (open) firstButton.current?.focus();
  }, [open]);

  if (!open) return null;

  const choose = (choice: PlaybackChoice) => () => resolvePlaybackChoice(choice);

  return (
    <div
      className="modal-backdrop playback-backdrop"
      onClick={cancelPlaybackChoice}
      role="presentation"
    >
      <div
        className="modal playback-chooser"
        role="dialog"
        aria-modal="true"
        aria-labelledby="playback-chooser-title"
        onClick={(event) => event.stopPropagation()}
        ref={dialogRef}
        tabIndex={-1}
      >
        <h2 id="playback-chooser-title">Чем смотреть?</h2>
        {title && <p className="muted playback-chooser-title">{title}</p>}

        <div className="playback-options">
          <button
            className="playback-option"
            ref={firstButton}
            onClick={choose("cinepick")}
          >
            <img src="/logo.png" alt="" className="playback-logo" />
            <strong>CinePick</strong>
            <span className="muted">свой плеер · 5.1 AC-3</span>
          </button>

          <button
            className="playback-option"
            onClick={choose("cinepick-pcm")}
          >
            <img src="/logo.png" alt="" className="playback-logo" />
            <strong>CinePick</strong>
            <span className="muted">свой плеер · стерео PCM</span>
          </button>

          <button className="playback-option" onClick={choose("jellyfin")}>
            <span className="playback-logo playback-logo-jellyfin" aria-hidden="true">
              <svg viewBox="0 0 64 64" role="img" focusable="false">
                <defs>
                  <linearGradient id="jellyfin-mark" x1="0" y1="0" x2="1" y2="1">
                    <stop offset="0%" stopColor="#aa5cc3" />
                    <stop offset="100%" stopColor="#00a4dc" />
                  </linearGradient>
                </defs>
                <rect width="64" height="64" rx="16" fill="url(#jellyfin-mark)" />
                <path d="M26 18v28l22-14z" fill="#ffffff" />
              </svg>
            </span>
            <strong>Jellyfin</strong>
            <span className="muted">серверный поток · стерео</span>
          </button>
        </div>

        <div className="playback-chooser-actions">
          <button className="btn btn-ghost" onClick={cancelPlaybackChoice}>
            Отмена
          </button>
        </div>
      </div>
    </div>
  );
}
