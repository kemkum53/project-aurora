// The hub's API for the home screen, and the key this browser uses.
//
// The key comes once in the URL (#t= from the PC shortcut, ?k= from the phone QR code) and is kept in
// localStorage. On iPhone Safari it stays in the address (and in the manifest's start_url) so "Add to Home
// Screen" gives the installed app the key too.
const urlTok = new URLSearchParams(location.hash.slice(1)).get("t") || new URLSearchParams(location.search).get("k");
// the key in the address is used only while this browser has no key of its own (enrol gives it one)
if (urlTok && !localStorage.getItem("aurora_screen")) localStorage.setItem("aurora_token", urlTok);

export const auth = { token: localStorage.getItem("aurora_token") || "" };
if (auth.token) localStorage.setItem("aurora_token", auth.token);

const UA = navigator.userAgent;
export const IOS = /iPhone|iPad|iPod/.test(UA);
const STANDALONE = (navigator as Navigator & { standalone?: boolean }).standalone
  || matchMedia("(display-mode: standalone)").matches;
/** Where a request from this page comes from: the phone's app or this screen. */
export const MY_SAT = /iPhone|iPad|Android/i.test(UA) ? "phone" : "ui";

export function keyInAddress(): void {
  const q = new URLSearchParams(location.search);
  if (IOS && !STANDALONE && auth.token) q.set("k", auth.token); else q.delete("k");
  const s = q.toString();
  history.replaceState(null, "", location.pathname + (s ? "?" + s : ""));
  const link = document.querySelector('link[rel="manifest"]') as HTMLLinkElement | null;
  if (auth.token && link) link.href = "/aurora.webmanifest?k=" + encodeURIComponent(auth.token);
}
keyInAddress();

// The gate (no key, or the key was refused) is shown by App; it listens for this.
// The state is kept here: a refused key can come back before the gate is on screen.
const gateListeners = new Set<(show: boolean) => void>();
export const gateState = { open: !auth.token };
export function onGate(fn: (show: boolean) => void): () => void {
  gateListeners.add(fn);
  fn(gateState.open);
  return () => { gateListeners.delete(fn); };
}
function gate(show: boolean) { gateState.open = show; gateListeners.forEach((f) => f(show)); }

/** A key typed at the gate or given by the screens pairing. */
export function setToken(key: string, screen?: string): void {
  auth.token = key;
  localStorage.setItem("aurora_token", key);
  if (screen !== undefined) localStorage.setItem("aurora_screen", screen);
  gate(false);
  keyInAddress();
}

export async function api<T = any>(path: string, body?: unknown): Promise<T> {
  const r = await fetch("/api/hub/" + path, {
    method: body ? "POST" : "GET", cache: "no-store",
    headers: { "Authorization": "Bearer " + auth.token, "Content-Type": "application/json" },
    body: body ? JSON.stringify(body) : undefined,
  });
  refused(r);
  return r.json();
}

/** A refused key: forgotten, and the gate comes up. */
function refused(r: Response): void {
  if (r.status !== 401) return;
  localStorage.removeItem("aurora_token"); localStorage.removeItem("aurora_screen");
  auth.token = ""; gate(true);
  throw new Error("auth");
}

/** A camera's latest frame (a JPEG); throws when the hub has none (404: no such camera, 503: no frame yet). */
export async function cameraFrame(camera: string, signal?: AbortSignal): Promise<Blob> {
  const r = await fetch("/api/hub/video?camera=" + encodeURIComponent(camera), {
    cache: "no-store", signal, headers: { "Authorization": "Bearer " + auth.token },
  });
  refused(r);
  if (!r.ok) throw new Error("frame " + r.status);
  return r.blob();
}

/** A panel's big picture by the address the hub gave it (panels.py snapshot). */
export async function hubPicture(path: string, signal?: AbortSignal): Promise<Blob> {
  const r = await fetch(path, { signal, headers: { "Authorization": "Bearer " + auth.token } });
  refused(r);
  if (!r.ok) throw new Error("picture " + r.status);
  return r.blob();
}

/** "Windows · Edge": the name a new screen asks to be added with (screens.py). */
export function screenName(): string {
  const os = /iPhone/.test(UA) ? "iPhone" : /iPad/.test(UA) ? "iPad" : /Android/.test(UA) ? "Android"
    : /Mac OS X/.test(UA) ? "Mac" : /Windows/.test(UA) ? "Windows" : /Linux/.test(UA) ? "Linux" : "";
  const br = /Edg\//.test(UA) ? "Edge" : /Firefox\//.test(UA) ? "Firefox" : /Chrome\//.test(UA) ? "Chrome"
    : /Safari\//.test(UA) ? "Safari" : "Browser";
  return (os ? os + " · " : "") + br;
}

