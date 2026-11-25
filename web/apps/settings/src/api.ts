// The hub's API for the settings page. The hub key lives in localStorage (aurora_token); a key in the address
// (?k=) is taken only while this browser has no screen key of its own (it takes one, see adoptScreen in App).
// The first-start calls (/api/setup*) carry the setup code instead.
import i18next from "i18next";

const qs = new URLSearchParams(location.search);
if (qs.get("k")) {
  if (!localStorage.getItem("aurora_screen")) localStorage.setItem("aurora_token", qs.get("k")!);
  history.replaceState(null, "", location.pathname + location.hash);
}

let KEY = localStorage.getItem("aurora_token") || "";
export const getKey = () => KEY;
export function setKey(k: string, screen?: string) {
  KEY = k;
  localStorage.setItem("aurora_token", k);
  if (screen !== undefined) localStorage.setItem("aurora_screen", screen);
}

let SETUP_CODE = "";
export const setSetupCode = (c: string) => { SETUP_CODE = c; };

/** Called when the hub answers 401: the page asks for the key. */
let onAuth: () => void = () => {};
export const onUnauthorized = (f: () => void) => { onAuth = f; };

// eslint-disable-next-line @typescript-eslint/no-explicit-any
export async function call<T = any>(path: string, body?: unknown, opts: { auth?: boolean; raw?: boolean } = {}): Promise<T> {
  const headers: Record<string, string> = {};
  if (opts.auth !== false) headers.Authorization = "Bearer " + KEY;
  if (path.startsWith("/api/setup")) headers["X-Setup-Code"] = SETUP_CODE;
  let init: RequestInit = { headers, cache: "reload" };
  if (body !== undefined) {
    init = { method: "POST", headers, body: opts.raw ? (body as BodyInit) : JSON.stringify(body) };
    headers["Content-Type"] = opts.raw ? "application/zip" : "application/json";
  }
  const r = await fetch(path, init);
  if (r.status === 401) { localStorage.removeItem("aurora_screen"); onAuth(); throw new Error("auth"); }
  return r.json();
}

export const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

/** Waits until the hub answers again (after a restart). */
export async function waitHello(first: number) {
  await sleep(first);
  for (let i = 0; i < 60; i++) {
    try { if ((await fetch("/hello", { cache: "reload" })).ok) break; } catch { /* still down */ }
    await sleep(1000);
  }
}

/** A text that comes from the hub (a name, a note, an error): its translation when the pack has one, whole or
 *  piece by piece around " · ", as the old page translated everything it showed. */
export function tx(s: unknown): string {
  const t = String(s ?? "");
  const one = (x: string): string | null => {
    const v = i18next.getResource(i18next.language, "translation", x.replace(/\s+/g, " ").trim());
    return typeof v === "string" && v ? v : null;
  };
  if (!t.trim()) return t;
  const whole = one(t);
  if (whole != null) return whole;
  if (t.includes(" · ")) return t.split(" · ").map((p) => one(p) ?? p).join(" · ");
  return t;
}

export const code6 = (c: string) => `${c.slice(0, 3)} ${c.slice(3)}`;

export const KIND: Record<string, string> = { pc: "Computer", camera: "Camera", satellite: "Voice satellite", phone: "Phone" };
export const KIND_ORDER = ["pc", "satellite", "camera", "phone"];

export function ago(t: number | undefined, tr: (k: string, v?: Record<string, unknown>) => string) {
  const s = Math.max(0, Date.now() / 1000 - (t || 0));
  return s < 120 ? tr("now") : s < 7200 ? tr("{n} min ago", { n: Math.round(s / 60) })
    : s < 172800 ? tr("{n} h ago", { n: Math.round(s / 3600) }) : tr("{n} days ago", { n: Math.round(s / 86400) });
}

/** "Windows · Edge": the name of this browser, for a screen. */
export function screenName() {
  const ua = navigator.userAgent;
  const os = /iPhone/.test(ua) ? "iPhone" : /iPad/.test(ua) ? "iPad" : /Android/.test(ua) ? "Android"
    : /Mac OS X/.test(ua) ? "Mac" : /Windows/.test(ua) ? "Windows" : /Linux/.test(ua) ? "Linux" : "";
  const br = /Edg\//.test(ua) ? "Edge" : /Firefox\//.test(ua) ? "Firefox" : /Chrome\//.test(ua) ? "Chrome"
    : /Safari\//.test(ua) ? "Safari" : "Browser";
  return (os ? os + " · " : "") + br;
}

// ------------------------------------------------------------------------------------------------ types
// eslint-disable-next-line @typescript-eslint/no-explicit-any
export type Cfg = Record<string, any>;
export type Spec = {
  type?: string; title?: string; description?: string; enum?: string[]; enumNames?: string[]; format?: string;
  minimum?: number; maximum?: number; default?: unknown; add_title?: string;
  items?: { type?: string; properties?: Record<string, Spec> };
};
export type Plugin = {
  id: string; name: string; summary: string; enabled: boolean; running: boolean; builtin?: boolean; kind?: string; category?: string;
  schema?: { properties?: Record<string, Spec> }; settings: Record<string, unknown>; secrets_set?: string[];
};
export type Builtin = { id: string; name: string; summary: string; running: boolean };
export type Service = { id: string; title: string; engine: string; address: string; key: string; used_by: string; installed: boolean; on: boolean; reachable: boolean };
export type AdpTool = { name: string; description?: string; risk: string; permission: string; confirm?: boolean };
export type AdpDevice = {
  device_id: string; name: string; kind: string; place?: string; sw?: string; online: boolean; revoked?: boolean; last_seen_s?: number | null;
  audio?: { mic?: boolean; speaker?: boolean; listen?: boolean; speak?: boolean; mic_on?: boolean; speaker_on?: boolean };
  wants?: string[]; scopes?: string[]; tools: AdpTool[]; elevate?: string; ui?: string;
  settings?: { schema?: { properties?: Record<string, Spec> }; values?: Record<string, unknown> };
};
export type AdpPending = { pair_id: string; name: string; kind: string; source: string; code: string; wants: string[]; state: string };
export type Adp = { pending: AdpPending[]; devices: AdpDevice[] };
export type Arm = {
  id: string; name: string; kind: string; online: boolean; addr?: string; primary?: boolean; plugins: string[]; page?: string; seen?: boolean;
  audio?: { voice?: boolean; mic?: boolean; speaker?: boolean }; wake?: { allowed: boolean; ready?: boolean };
};
export type ArmReq = { id: string; name: string; kind: string; addr: string };
export type Arms = { arms: Arm[]; requests: ArmReq[] };
export type Found = { id: string; name?: string; kind?: string; addr: string; port: number; version?: string; paired?: boolean; waiting?: boolean };
export type Screen = { id: string; name: string; source: string; last_seen?: number };
export type Screens = { screens: Screen[]; requests: { pair_id: string; name: string; source: string; code: string }[]; me: string | null };
