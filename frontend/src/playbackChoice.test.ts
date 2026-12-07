import { describe, expect, it } from "vitest";
import {
  askPlaybackChoice,
  cancelPlaybackChoice,
  pendingPlaybackTitle,
  resolvePlaybackChoice,
  subscribePlaybackChooser,
} from "./playbackChoice";

describe("playbackChoice", () => {
  it("открывает диалог и отдаёт выбранный плеер", () => {
    const events: boolean[] = [];
    const choices: string[] = [];
    const unsubscribe = subscribePlaybackChooser((open) => events.push(open));

    askPlaybackChoice("Дюна", (choice) => choices.push(choice));
    expect(events).toEqual([true]);
    expect(pendingPlaybackTitle()).toBe("Дюна");

    // колбэк вызывается синхронно из обработчика клика: мост WebView жив
    resolvePlaybackChoice("jellyfin");
    expect(choices).toEqual(["jellyfin"]);
    expect(events).toEqual([true, false]);

    unsubscribe();
  });

  it("отмена не запускает воспроизведение", () => {
    const events: boolean[] = [];
    let called = false;
    const unsubscribe = subscribePlaybackChooser((open) => events.push(open));

    askPlaybackChoice("Шрек", () => {
      called = true;
    });
    cancelPlaybackChoice();
    expect(called).toBe(false);
    expect(events).toEqual([true, false]);

    unsubscribe();
  });
});