// ------------------------------------------------------------------------------------------- the live state

export type Phase = "idle" | "listening" | "thinking" | "speaking";
export type Device = {
  id: string; name: string; kind?: string; online?: boolean; desk?: boolean; idle_s?: number | null; place?: string;
  mic?: boolean | null; speaks?: boolean;
};
export type Turn = { at: number; user?: string; assistant?: string; sat?: string };
// a step the assistant took (ok, s and detail once it ended), or its own words between steps (tool "_say", text)
export type Activity = { at: number; tool?: string; args?: Record<string, unknown>; sat?: string; result?: string;
  ok?: boolean; s?: number; detail?: string; text?: string };
export type AgentEvent = { at: number; label: string; detail?: string };
export type Agent = {
  task: string; kind?: string; state: string; goal?: string; label?: string; summary?: string; started: number;
  folder?: string; events?: AgentEvent[];
};
export type Wait = { kind?: string; app?: string; text?: string };
export type When = {
  on?: string; morning?: string; daily?: string; days?: number[]; every_min?: number; from?: string; to?: string; at?: number;
};
export type Schedule = { id: string; title: string; do: string; when: When; enabled?: boolean; next?: number };
export type ScreenReq = { pair_id: string; name: string; source: string; code: string };
export type DeviceReq = { pair_id: string; name: string; kind: string; source: string; code: string };
export type Live = {
  now: number; phases: Record<string, { phase: Phase; at: number }>; activity: Activity[];
  speech: { text: string; at: number; step: number; env: number[] } | null;
  heard: Record<string, { text: string; at: number }>; settings: Record<string, any>; features: Record<string, boolean>;
  devices: Device[]; history: Turn[]; conversation?: Turn[]; screen_requests?: ScreenReq[]; device_requests?: DeviceReq[]; wake_word?: string; voice_volume?: number;
  capabilities: Record<string, string>; schedules: Schedule[]; agents: Agent[]; waits: Wait[];
  camera?: Record<string, any> | null;
  panels?: Panel[]; confirm?: string | null; pending?: boolean;
};

// A panel on the screen (hub/app/panels.py snapshot): the blocks come in their long form.
export type Tone = "ok" | "warn" | "bad" | "info";
export type Block =
  | ["text", { value: string; size: "big" | "normal" | "small" }]
  | ["stat", { label: string; value: string; note: string | null; icon: string | null; tone: Tone | null }]
  | ["list", { items: string[]; numbered: boolean; done: number[]; failed?: number[]; skipped?: number[];
      notes?: string[]; current: number | null }]
  | ["progress", { value: number; label: string | null; tone: Tone | null }]
  | ["chart", { kind: "bar" | "line"; values: number[]; compare: number[]; labels: string[]; unit: string }]
  // art: a card the hub had drawn (an SVG past its gates, hub/app/artgate.py)
  | ["image", { src: string; alt: string; art?: boolean }]
  | ["video", { camera: string }]
  | ["timer", { seconds: number; label: string | null; left: number; running: boolean; done: boolean }]
  | ["buttons", { items: { id: string; label: string }[] }]
  | ["gauge", { label: string; value: number; max: number; unit: string; tone: Tone | null }]
  | ["table", { head: string[] | null; rows: string[][] }]
  | ["media", { title: string; artist: string; playing: boolean; progress: number | null }]
  | ["tiles", { items: { icon: string; label: string; value: string; tone: Tone | null }[] }]
  | ["toggles", { items: { id: string; label: string; on: boolean; icon: string | null }[] }]
  | ["message", { from: string; text: string; time: string }]
  | ["agenda", { items: { time: string; text: string; note: string | null }[] }]
  | ["track", { steps: string[]; at: number }]
  | ["status", { text: string; tone: Tone; icon: string | null }]
  | ["qr", { value: string; label: string | null }];
export type Panel = {
  key: string; id: string; source: string; own: boolean; sender: string; title: string | null; icon: string | null;
  tone: Tone | null; kind: "keep" | "pop" | "reply" | "widget"; where: "side" | "reply" | "full"; pinned: boolean;
  left_s: number | null; pop: number | null; seq: number; at: number; blocks: Block[];
  // a widget panel (kind "widget"): the blocks it shows per widget size; only these sizes are offered
  sizes?: Partial<Record<"xs" | "s" | "w" | "m" | "l" | "xl", number[]>> | null;
  // the parts the user may hide on a screen (none: each block, each tile)
  parts?: { id: string; label: string; block: number; item?: number }[] | null;
};
