// The hub's settings (/settings) and first start (/setup): Overview, Assistant, Voice, Language model, Devices,
// Services, Plugins, Home; the unsaved-changes bar, and the page's own window before leaving (no browser dialog).
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";

import { Button, Shell, useToast } from "@ui/components";
import { applyPack, tr, useT } from "@ui/i18n";

import {
  call, getKey, onUnauthorized, screenName, setKey, setSetupCode, sleep, waitHello,
  type Adp, type Arms, type Builtin, type Cfg, type Plugin, type Screens, type Service,
} from "./api";
import { allDevices } from "./devices";
import { llmInitial } from "./llm";
import Assistant from "./pages/Assistant";
import Devices from "./pages/Devices";
import Home from "./pages/Home";
import Model from "./pages/Model";
import Overview from "./pages/Overview";
import Plugins from "./pages/Plugins";
import Problems, { type Problem } from "./pages/Problems";
import Services from "./pages/Services";
import Vault from "./pages/Vault";
import VoicePage from "./pages/Voice";
import Wizard from "./pages/Wizard";

const PAGES: [string, string][] = [["overview", "Overview"], ["assistant", "Assistant"], ["voice", "Voice"], ["model", "Language model"],
  ["devices", "Devices"], ["services", "Services"], ["plugins", "Plugins"], ["home", "Home"], ["vault", "Vault"], ["problems", "Problems"]];

/** Secret fields: the hub never sends them; empty = keep the saved one ("saved · type to change"). */
export const isSecret = (k: string) => /(_key|_token)$/.test(k);

type Drafts = Record<string, string>;
// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Any = any;

export type Ctx = {
  cfg: Cfg; langs: Record<string, string>; wakes: Record<string, string>;
  plugins: Plugin[]; builtin: Builtin[]; services: Service[]; adp: Adp; arms: Arms; screens: Screens;
  voice: Any | null; tts: Any | null; voiceErr: string; ttsErr: string; setVoice: (f: (v: Any) => Any) => void;
  problems: Problem[]; loadProblems: () => Promise<void>;
  loadPlugins: () => Promise<Plugin[]>; loadServices: () => Promise<void>; loadAdp: () => Promise<void>;
  loadDevices: () => Promise<void>; loadScreens: () => Promise<void>; loadVoice: () => Promise<void>; loadTts: () => Promise<void>;
  refreshWakes: () => Promise<void>;
  // the form: config fields (saved with /api/hub/config) and live settings (/api/hub/settings)
  val: (k: string) => string; set: (k: string, v: string) => void; base: (k: string) => string;
  setBase: (k: string, v: string | undefined) => void; placeholder: (k: string) => string;
  lval: (k: string) => string; lset: (k: string, v: string) => void; lbase: (k: string) => string;
  dropDrafts: (keys: string[], live: string[]) => void;
  presence: string; setPresence: (p: string) => void;
  page: string; go: (p: string) => void; overlay: (n: ReactNode) => void; waitRestart: (msg: string) => Promise<void>;
  setupMode: boolean;
};
const AppCtx = createContext<Ctx>(null as unknown as Ctx);
export const useApp = () => useContext(AppCtx);

