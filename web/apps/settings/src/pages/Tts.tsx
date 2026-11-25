// Settings > Voice > Spoken replies: which engine speaks Aurora's replies (tts.py), the Piper voice, the cloud keys,
// a PC's voice (its engines and a voice per language) and this month's use.
import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";

import { NumberInput, Select, Switch, useToast } from "@ui/components";
import { locale, tr, useT } from "@ui/i18n";

import { useApp } from "../App";
import { call, tx } from "../api";
import * as audio from "../audio";

// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Any = any;

const svg = (d: ReactNode) => (
  <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">{d}</svg>);
const ENGINE_SVG: Record<string, ReactNode> = {
  auto: svg(<><path d="M12 3l1.8 4.7L18.5 9.5l-4.7 1.8L12 16l-1.8-4.7L5.5 9.5l4.7-1.8z" /><path d="M19 15l.8 2.2L22 18l-2.2.8L19 21l-.8-2.2L16 18l2.2-.8z" /></>),
  local: svg(<><rect x="3" y="4" width="18" height="7" rx="2" /><rect x="3" y="13" width="18" height="7" rx="2" /><path d="M7 7.5h.01M7 16.5h.01" /></>),
  device: svg(<><rect x="6" y="6" width="12" height="12" rx="2" /><path d="M9 2v4M15 2v4M9 18v4M15 18v4M2 9h4M2 15h4M18 9h4M18 15h4" /><rect x="9.5" y="9.5" width="5" height="5" rx="1" /></>),
  cloud: svg(<path d="M7 18h10.5a4 4 0 0 0 .6-7.95A6 6 0 0 0 6.3 9.2 4.5 4.5 0 0 0 7 18z" />),
};

const fmtNum = (n: number) => (n || 0).toLocaleString(locale());
function fmtSec(s: number) { s = Math.round(s || 0); return s < 90 ? `${s} s` : s < 5400 ? `${Math.round(s / 60)} min` : `${(s / 3600).toFixed(1)} h`; }

export function langName(c: string, langs: Record<string, string>) {
  try {
    const l = locale();
    const n = new Intl.DisplayNames([l], { type: "language" }).of(c) || c;
    return n.charAt(0).toLocaleUpperCase(l) + n.slice(1);
  } catch { return langs[c] || c; }
}

// ------------------------------------------------------------------------------------------- the Piper voice
/** The Piper voices of the language chosen on the Assistant page; "" is the language's own. */
export function PiperVoice() {
  const t = useT();
  const a = useApp();
  const lang = a.val("language") || "en";
  const chosen = a.val("tts_voice");
  const [r, setR] = useState<Any>(null);
  const [err, setErr] = useState(false);
  useEffect(() => {
    let live = true;
    setR(null); setErr(false);
    call(`/api/hub/voices?language=${encodeURIComponent(lang)}`).then((x) => { if (live) setR(x); }).catch(() => { if (live) setErr(true); });
    return () => { live = false; };
  }, [lang]);
  const list: Any[] = r?.voices || [];
  const shown = list.some((v) => v.name === chosen) ? chosen : "";
  // a saved voice the server lacks shows as the language's own, and is no change
  useEffect(() => {
    if (!r) return;
    if (lang === (a.cfg.language || "en") && !list.some((v) => v.name === (a.cfg.tts_voice || ""))) a.setBase("tts_voice", "");
    else a.setBase("tts_voice", undefined);
  }, [r, a.cfg]);   // eslint-disable-line react-hooks/exhaustive-deps
  const note = err ? t("Could not load the voices.") : !r ? "" : r.default && !list.some((v) => v.name === r.default) && list.length
    ? t("{x} is not offered by the speech server.", { x: r.default }) : list.length || r.default ? "" : t("No voice found for this language on the speech server.");
  const options: [string, string][] = !r ? [["", t("Loading voices")]] : [
    ["", r.default ? t("The language's own ({v})", { v: r.default }) : t("The language's own")],
    ...list.map((v) => [v.name, `${v.name}${v.installed ? "" : ` · ${t("downloaded on first use")}`}`] as [string, string])];
  return (
    <div className="f"><span>{t("Piper voice")}</span>
      <Select value={r ? shown : ""} options={options} onChange={(v) => a.set("tts_voice", v)} />
      {note ? <span className="s">{note}</span> : null}
    </div>
  );
}

// ------------------------------------------------------------------------------------------- a voice picker
function vpSub(v: Any, ln: string) {
  return [v.gender === "female" ? tr("Woman") : v.gender === "male" ? tr("Man") : "",
    v.kind === "studio" ? tr("Studio") : v.kind === "user" ? tr("Yours") : v.lang ? ln : ""].filter(Boolean).join(" · ");
}

/** A drop-down of voices; each line has its own ▶, which plays it without choosing it. */
function VoicePicker({ voices, value, onPick, canListen, listen, ln }: {
  voices: Any[]; value: string; onPick: (id: string) => void; canListen: (v: Any) => boolean; listen: (v: Any) => void; ln: string;
}) {
  const t = useT();
  const playing = audio.usePlaying();
  const [open, setOpen] = useState(false);
  const [gender, setGender] = useState("all");
  const [pos, setPos] = useState<React.CSSProperties>({});
  const btn = useRef<HTMLDivElement>(null);
  const menu = useRef<HTMLDivElement>(null);
  const cur = voices.find((v) => v.id === value);
  const playBtn = (v: Any) => (
    <button type="button" className={`vp-play${playing === "v:" + v.id ? " on" : ""}`} title={t("Listen")} aria-label={t("Listen")} disabled={!canListen(v)}
      onClick={(e) => { e.stopPropagation(); listen(v); }} />);
  // below the button when the list fits there, else above it; never taller than the room it has. It follows the
  // button while the page scrolls, and closes when the button leaves the screen.
  const place = () => {
    if (!btn.current) return;
    const r = btn.current.getBoundingClientRect(), m = 12;
    if (r.bottom < 0 || r.top > innerHeight) return setOpen(false);
    const below = innerHeight - r.bottom - m, above = r.top - m;
    const want = Math.min(460, menu.current?.scrollHeight || 460);
    const up = below < Math.min(want, 300) && above > below;
    const h = Math.max(160, Math.min(460, up ? above : below));
    setPos({ left: Math.max(m, Math.min(r.left, innerWidth - r.width - m)), width: r.width, maxHeight: h,
      top: up ? "auto" : r.bottom + 6, bottom: up ? innerHeight - r.top + 6 : "auto" });
  };
  useLayoutEffect(() => { if (open) place(); }, [open, gender]);   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => { if (!menu.current?.contains(e.target as Node) && !btn.current?.contains(e.target as Node)) setOpen(false); };
    const scroll = (e: Event) => { if (!menu.current?.contains(e.target as Node)) place(); };
    document.addEventListener("mousedown", away, true);
    document.addEventListener("scroll", scroll, true);
    window.addEventListener("resize", place);
    return () => { document.removeEventListener("mousedown", away, true); document.removeEventListener("scroll", scroll, true); window.removeEventListener("resize", place); };
  }, [open]);   // eslint-disable-line react-hooks/exhaustive-deps
  const list = voices.filter((v) => gender === "all" || v.gender === gender);
  const groups: [string, Any[]][] = [[t("{l} speakers", { l: ln }), list.filter((v) => v.kind === "reference")],
    [t("Studio voices · speak every language"), list.filter((v) => v.kind === "studio")], [t("Yours"), list.filter((v) => v.kind === "user")]];
  return (
    <>
      <div ref={btn} className={`vp-btn${open ? " open" : ""}`} role="button" tabIndex={0} onClick={() => setOpen(!open)}
        onKeyDown={(e) => { if (e.key === "Escape") setOpen(false); if (e.key === "Enter" || e.key === " ") { e.preventDefault(); setOpen(!open); } }}>
        {cur ? playBtn(cur) : null}
        <span className="grow"><span className="t">{cur ? cur.name : t("Choose a voice")}</span>{cur ? <span className="s">{vpSub(cur, ln)}</span> : null}</span>
        <span className="vp-caret">▾</span>
      </div>
      {open ? createPortal(
        <div ref={menu} className="vp-menu" style={pos}>
          <div className="vp-filter">{[["all", "All"], ["female", "Women"], ["male", "Men"]].map(([k, n]) =>
            <button key={k} type="button" className={gender === k ? "on" : ""} onClick={() => setGender(k)}>{t(n)}</button>)}</div>
          <div className="vp-scroll">
            {groups.some(([, vs]) => vs.length) ? groups.filter(([, vs]) => vs.length).map(([title, vs]) => (
              <div key={title}><div className="vp-h">{title}</div>
                {vs.map((v) => (
                  <div key={v.id} className={`vp-opt ${v.id === value ? "on" : ""}`} onClick={() => { setOpen(false); onPick(v.id); }}>
                    {playBtn(v)}
                    <span className="grow"><span className="t">{v.name}</span><span className="s">{vpSub(v, ln)}</span></span>
                    {v.id === value ? <span className="vp-check">✓</span> : null}
                  </div>))}
              </div>)) : <div className="vp-h">{t("No voice")}</div>}
          </div>
        </div>, document.body) : null}
    </>
  );
}

