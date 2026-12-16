import type { AudioTrack } from "./types";

function channelsLabel(channels: number | null): string {
  if (!channels) return "";
  if (channels === 6) return "5.1";
  if (channels === 8) return "7.1";
  if (channels === 2) return "2.0";
  if (channels === 1) return "mono";
  return `${channels}ch`;
}

export function audioLabel(track: AudioTrack): string {
  const language = (track.language || "?").toUpperCase();
  const channels = channelsLabel(track.channels);
  return channels ? `${language} ${channels}` : language;
}

export function audioLabels(tracks: AudioTrack[] | undefined): string[] {
  const labels = (tracks || []).map(audioLabel);
  return Array.from(new Set(labels));
}