export default function App() {
  const t = useT();
  const toast = useToast();
  const [mode, setMode] = useState<"loading" | "setup" | "settings">("loading");
  const [setupData, setSetupData] = useState<Any>(null);
  const [cfg, setCfg] = useState<Cfg>({});
  const [langs, setLangs] = useState<Record<string, string>>({});
  const [wakes, setWakes] = useState<Record<string, string>>({});
  const [plugins, setPlugins] = useState<Plugin[]>([]);
  const [builtin, setBuiltin] = useState<Builtin[]>([]);
  const [services, setServices] = useState<Service[]>([]);
  const [problems, setProblems] = useState<Problem[]>([]);
  const [adp, setAdp] = useState<Adp>({ pending: [], devices: [] });
  const [arms, setArms] = useState<Arms>({ arms: [], requests: [] });
  const [screens, setScreens] = useState<Screens>({ screens: [], requests: [], me: null });
  const [voice, setVoice] = useState<Any>(null);
  const [tts, setTts] = useState<Any>(null);
  const [voiceErr, setVoiceErr] = useState("");
  const [ttsErr, setTtsErr] = useState("");
  const [page, setPage] = useState(location.hash.slice(1) || "overview");
  const [ov, setOv] = useState<ReactNode>(null);
  const [draft, setDraft] = useState<Drafts>({});
  const [ldraft, setLdraft] = useState<Drafts>({});
  const [bases, setBases] = useState<Drafts>({});
  const [presence, setPresenceState] = useState<string | null>(null);
  const [leave, setLeave] = useState<(() => void) | null>(null);
  const [saving, setSaving] = useState(false);
  const pairing = useRef(false);
  const voiceTimer = useRef(0);

  // ---------------------------------------------------------------------------------------- loading
  const loadPlugins = useCallback(async () => {
    const d = await call("/api/hub/plugins");
    setPlugins(d.plugins); setBuiltin(d.builtin || []);
    return d.plugins as Plugin[];
  }, []);
  const loadServices = useCallback(async () => { setServices((await call("/api/hub/services")).services); }, []);
  const loadProblems = useCallback(async () => {
    try { setProblems((await call("/api/hub/problems")).problems || []); } catch { /* an older hub */ }
  }, []);
  const loadScreens = useCallback(async () => {
    let r: Any;
    try { r = await call("/api/hub/screens"); } catch { return; }
    if (!r.error) setScreens(r);
  }, []);
  const loadAdp = useCallback(async () => {
    try { setAdp(await call("/api/hub/adp")); } catch { return; }
    await loadScreens();
  }, [loadScreens]);
  const loadDevices = useCallback(async () => {
    await loadAdp();
    setArms(await call("/api/hub/arms"));
  }, [loadAdp]);
  const loadVoice = useCallback(async () => {
    const v = await call("/api/hub/voice");
    setVoice(v); setVoiceErr("");
    window.clearTimeout(voiceTimer.current);
    // a PC installing or loading its voice engine: look again soon
    const busy = (v.pcs || []).some((p: Any) => p.status && (p.status.installing || p.status.state === "loading"));
    if (busy) voiceTimer.current = window.setTimeout(() => { loadVoice().catch(() => {}); }, 3000);
  }, []);
  const loadTts = useCallback(async () => { setTts(await call("/api/hub/tts")); setTtsErr(""); }, []);
  const refreshWakes = useCallback(async () => {
    const v = await call("/api/hub/voice");
    setVoice(v);
    if (v.wake?.words) setWakes(v.wake.words);
  }, []);

  const askKey = useCallback(() => {
    if (pairing.current) return;                    // a pairing is on screen: leave it
    setOv(<AskKey onKey={(k) => { setKey(k); setOv(null); void boot(); }} onPair={() => void pairScreen()} />);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Adding this browser without the hub's key (screens.py): six digits here, approved on a screen that is in.
  const pairScreen = useCallback(async () => {
    const r = await call("/api/screen/pair", { name: screenName() }, { auth: false }).catch(() => ({ error: "Could not reach Aurora" }));
    if (r.error) return toast(tr(r.error), true);
    pairing.current = true;
    let msg = (s: string) => { void s; };
    const cancel = () => {
      pairing.current = false; askKey();
      fetch("/api/screen/pair/" + encodeURIComponent(r.pair_id) + "/cancel", { method: "POST", headers: { "X-Pair-Poll": r.poll } }).catch(() => {});
    };
    setOv(<PairCode code={r.code} onBack={cancel} hook={(f) => { msg = f; }} />);
    while (pairing.current) {
      await sleep(2000);
      if (!pairing.current) return;
      let s: Any;
      try { s = await (await fetch("/api/screen/pair/" + encodeURIComponent(r.pair_id), { cache: "no-store", headers: { "X-Pair-Poll": r.poll } })).json(); }
      catch { continue; }
      if (s.state === "approved") {
        pairing.current = false; setKey(s.key, s.screen || "");
        setOv(null); toast(tr("This screen was added")); return void boot();
      }
      if (s.state === "rejected" || s.state === "expired") {
        pairing.current = false; msg(s.state === "rejected" ? "The request was rejected." : "The request expired."); return;
      }
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // A browser that came in with the hub's own key takes a key of its own: it is then listed under Screens and can
  // be removed there alone. A screen that has its own key is left as it is.
  const adoptScreen = async () => {
    if (navigator.webdriver) return;        // a test or automation browser: not a screen, it would only pile up
    try {
      const r = await call("/api/hub/screens/enrol", { name: screenName() });
      if (r.key) setKey(r.key);
      if (r.screen) localStorage.setItem("aurora_screen", r.screen);
    } catch { /* stays on the hub key */ }
  };

  const boot = useCallback(async () => {
    const hello = await (await fetch("/hello", { cache: "reload" })).json();
    if (!hello.setup) {
      // the setup code (the installer printed it): asked on the page, kept for this tab while the wizard runs
      const tryCode = async (code: string) => {
        setSetupCode(code);
        const s: Any = await call("/api/setup", undefined, { auth: false });
        if (s.setup_code) { sessionStorage.removeItem("aurora_setup_code"); return false; }
        sessionStorage.setItem("aurora_setup_code", code);
        setOv(null);
        setLangs(s.languages); setWakes(s.wake_words || {}); setSetupData(s.config); setMode("setup");
        return true;
      };
      // the installer opens /setup#code=XXXX-XXXX-XXXX: the code is entered for the user (the part after # never
      // leaves the browser), then taken out of the address
      const given = /(?:^#|&)code=([0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4})/.exec(location.hash)?.[1];
      if (given) history.replaceState(null, "", location.pathname + location.search);
      if (given && await tryCode(given.toUpperCase())) return;
      const kept = sessionStorage.getItem("aurora_setup_code");
      if (kept && await tryCode(kept)) return;
      setOv(<AskSetupCode onCode={tryCode} />);
      return;
    }
    if (!getKey()) return askKey();
    await adoptScreen();
    const c = await call("/api/hub/config");
    applyPack(c.ui);
    setCfg(c.config); setLangs(c.languages); setWakes(c.wake_words || {});
    setDraft({}); setLdraft({}); setBases({}); setPresenceState(null);
    document.title = `${c.config.assistant_name || "Aurora"} · ${tr("Settings")}`;
    setMode("settings");
    loadVoice().catch((e) => setVoiceErr(e.message));
    loadTts().catch((e) => setTtsErr(tr("Could not load the voice settings: {e}", { e: e.message })));
    await loadDevices();
    await Promise.all([loadPlugins(), loadServices(), loadProblems()]);
  }, [askKey, loadDevices, loadPlugins, loadServices, loadProblems, loadTts, loadVoice]);

  useEffect(() => {
    onUnauthorized(askKey);
    void boot();
    const hash = () => setPage(location.hash.slice(1) || "overview");
    window.addEventListener("hashchange", hash);
    return () => window.removeEventListener("hashchange", hash);
  }, [askKey, boot]);

  const waitRestart = useCallback(async (msg: string) => {
    setOv(<><div className="spinner" /><p style={{ fontWeight: 600, margin: 0 }}>{tr(msg)}</p><p className="hint">{tr("Restarting")}</p></>);
    await waitHello(2500);
    setOv(null);
    await boot();
  }, [boot]);

  // ---------------------------------------------------------------------------------------- the form
  // A field is changed when its value differs from what the hub has (cfg, or a base where the page knows better).
  const base = useCallback((k: string) => {
    if (k in bases) return bases[k];
    if (k === "push_contact") return String(cfg[k] ?? "").replace(/^mailto:/, "");
    if (k === "llm_provider" || k === "llm_url" || k === "llm_model") return llmInitial(cfg)[k];
    return String(cfg[k] ?? "");
  }, [bases, cfg]);
  const val = useCallback((k: string) => draft[k] ?? (isSecret(k) ? "" : base(k)), [draft, base]);
  const lbase = useCallback((k: string) => {
    if (k.startsWith("stt_")) return String(voice?.stt?.settings?.[k] || "auto");
    const st = tts?.settings || {};
    if (k === "tts_where") return String(st.tts_where || "auto");
    if (k === "tts_cloud_limit") return String(st.tts_cloud_limit || 0);
    return String(st[k] || "");
  }, [voice, tts]);
  const lval = useCallback((k: string) => ldraft[k] ?? lbase(k), [ldraft, lbase]);
  const placeholder = useCallback((k: string) => (cfg[`${k}_set`] ? tr("saved · type to change") : ""), [cfg]);

  const changedK = useMemo(() => Object.entries(draft).filter(([k, v]) => (isSecret(k) ? v.trim() !== "" : v.trim() !== base(k).trim())), [draft, base]);
  const changedL = useMemo(() => Object.entries(ldraft).filter(([k, v]) => v.trim() !== lbase(k).trim()), [ldraft, lbase]);
  const savedPresence = cfg.presence || "off";
  const presenceNow = presence ?? savedPresence;
  const presenceChanged = presenceNow !== savedPresence;
  const count = changedK.length + changedL.length + (presenceChanged ? 1 : 0);
  const countRef = useRef(0);
  countRef.current = mode === "settings" ? count : 0;

  const saveAll = async (): Promise<boolean> => {
    setSaving(true);
    try {
      const errors: string[] = [];
      const live = Object.fromEntries(changedL.map(([k, v]) => [k, v.trim()]));
      if (Object.keys(live).length) {
        const r = await call("/api/hub/settings", live);
        if (r.error) errors.push(r.error);
        else {
          await loadTts();
          await loadVoice().catch(() => {});
          setLdraft((d) => { const n = { ...d }; Object.keys(live).forEach((k) => delete n[k]); return n; });
        }
      }
      const body: Record<string, string> = Object.fromEntries(changedK.map(([k, v]) => [k, v.trim()]));
      if (presenceChanged) body.presence = presenceNow;
      if (!Object.keys(body).length) await loadPlugins();
      else {
        const r = await call("/api/hub/config", body);
        if (!r.ok && r.error) errors.push(r.error);
        else {
          if ((r.changed || []).includes("ui_language") && !r.restart) { countRef.current = 0; location.reload(); return true; }
          if (r.restart) { setDraft({}); setLdraft({}); setPresenceState(null); void waitRestart("Saved"); return true; }
          const c = await call("/api/hub/config");
          setCfg(c.config);
          if (tts) await loadTts();
          setDraft((d) => { const n = { ...d }; Object.keys(body).forEach((k) => delete n[k]); return n; });
          setBases((b) => { const n = { ...b }; Object.keys(body).forEach((k) => delete n[k]); return n; });
          setPresenceState(null);
          await loadPlugins();
        }
      }
      if (errors.length) { toast(errors.map((e) => tr(e)).join(" · "), true); return false; }
      toast(tr("Saved"));
      return true;
    } finally { setSaving(false); }
  };
  const discardAll = () => { setDraft({}); setLdraft({}); setPresenceState(null); };

  // before going somewhere else: the page's own window; go() runs when the user saved or chose not to
  const guard = useCallback((go: () => void) => {
    if (!countRef.current) return go();
    setLeave(() => go);
  }, []);
  const go = useCallback((p: string) => {
    if (p === (location.hash.slice(1) || "overview") && p === page) return;
    guard(() => { location.hash = p; setPage(p); window.scrollTo(0, 0); document.querySelector("main")?.scrollTo(0, 0); });
  }, [guard, page]);

  // reload keys (F5, Ctrl+R) and links away ask first; closing the tab cannot be asked without the browser's own dialog
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      const reload = e.key === "F5" || ((e.ctrlKey || e.metaKey) && (e.key === "r" || e.key === "R"));
      if (!reload || !countRef.current) return;
      e.preventDefault(); guard(() => location.reload());
    };
    const click = (e: MouseEvent) => {
      const a = (e.target as HTMLElement).closest?.("a[href]") as HTMLAnchorElement | null;
      if (!a || a.target === "_blank" || !countRef.current) return;
      e.preventDefault(); e.stopPropagation(); guard(() => { location.href = a.href; });
    };
    document.addEventListener("keydown", key, true);
    document.addEventListener("click", click, true);
    return () => { document.removeEventListener("keydown", key, true); document.removeEventListener("click", click, true); };
  }, [guard]);

  const ctx: Ctx = {
    cfg, langs, wakes, plugins, builtin, services, adp, arms, screens, voice, tts, voiceErr, ttsErr, setVoice, problems, loadProblems,
    loadPlugins, loadServices, loadAdp, loadDevices, loadScreens, loadVoice, loadTts, refreshWakes,
    val, base, placeholder, lval, lbase,
    set: (k, v) => setDraft((d) => ({ ...d, [k]: v })),
    setBase: (k, v) => setBases((b) => {
      if (v === undefined) { if (!(k in b)) return b; const n = { ...b }; delete n[k]; return n; }
      return b[k] === v ? b : { ...b, [k]: v };
    }),
    lset: (k, v) => setLdraft((d) => ({ ...d, [k]: v })),
    dropDrafts: (keys, live) => {
      if (keys.length) setDraft((d) => { if (!keys.some((k) => k in d)) return d; const n = { ...d }; keys.forEach((k) => delete n[k]); return n; });
      if (live.length) setLdraft((d) => { if (!live.some((k) => k in d)) return d; const n = { ...d }; live.forEach((k) => delete n[k]); return n; });
    },
    presence: presenceNow, setPresence: (p) => setPresenceState(p),
    page, go, overlay: setOv, waitRestart, setupMode: mode === "setup",
  };

  const all = allDevices(adp, arms);
  const online = all.filter((a) => a.online).length;
  const nav = PAGES.map(([id, title]) => ({ id, title, icon: id, count: id === "devices" && all.length ? `${online}/${all.length}` : id === "problems" && problems.length ? String(problems.length) : "" }));
  const Body = { overview: Overview, assistant: Assistant, voice: VoicePage, model: Model, devices: Devices, services: Services, plugins: Plugins, home: Home, vault: Vault, problems: Problems }[page] || Overview;

  return (
    <AppCtx.Provider value={ctx}>
      {mode === "setup" ? (
        <main className="setup-main"><Wizard cfg={setupData} /></main>
      ) : mode === "settings" ? (
        <Shell brand={(cfg.assistant_name || "Aurora").toUpperCase()} sub={t("Settings")} nav={nav} page={page} onPage={go}
          foot={<a className="btn ghost" href="/aurora">{t("Home screen")}</a>}>
          <Body />
        </Shell>
      ) : <main />}
      {mode === "settings" ? (
        <div className={`savebar${count > 0 ? " on" : ""}`} role="status">
          <span className="msg"><span className="dot" /><span>{count === 1 ? t("1 unsaved change") : t("{n} unsaved changes", { n: count })}</span></span>
          <Button kind="ghost" title={t("Back to how it was when saved")} onClick={discardAll}>{t("Reset to saved")}</Button>
          <Button disabled={saving} onClick={async () => { await saveAll(); }}>{t("Save")}</Button>
        </div>
      ) : null}
      {leave ? (
        <div className="modal" onMouseDown={(e) => { if (e.target === e.currentTarget) setLeave(null); }}>
          <div className="sheet" role="dialog" aria-modal="true" style={{ width: "min(460px, 94vw)" }}>
            <div className="top"><div className="grow"><div className="t">{t("Unsaved changes")}</div></div></div>
            <div className="mbody" style={{ padding: "16px 20px 6px" }}>
              <p style={{ margin: 0, color: "var(--dim)" }}>{t("Your changes on this page are not saved yet. Save them before you go?")}</p>
            </div>
            <div className="mfoot">
              <Button kind="ghost" onClick={() => setLeave(null)}>{t("Stay")}</Button>
              <Button kind="danger" onClick={() => { const g = leave; setLeave(null); discardAll(); countRef.current = 0; g(); }}>{t("Don't save")}</Button>
              <AutoFocusSave onClick={async () => { const g = leave; setLeave(null); if (await saveAll()) { countRef.current = 0; g(); } }} />
            </div>
          </div>
        </div>
      ) : null}
      {ov ? <div className="overlay on"><div className="panel">{ov}</div></div> : null}
    </AppCtx.Provider>
  );
}

function AutoFocusSave({ onClick }: { onClick: () => void }) {
  const t = useT();
  const ref = useRef<HTMLButtonElement>(null);
  useEffect(() => { ref.current?.focus(); }, []);
  return <button ref={ref} className="btn" onClick={onClick}>{t("Save")}</button>;
}

function AskKey({ onKey, onPair }: { onKey: (k: string) => void; onPair: () => void }) {
  const t = useT();
  const [k, setK] = useState("");
  return (
    <>
      <p style={{ fontSize: 18, fontWeight: 600, margin: "0 0 6px" }}>{t("Hub key")}</p>
      <p className="hint" style={{ margin: "0 0 14px" }}>{t("The key on the home screen.")}</p>
      <input type="password" value={k} autoFocus onChange={(e) => setK(e.target.value)}
        onKeyDown={(e) => { if (e.key === "Enter") onKey(k.trim()); }} />
      <div className="actions">
        <button className="btn ghost" onClick={onPair}>{t("I have no key · add this screen")}</button>
        <button className="btn" onClick={() => onKey(k.trim())}>{t("Sign in")}</button>
      </div>
    </>
  );
}

function AskSetupCode({ onCode }: { onCode: (code: string) => Promise<boolean> }) {
  const t = useT();
  const [c, setC] = useState("");
  const [bad, setBad] = useState(false);
  const [busy, setBusy] = useState(false);
  const go = async () => {
    const code = c.trim().toUpperCase();
    if (!code || busy) return;
    setBusy(true);
    const ok = await onCode(code).catch(() => false);
    setBusy(false);
    if (!ok) setBad(true);
  };
  return (
    <>
      <p style={{ fontSize: 18, fontWeight: 600, margin: "0 0 6px" }}>{t("Welcome to Aurora")}</p>
      <p className="hint" style={{ margin: "0 0 14px" }}>{t("Enter the setup code the installer showed (it is also in the hub's log).")}</p>
      <input value={c} autoFocus placeholder="XXXX-XXXX-XXXX" autoComplete="off" spellCheck={false}
        style={{ textAlign: "center", letterSpacing: ".12em", fontSize: 20 }}
        onChange={(e) => { setC(e.target.value); setBad(false); }}
        onKeyDown={(e) => { if (e.key === "Enter") void go(); }} />
      {bad ? <p className="hint" style={{ color: "var(--bad, #f87171)", marginTop: 8 }}>{t("That code is not right. Check it and try again.")}</p> : null}
      <div className="actions"><button className="btn" disabled={busy || !c.trim()} onClick={() => void go()}>{t("Start setup")}</button></div>
    </>
  );
}

function PairCode({ code, onBack, hook }: { code: string; onBack: () => void; hook: (f: (s: string) => void) => void }) {
  const t = useT();
  const [msg, setMsg] = useState("Waiting for approval…");
  useEffect(() => { hook(setMsg); }, [hook]);
  return (
    <>
      <p style={{ fontSize: 18, fontWeight: 600, margin: "0 0 6px" }}>{t("Add this screen")}</p>
      <p className="hint" style={{ margin: "0 0 14px" }}>{t("On a screen where Aurora is open (the home screen or Settings > Devices), find this code and approve it.")}</p>
      <p style={{ fontSize: 34, fontWeight: 650, letterSpacing: ".2em", textAlign: "center", margin: "6px 0 10px" }}>{code.slice(0, 3)} {code.slice(3)}</p>
      <p className="hint" style={{ textAlign: "center" }}>{t(msg)}</p>
      <div className="actions"><button className="btn ghost" onClick={onBack}>{t("Back")}</button></div>
    </>
  );
}
