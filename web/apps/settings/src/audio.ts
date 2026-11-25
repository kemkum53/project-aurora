// One sound at a time on the voice page: the "Listen" button of an engine, or a voice's ▶ in a list.
import { useSyncExternalStore } from "react";

let audio: HTMLAudioElement | null = null;
let playing = "";                 // "try" (the Listen button), "v:<voice id>" (a ▶), or "" (nothing)
const subs = new Set<() => void>();
const emit = () => subs.forEach((f) => f());

export function stop() {
  if (audio) { audio.pause(); audio = null; }
  playing = ""; emit();
}

/** Marks what is about to play (the button shows Stop at once), before the sound is ready. */
export function mark(what: string) { stop(); playing = what; emit(); }

/** Plays src for what, unless something else was started meanwhile. */
export function play(what: string, src: string) {
  if (playing !== what) return;
  if (audio) audio.pause();
  const a = new Audio(src);
  audio = a;
  a.onended = a.onerror = () => { if (audio === a) stop(); };
  a.play().catch(() => {});        // stopped before it began
}

export const nowPlaying = () => playing;

export function usePlaying(): string {
  return useSyncExternalStore((f) => { subs.add(f); return () => { subs.delete(f); }; }, () => playing);
}
