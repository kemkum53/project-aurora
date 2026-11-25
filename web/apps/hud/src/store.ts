// The live state: /api/hub/live every 250 ms (as the old page), kept here so the reactor's drawing loop and the
// components read the same thing. Components subscribe with useLive().
import { useSyncExternalStore } from "react";

import { api, auth, type Live, type Phase } from "./api";

export const live = {
  S: null as Live | null,
  latency: 0,
  skew: 0,           // the hub's clock minus ours (ms): the speech envelope is timed by the hub
  lastOk: 0,
  focus: { sat: null as string | null, phase: "idle" as Phase },
  view: "live",
  version: 0,
};
const subs = new Set<() => void>();
export function changed(): void { live.version++; subs.forEach((f) => f()); }
export function subscribe(f: () => void): () => void { subs.add(f); return () => { subs.delete(f); }; }
export function useLive(): number { return useSyncExternalStore(subscribe, () => live.version); }

function pickFocus(S: Live) {
  let best: { sat: string; phase: Phase; at: number } | null = null;
  for (const [sat, p] of Object.entries(S.phases || {})) {
    if (p.phase !== "idle" && (!best || p.at > best.at)) best = { sat, phase: p.phase, at: p.at };
  }
  return best ? { sat: best.sat, phase: best.phase } : { sat: null, phase: "idle" as Phase };
}

let started = false;
export let polled = false;
export function startPolling(): void {
  if (started) return;
  started = true;
  const poll = async () => {
    if (!auth.token) { setTimeout(poll, 500); return; }
    const t0 = performance.now();
    try {
      const S = await api<Live>("live");
      live.latency = performance.now() - t0; live.skew = S.now * 1000 - Date.now(); live.lastOk = Date.now();
      live.S = S; live.focus = pickFocus(S);
    } catch { /* the clock shows NO CONNECTION */ }
    polled = true;
    changed();
    setTimeout(poll, 250);
  };
  void poll();
}

// ------------------------------------------------------------------------------------------- devices

export const devices = () => (live.S && live.S.devices) || [];
const SRC: Record<string, string> = { phone: "Phone", ui: "This screen", web: "Web", schedule: "Scheduled" };
/** Where a request came from: a device (by the name it reports) or one of these (English; translate with L). */
export function satName(id?: string): string {
  const d = devices().find((x) => x.id === id);
  return d ? d.name : SRC[id || ""] || id || "";
}

// Listening per device: each device's own microphone switch (its setting, on the device's side). A click shows
// at once; the device's own answer takes over after 4 s.
const micOverride: Record<string, boolean> = {};
let micUntil = 0;
export const withMic = () => devices().filter((d) => d.mic !== null && d.mic !== undefined).map((d) => d.id);
export function listening(id: string): boolean {
  if (Date.now() < micUntil && id in micOverride) return micOverride[id];
  const d = devices().find((x) => x.id === id);
  return !!(d && d.mic);
}
export async function setListening(ids: string[], on: boolean): Promise<void> {
  ids.forEach((id) => { micOverride[id] = on; });
  micUntil = Date.now() + 4000; changed();
  try { await Promise.all(ids.map((id) => api("mic", { id, on }))); } catch { micUntil = 0; changed(); }
}
