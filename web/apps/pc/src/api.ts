// Aurora PC's local API (pc/agent.py, 127.0.0.1:8790). Every call carries the page's own key: it is put into
// index.html when the app serves it (a new one at every start), so a web site in the browser cannot drive it (CSRF).
import { tr, type UiPack } from "@ui/i18n";

const meta = document.querySelector('meta[name="aurora-key"]') as HTMLMetaElement | null;
const PAGE_KEY = meta?.content || "";

export async function api<T = any>(path: string, body?: unknown, raw?: boolean): Promise<T> {
  const headers: Record<string, string> = { "X-Aurora-Key": PAGE_KEY };
  const opt: RequestInit = body === undefined
    ? { cache: "reload", headers }
    : { method: "POST", headers: { ...headers, "Content-Type": raw ? "application/zip" : "application/json" },
        body: raw ? (body as BodyInit) : JSON.stringify(body) };
  const r = await fetch(path, opt);
  if (r.status === 403) {
    // the app restarted (a new page key): this page is out of date
    window.dispatchEvent(new CustomEvent("aurora-toast", { detail: { text: tr("Page is out of date: reloading"), bad: true } }));
    setTimeout(() => location.reload(), 1200);
  }
  return r.json();
}

export type Capability = { id: string; title: string; summary: string; group: string; on: boolean; used_by: string[] };
export type Plugin = {
  id: string; name: string; summary: string; enabled: boolean; state: string; builtin: boolean; error?: string;
  remote?: string; auth?: string; capabilities: string[]; tools: string[]; keys?: string[];
  schema?: { properties?: Record<string, FieldSpec> }; settings: Record<string, unknown>;
  abilities?: { title: string; summary?: string }[];
};
export type FieldSpec = { type?: string; title?: string; description?: string; enum?: string[]; enum_titles?: string[];
  minimum?: number; maximum?: number };
export type Adp = {
  state: "connected" | "connecting" | "offline" | "pairing" | "unpaired" | "hub_changed"; code?: string; error?: string;
  hub?: string; hub_addr?: string; device_id?: string;
  aurora?: { listen?: boolean; speak?: boolean; language?: string; wake_word?: string };
};
export type Stt = {
  state: string; label?: string; last_ms?: number; model?: string; error?: string; gpu?: string; vram_mb?: number; cuda?: boolean;
  cfg: { device: string; model: string; offer: boolean };
};
export type TtsVoice = {
  id: string; name: string; gender?: string; lang?: string; kind?: "studio" | "reference" | "user";
  engines?: string[]; previews?: Record<string, string>;
};
export type TtsEngine = {
  id: string; name: string; license: string; license_url: string; accept: boolean; download: string; vram_mb: number;
  default: boolean; installed: boolean; fits: boolean; languages: string[];
};
export type Tts = {
  state: string; engine: string; error: string; installing: string; step: string; last_ms: number | null; device?: string;
  engines: TtsEngine[]; gpu?: string; cuda: boolean; vram_mb: number; free_mb: number;
  cfg: { engine: string; voice: string; voices?: Record<string, string>; offer: boolean }; voices: TtsVoice[]; default_voice: string;
  language?: string; preview_lang?: string; chosen?: Record<string, string>;
};
export type State = {
  config: { name: string; place?: string; primary?: boolean; adp_hub?: string; ui_language?: string };
  version: string; now: number; adp: Adp; plugins: Plugin[]; capabilities: Capability[]; user_plugins: string;
  stt?: Stt; tts?: Tts; ui?: UiPack;
};