// ------------------------------------------------------------------------------------------- a PC's voice
export function usePcApply() {
  const a = useApp();
  const toast = useToast();
  return async (id: string, change: Record<string, unknown>, stt?: Record<string, unknown>) => {
    const r = await call("/api/hub/voice/pc", { id, change, ...(stt ? { stt } : {}) });
    if (!r.ok) { toast(tx(r.error || "Could not save"), true); return false; }
    a.setVoice((v: Any) => v && { ...v, pcs: (v.pcs || []).map((p: Any) => (p.id === id ? { ...p, status: r.pc } : p)) });
    setTimeout(() => { a.loadVoice().catch(() => {}); a.loadTts().catch(() => {}); }, 2500);
    return true;
  };
}

const sampleCache = new Map<string, string>();

function PcVoice({ pcId }: { pcId: string }) {
  const t = useT();
  const a = useApp();
  const toast = useToast();
  const apply = usePcApply();
  const [vpLang, setVpLang] = useState("");
  const V = a.voice;
  if (!V) return <p className="note">{t("Loading")}</p>;
  const pcs: Any[] = V.pcs || [];
  const pc = pcId ? pcs.find((p) => p.id === pcId) : (pcs.find((p) => p.status) || pcs[0]);
  if (!pc) return pcId ? <p className="note">{t("This device's voice cannot be managed from here: update Aurora PC on it.")}</p> : null;
  const st = pc.status;
  const head = <div className="eng-h" style={{ margin: "22px 0 10px" }}>{t("{x}'s voice", { x: pc.name })}</div>;
  if (!st) return <>{head}<p className="note">{tx(pc.online ? (pc.error || "No answer from the PC") : "The PC is off: its voice can be changed while it is on.")}</p></>;
  const engine = st.engine || (st.cfg || {}).engine || "";
  const eng = st.engines.find((e: Any) => e.id === engine);
  const state = st.installing ? t("Installing {e}: {s}", { e: (st.engines.find((e: Any) => e.id === st.installing) || {}).name || "", s: tx(st.step || "") })
    : st.state === "ready" ? t("Ready: {e} on {d}", { e: eng ? eng.name : engine, d: st.device === "cuda" ? st.gpu || "GPU" : t("the processor") })
    : st.state === "loading" ? t("Loading the model (the first time it is downloaded)")
    : st.state === "error" ? t("Could not start: {e}", { e: st.error || "" })
    : engine ? t("Off") : t("No engine installed: Aurora speaks with Piper on the hub");
  const install = (e: Any) => {
    if (!e.accept) return void apply(pc.id, { install: e.id });
    a.overlay(<>
      <p style={{ fontSize: 18, fontWeight: 600, margin: "0 0 10px" }}>{t("Install {e}", { e: e.name })}</p>
      <p>{t("{e} is free for personal, non-commercial use. By installing it you accept its licence:", { e: e.name })} <a href={e.license_url} target="_blank" rel="noreferrer">{tx(e.license)}</a></p>
      <p className="hint">{t("About {d} is downloaded (PyTorch and the model). It goes into Aurora's folder and can be removed here at any time.", { d: e.download })}</p>
      <div className="actions"><button className="btn ghost" onClick={() => a.overlay(null)}>{t("Cancel")}</button>
        <button className="btn" onClick={async () => { a.overlay(null); await apply(pc.id, { install: e.id, accept: true }); }}>{t("Accept and install")}</button></div>
    </>);
  };
  const langs: string[] = (eng || st.engines.find((e: Any) => e.default) || { languages: ["tr", "en"] }).languages;
  const lang = langs.includes(vpLang) ? vpLang : (langs.includes(V.language) ? V.language : langs[0]);
  const ln = langName(lang, a.langs);
  const voices = (st.voices || []).filter((v: Any) => !v.lang || v.lang === lang || v.kind === "user");
  const chosen = ((st.cfg || {}).voices || {})[lang] || (st.chosen || {})[lang] || st.default_voice || "";
  const preview = lang === (st.preview_lang || "tr");
  const ready = st.state === "ready";
  const listen = async (v: Any) => {
    const what = "v:" + v.id;
    if (audio.nowPlaying() === what) return audio.stop();
    audio.mark(what);
    const key = `${pc.id}|${v.id}|${lang}`;
    try {
      let src = sampleCache.get(key);
      if (!src) {
        const r = await call("/api/hub/voice/sample", { engine: pc.id, voice: v.id, language: lang });
        if (!r.audio) throw new Error(r.error || t("No sound"));
        src = `data:${r.mime || "audio/wav"};base64,${r.audio}`; sampleCache.set(key, src);
      }
      audio.play(what, src);
    } catch (e) { audio.stop(); toast((e as Error).message, true); }
  };
  return (
    <>
      {head}
      <div className="s" style={{ margin: "-4px 0 10px" }}>{state}</div>
      <div className="list">
        {st.engines.map((e: Any) => (
          <div className="row" key={e.id}>
            <div className="grow">
              <div className="t">{e.name} {e.default ? <span className="pill ok">{t("Recommended")}</span> : null} {e.installed && engine === e.id ? <span className="pill">{t("In use")}</span> : null} {e.own ? <span className="pill">{t("Yours")}</span> : null}</div>
              <div className="s">{tx(e.license)}{e.vram_mb ? " · " + t("needs {n} GB of graphics memory", { n: (e.vram_mb / 1024).toFixed(1) }) : ""}{e.download ? " · " + t("download {d}", { d: e.download }) : ""}</div>
            </div>
            {e.installed ? <>
              {engine !== e.id ? <button className="btn sm" onClick={() => void apply(pc.id, { engine: e.id })}>{t("Use")}</button> : null}
              <button className="btn ghost sm" onClick={() => void apply(pc.id, { remove: e.id })}>{t("Remove")}</button></>
              : <button className={`btn sm ${e.default ? "" : "ghost"}`} disabled={!!st.installing} onClick={() => install(e)}>{t("Install")}</button>}
          </div>))}
        <div className="row"><div className="grow"><div className="t">{t("Speak for Aurora")}</div>
          <div className="s">{t("While this PC is on, the hub sends it Aurora's replies to speak on its graphics card; when it is off, Piper on the hub speaks")}</div></div>
          <Switch checked={(st.cfg || {}).offer !== false} onChange={(v) => void apply(pc.id, { offer: v })} />
        </div>
      </div>
      {engine ? <>
        <div className="vp-form" style={{ marginTop: 16 }}>
          <div className="vp-field"><span className="vp-label">{t("Language")}</span>
            <Select value={lang} onChange={setVpLang} options={langs.map((c) => [c, langName(c, a.langs) + (c === V.language ? ` (${t("now")})` : "")] as [string, string])} /></div>
          <div className="vp-field"><span className="vp-label">{t("Voice in {l}", { l: ln })}</span>
            <VoicePicker voices={voices} value={chosen} ln={ln} canListen={(v) => (preview && v.preview) || ready}
              listen={(v) => void listen(v)} onPick={(id) => void apply(pc.id, { voices: { [lang]: id } })} /></div>
        </div>
        <p className="vp-note">{preview ? t("Press ▶ on a voice in the list to hear it without choosing it.") : ready ? t("The ▶ sample is made now in {l} (a few seconds).", { l: ln })
          : t("Samples in {l} are made once an engine is installed.", { l: ln })} {t("Each language keeps its own voice.")}</p>
      </> : null}
    </>
  );
}

// ------------------------------------------------------------------------------------------- the engines
function Usage({ T }: { T: Any }) {
  const t = useT();
  const [open, setOpen] = useState(false);
  const u = T.usage, rows = Object.entries(u.this || {}) as [string, Any][];
  if (!rows.length && !Object.keys(u.last || {}).length) return null;
  const name = (id: string) => tx((T.engines.find((e: Any) => e.id === id) || {}).name || (id === "device" ? "Graphics card (PC)" : id));
  const cloudLast = (Object.entries(u.last || {}) as [string, Any][]).filter(([k]) => ["azure", "elevenlabs", "google"].includes(k)).reduce((s, [, e]) => s + e.chars, 0);
  const q = T.elevenlabs_quota;
  const total = rows.reduce((s, [, e]) => s + (e.requests || 0), 0);
  return (
    <details className="usage" open={open} onToggle={(e) => setOpen((e.target as HTMLDetailsElement).open)}>
      <summary><span className="eng-h">{t("This month")}</span><span className="s">{t("{n} replies spoken", { n: fmtNum(total) })}</span>
        <span className="info" tabIndex={0} role="note"><span className="tip">{t("Aurora counts what it sends; the price is on the provider's bill, which is made of these characters.")}</span></span></summary>
      <div className="usage-body">
        <table><thead><tr><th /><th>{t("Replies")}</th><th>{t("Characters")}</th><th>{t("Speech")}</th><th>{t("Failed")}</th></tr></thead><tbody>
          {rows.length ? rows.map(([k, e]) => <tr key={k}><td>{name(k)}</td><td>{fmtNum(e.requests)}</td><td>{fmtNum(e.chars)}</td><td>{fmtSec(e.audio_s)}</td><td>{e.errors ? fmtNum(e.errors) : "–"}</td></tr>)
            : <tr><td colSpan={5} className="faint">{t("Nothing spoken yet this month.")}</td></tr>}
        </tbody></table>
        {cloudLast ? <div className="s">{t("Last month: {n} characters to cloud voices", { n: fmtNum(cloudLast) })}</div> : null}
        {q && q.limit ? <div className="s">{t("ElevenLabs' own count: {u} of {l} characters this period", { u: fmtNum(q.used), l: fmtNum(q.limit) })}</div> : null}
      </div>
    </details>
  );
}

function engineState(e: Any): [string, string] {
  if (e.kind === "cloud") return e.ready ? ["ok", tr("Key saved")] : ["", tr("Needs a key")];
  if (e.kind === "device") return e.ready ? ["ok", tx(e.note)] : ["", tx(e.online ? (e.note || "No voice engine yet") : "Off now")];
  return ["", tx(e.note)];
}

const DESC: Record<string, string> = {
  auto: "The PC's graphics card speaks while a PC with a voice is on; Piper on the hub otherwise. The best choice for most homes.",
  local: "Piper runs on the hub itself: always there, fast, a little robotic. It also speaks whenever another engine fails.",
  device: "This PC makes Aurora's voice on its graphics card while it is on. Its engine and a voice for each language are chosen below.",
};

export function TtsBox() {
  const t = useT();
  const a = useApp();
  const toast = useToast();
  const playing = audio.usePlaying();
  const T = a.tts;
  const [check, setCheck] = useState<{ cls: string; text: string } | null>(null);
  const [voices, setVoices] = useState<{ key: string; list: Any[] } | null>(null);
  const [checked, setChecked] = useState(false);
  const [preparing, setPreparing] = useState(false);
  const st = T?.settings || {};
  const where = a.lval("tts_where");
  const eng = T ? (T.engines.find((e: Any) => e.id === where) || T.engines[0]) : null;
  const voiceKey = !eng ? "" : eng.kind === "cloud" ? `tts_voice_${eng.id}` : eng.kind === "device" ? "tts_voice_device" : "";
  const lang = a.val("language") || a.cfg.language || "en";
  // the cloud engine's voices
  useEffect(() => {
    setCheck(null); setChecked(false); setVoices(null);
    if (!eng || !voiceKey || eng.kind === "device") return;
    let live = true;
    call(`/api/hub/tts/voices?engine=${encodeURIComponent(eng.id)}&language=${encodeURIComponent(lang)}`).then((r) => {
      if (!live) return;
      setVoices({ key: voiceKey, list: r.voices || [] });
      if (r.error) toast(t("Could not load the voices: {e}", { e: r.error }), true);
    }).catch(() => {});
    return () => { live = false; };
  }, [eng?.id, T]);   // eslint-disable-line react-hooks/exhaustive-deps

  if (a.ttsErr) return <div className="panel tts"><p className="note">{a.ttsErr}</p></div>;
  if (!T || !eng) return <div className="panel tts"><div className="note">{t("Loading")}</div></div>;
  const saved = st.tts_where || "auto";
  const speaking = T.order[0];
  const nowName = (T.engines.find((e: Any) => e.id === speaking) || { name: "Piper" }).name;
  const local = T.engines.filter((e: Any) => e.kind !== "cloud"), cloud = T.engines.filter((e: Any) => e.kind === "cloud");
  // another engine: its fields start again from what is saved (keys typed for the other one are dropped)
  const choose = (id: string) => {
    a.dropDrafts(T.engines.flatMap((e: Any) => e.keys || []), ["tts_cloud_limit", ...Object.keys(st).filter((k) => k.startsWith("tts_voice_"))]);
    a.lset("tts_where", id);
  };
  const typedKeys = () => Object.fromEntries((eng.kind === "cloud" ? eng.keys as string[] : []).map((k) => [k, a.val(k).trim()]).filter(([, v]) => v));
  const canTry = eng.kind !== "cloud" || eng.ready || checked || (eng.keys as string[]).every((k) => k.endsWith("_region") || typedKeys()[k]);
  const desc = DESC[eng.kind] ? tr(DESC[eng.kind]) : `${tx(eng.note)} ${t("The text of every reply goes to {x}.", { x: eng.name })}`;
  const isNow = eng.id === speaking || (eng.id === "auto" && where === saved);
  const voiceList = voices && voices.key === voiceKey ? voices.list : null;
  const voiceVal = a.lval(voiceKey);
  const g: Record<string, string> = { female: t("woman"), male: t("man") };
  const voiceOpts: [string, string][] = voiceList ? [["", t("Its default")], ...voiceList.map((v: Any) =>
    [v.id, `${v.name}${v.gender && g[v.gender] ? ` · ${g[v.gender]}` : ""}${v.note ? ` · ${tx(v.note)}` : ""}`] as [string, string])]
    : [[voiceVal, voiceVal || t("Loading voices")]];
  const shownVoice = voiceList ? (voiceList.some((v: Any) => v.id === voiceVal) ? voiceVal : "") : voiceVal;

  const tryIt = async () => {
    if (playing === "try") return audio.stop();          // playing: the button stops it
    setPreparing(true);
    let engine = where;
    if (engine === "auto") engine = T.order[0];
    try {
      const voice = voiceKey && eng.kind !== "device" ? shownVoice : a.val("tts_voice");
      const r = await call("/api/hub/voices/try", { language: a.val("language"), engine, voice, keys: typedKeys() });
      if (!r.audio) { audio.stop(); return toast(tx(r.error || "No sound"), true); }
      audio.mark("try");
      audio.play("try", `data:audio/wav;base64,${r.audio}`);
    } catch (e) { audio.stop(); toast((e as Error).message, true); } finally { setPreparing(false); }
  };
  const checkKey = async () => {
    setCheck({ cls: "s", text: t("Testing") });
    try {
      const r = await call("/api/hub/tts/check", { engine: eng.id, keys: typedKeys(), language: lang });
      if (!r.ok) return setCheck({ cls: "s bad", text: "✗ " + (r.missing ? t("Fill in the key and the region first.") : tx(r.error || "Failed")) });
      const q = r.quota && r.quota.limit ? " · " + t("{u} of {l} characters used this period", { u: fmtNum(r.quota.used), l: fmtNum(r.quota.limit) }) : "";
      setCheck({ cls: "s good", text: "✓ " + t("The key works: {n} voices in this language", { n: r.voices.length }) + q });
      setVoices({ key: voiceKey, list: r.voices });
      setChecked(true);
    } catch (e) { setCheck({ cls: "s bad", text: "✗ " + (e as Error).message }); }
  };
  const group = (title: string, list: Any[]) => list.length ? <>
    <div className="eng-h">{t(title)}</div>
    {list.map((e) => { const [tone, sub] = engineState(e); return (
      <button key={e.id} className={`eng ${e.id === where ? "on" : ""}`} onClick={() => choose(e.id)}>
        <span className={`ei ${e.kind}`}>{ENGINE_SVG[e.kind]}</span>
        <span className="grow"><span className="t">{tx(e.name)}</span><span className="s">{tone ? <span className={`dot ${tone}`} /> : null}{sub || ""}</span></span>
        <span className="radio" />
      </button>); })}
  </> : null;

  return (
    <div className="panel tts">
      <div className="tts-grid">
        <div className="eng-list">{group("On your devices", local)}{group("Cloud, with your key", cloud)}</div>
        <div className="tts-detail">
          <div className="td-head"><span className={`ei big ${eng.kind}`}>{ENGINE_SVG[eng.kind]}</span>
            <div className="grow"><div className="td-t">{tx(eng.name)}</div>
              <div className="td-s">{isNow ? <span className="pill ok">{t("Speaking now: {x}", { x: nowName })}</span> : where !== saved ? <span className="pill">{t("Not saved yet")}</span> : null}</div></div>
            <button className={`btn ghost${playing === "try" ? " on" : ""}`} disabled={!canTry || preparing} onClick={() => void tryIt()}>
              {preparing ? t("Preparing") : playing === "try" ? `■ ${t("Stop")}` : `▶ ${t("Listen")}`}</button></div>
          <p className="td-desc">{desc}</p>
          <div className="grid">
            {eng.kind === "cloud" ? (eng.keys as string[]).map((k) => k.endsWith("_region")
              ? <label className="f" key={k}>{t("Region")}<input type="text" value={a.val(k)} placeholder="westeurope" onChange={(e) => a.set(k, e.target.value)} /></label>
              : <label className="f" key={k}>{t("Key")}<input type="password" value={a.val(k)} placeholder={a.placeholder(k)} autoComplete="new-password" onChange={(e) => a.set(k, e.target.value)} /></label>) : null}
            {voiceKey && eng.kind !== "device" ? <div className="f"><span>{t("Voice")}</span>
              <Select value={shownVoice} options={voiceOpts} onChange={(v) => a.lset(voiceKey, v)} /></div> : null}
            {eng.kind === "local" || eng.kind === "auto" ? <PiperVoice /> : null}
          </div>
          {eng.kind === "device" || eng.kind === "auto" ? <PcVoice pcId={eng.kind === "device" ? eng.id : ""} /> : null}
          {eng.kind === "cloud" ? <div className="td-check"><button className="btn ghost" disabled={check?.cls === "s" && check.text === t("Testing")} onClick={() => void checkKey()}>{t("Test the key")}</button>
            <span className={check ? check.cls : "s"}>{check ? check.text : t(eng.ready ? "A key is saved. Testing it costs nothing." : "Paste the key, test it, then listen. Nothing is saved until you press Save.")}</span></div> : null}
          {eng.kind === "cloud" ? <label className="f" style={{ marginTop: 14, maxWidth: 320 }}>{t("Cloud voices: characters a month")}
            <NumberInput value={a.lval("tts_cloud_limit")} min={0} step={1000} integer onChange={(n) => a.lset("tts_cloud_limit", String(n))} />
            <span className="s">{t("0 = no limit. At the limit Piper speaks until the next month.")}</span></label> : null}
        </div>
      </div>
      <Usage T={T} />
    </div>
  );
}

