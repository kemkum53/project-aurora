// LIVE: the chat and the system's numbers; the reactor, the state, the caption and the typed request; the devices,
// the jobs and what waits for the user, and the activity.
import { useEffect, useLayoutEffect, useRef, useState } from "react";

import { api, MY_SAT, type Agent, type Live as LiveT } from "../api";
import { CAN_RECORD, hush, playing, playWav, recording, startRec, stopRec, unlockAudio, type MicState } from "../audio";
import { Frame, Sure, satUp, useLiveWhen } from "../common";
import { AST, clean, describe, fullReply, hm, hms, ICON, KIND, MIC_OFF, MIC_ON, PHASE, shortGoal, Svg, taskNote, WAITK } from "../labels";
import { Reactor } from "../Reactor";
import { devices, listening, live, satName, setListening, withMic } from "../store";
import { L, useTx } from "../tx";

/** "12 min" / "1 h 5 min" since t (the hub's clock). */
export function useMins() {
  const { t } = useTx();
  return (at: number) => {
    const m = Math.max(0, Math.round(((live.S?.now || Date.now() / 1000) - at) / 60));
    return m < 60 ? t("{n} min", { n: m }) : t("{h} h {m} min", { h: Math.floor(m / 60), m: m % 60 });
  };
}

export default function Live({ active }: { active: boolean }) {
  useLiveWhen(active);
  const S = live.S;
  return (
    <div className={`view v-live${active ? " on" : ""}`}>
      <div className="col">
        <Chat S={S} />
        <System S={S} />
      </div>
      <div className="center">
        <Reactor />
        <PhaseLine />
        <Caption />
        <Cmd />
      </div>
      <div className="col">
        <Devices />
        <Agents S={S} />
        <Activity S={S} />
      </div>
    </div>
  );
}

// ------------------------------------------------------------------------------------------- the chat

function Chat({ S }: { S: LiveT | null }) {
  const { t } = useTx();
  const [open, setOpen] = useState<Set<string>>(() => new Set());
  const [cleared, setCleared] = useState<"" | "busy" | "done">("");
  const box = useRef<HTMLDivElement>(null);
  const atEnd = useRef(true), first = useRef(true);
  const conv = (S && (S.conversation || S.history)) || [];
  const sig = conv.map((x) => `${x.at}:${(x.assistant || "").length}`).join(",") + "|" + [...open].join(",");
  useLayoutEffect(() => {
    const el = box.current!;
    if (atEnd.current || first.current) el.scrollTop = el.scrollHeight;
    if (conv.length) first.current = false;
  }, [sig]);
  const toggle = (k: string) => setOpen((o) => { const n = new Set(o); if (n.has(k)) n.delete(k); else n.add(k); return n; });
  const forget = async () => {
    setCleared("busy");
    try { await api("forget", { sat: "ui" }); setCleared("done"); } catch { setCleared("busy"); }
    setTimeout(() => setCleared(""), 1500);
  };
  return (
    <Frame style={{ flex: 1, minHeight: 0 }} title={<>{t("CHAT")}
      <button className="mini" title={t("Clears Aurora's short-term memory")} disabled={!!cleared} onClick={forget}>
        {cleared === "done" ? t("CLEARED") : t("CLEAR")}</button></>}>
      <div className="log scroll" ref={box}
        onScroll={(e) => { const el = e.currentTarget; atEnd.current = el.scrollHeight - el.scrollTop - el.clientHeight < 120; }}>
        {conv.length ? conv.map((x) => {
          const note = taskNote(x.user), meta = `${hm(x.at)} · ${L(satName(x.sat))}`, reply = fullReply(x.assistant);
          const long = reply.length > 420, key = String(x.at);
          return (
            <div key={key} style={{ display: "contents" }}>
              {note !== null ? <div className="sys">✓ {note ? t("{x} finished", { x: note }) : t("Background task finished")}</div>
                : x.user ? <div className="b me">{x.user}<time>{meta}</time></div> : null}
              {reply ? <div className={`b ai${long ? " long" : ""}${open.has(key) ? " open" : ""}`} data-more={t("See all ›")}
                onClick={long ? () => toggle(key) : undefined}>{reply}{note !== null ? <time>{meta}</time> : null}</div> : null}
            </div>
          );
        }) : <div className="empty">{t("No conversation yet")}</div>}
      </div>
    </Frame>
  );
}

function System({ S }: { S: LiveT | null }) {
  const { t } = useTx();
  const caps = S?.capabilities || {};
  const tools = S ? (S.activity || []).filter((a) => S.now - a.at < 60).length : 0;
  const off = Object.values(S?.features || {}).filter((v) => !v).length;
  return (
    <Frame style={{ flex: "none" }} title={t("SYSTEM")}>
      <div className="stat">{t("Speech recognition")} <b>{caps.stt ? L(caps.stt) : "-"}</b></div>
      <div className="stat">{t("Latency")} <b>{S ? t("{n} ms", { n: Math.round(live.latency) }) : "-"}</b></div>
      <div className="stat">{t("Tools, last 1 min")} <b>{tools}</b></div>
      <div className="stat">{t("Memory")} <b>{S ? `${t("{n} turns", { n: (S.history || []).length })} · ${t("{n} min", { n: S.settings ? S.settings.history_min : 30 })}` : "-"}</b></div>
      <div className="stat">{t("Features off")} <b>{off}</b></div>
    </Frame>
  );
}

// ------------------------------------------------------------------------------------------- the middle

function PhaseLine() {
  const { t } = useTx();
  const f = live.focus;
  const deaf = !withMic().some(listening);
  const muted = deaf && f.phase === "idle";
  return (
    <div className={`phase${muted ? " muted" : ""}`}>
      {muted ? t("LISTENING OFF") : t(PHASE[f.phase])}<small>{f.sat ? satUp(f.sat) : ""}</small>
    </div>
  );
}

/** What was heard and the reply, the reply typed out two letters at a time. */
function Caption() {
  const S = live.S, f = live.focus;
  const last = S && S.history && S.history[S.history.length - 1];
  let heard = "", reply = "", key = "";
  if (S) {
    if (f.phase !== "idle" && f.sat && S.heard[f.sat] && S.now - S.heard[f.sat].at < 30) heard = S.heard[f.sat].text;
    else if (last && S.now - last.at < 45) heard = last.user || "";
    if (f.phase === "speaking" && S.speech) { reply = S.speech.text; key = "s" + S.speech.at; }
    else if (f.phase === "idle" && last && S.now - last.at < 45) { reply = clean(last.assistant); key = "h" + last.at; }
  }
  const typed = useRef({ key: "", text: "", shown: 0 });
  if (key !== typed.current.key) typed.current = { key, text: reply, shown: 0 };
  const [, tick] = useState(0);
  const thinking = f.phase === "thinking";
  const busy = typed.current.shown < typed.current.text.length || thinking;
  useEffect(() => {
    if (!busy) return;
    const id = setInterval(() => {
      const ty = typed.current;
      if (ty.shown < ty.text.length) ty.shown = Math.min(ty.text.length, ty.shown + 2);
      tick((n) => n + 1);
    }, 30);
    return () => clearInterval(id);
  }, [busy, key]);
  return (
    <div className="caption">
      <div className="heard">{heard ? `“${heard}”` : ""}</div>
      <div className="reply">{typed.current.text.slice(0, typed.current.shown)}{busy ? <span className="cursor" /> : null}</div>
    </div>
  );
}

// A picture with the message: attached (the clip button) or pasted (ctrl+v), sent as a JPEG of at most 1600 px.
function shrink(file: File): Promise<string> {
  return new Promise((ok, bad) => {
    const img = new Image(), url = URL.createObjectURL(file);
    img.onload = () => {
      const k = Math.min(1, 1600 / Math.max(img.width, img.height));
      const c = document.createElement("canvas");
      c.width = Math.round(img.width * k); c.height = Math.round(img.height * k);
      c.getContext("2d")!.drawImage(img, 0, 0, c.width, c.height);
      URL.revokeObjectURL(url);
      ok(c.toDataURL("image/jpeg", 0.85));
    };
    img.onerror = bad;
    img.src = url;
  });
}

function Cmd() {
  const { t } = useTx();
  const [text, setText] = useState("");
  const [sending, setSending] = useState(false);
  const [image, setImage] = useState<string | null>(null);
  const [mic, setMic] = useState<MicState>("");
  const area = useRef<HTMLTextAreaElement>(null);
  const file = useRef<HTMLInputElement>(null);
  // the text area grows with its text; Enter sends, Shift+Enter is a new line
  useLayoutEffect(() => {
    const el = area.current!;
    el.style.height = "auto"; el.style.height = el.scrollHeight + 2 + "px";
  }, [text]);
  useEffect(() => { if (!sending) area.current?.focus({ preventScroll: true }); }, [sending]);
  // Esc stops speaking everywhere (but not while typing here)
  useEffect(() => {
    const key = (e: KeyboardEvent) => { if (e.key === "Escape" && document.activeElement !== area.current) void hush(); };
    document.addEventListener("keydown", key);
    return () => document.removeEventListener("keydown", key);
  }, []);
  const attach = async (f?: File | null) => {
    if (!f || !f.type.startsWith("image/")) return;
    setImage(await shrink(f));
    area.current?.focus();
  };
  const send = async () => {
    const msg = text.trim(), img = image;
    if (!msg && !img) return;
    setText(""); setSending(true);
    if (img) setImage(null);
    // Unlocked inside the tap: a reply asked for aloud ("summarise it aloud") comes back with its audio.
    try { unlockAudio(); } catch { /* no audio here */ }
    try {
      const r = await api("ask", { sat: MY_SAT, text: msg, ...(img ? { image: img } : {}) });
      if (r && r.audio) await playWav(r.audio);
    } catch { /* the chat shows what came back */ }
    setSending(false);
  };
  const speaking = !!playing || Object.values(live.S?.phases || {}).some((p) => p.phase === "speaking");
  return (
    <form className={`cmd${CAN_RECORD ? " hasmic" : ""}`} autoComplete="off" onSubmit={(e) => { e.preventDefault(); void send(); }}>
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8"><path d="M4 17l6-5-6-5M12 19h8" /></svg>
      <textarea ref={area} placeholder={t("Type to Aurora")} maxLength={2000} rows={1} value={text} disabled={sending}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); void send(); } }}
        onPaste={(e) => {
          const item = [...(e.clipboardData?.items || [])].find((i) => i.type.startsWith("image/"));
          if (item) { e.preventDefault(); void attach(item.getAsFile()); }
        }} />
      <button type="button" className="attach" aria-label={t("Add image")} title={t("Add image (or paste)")} onClick={() => file.current?.click()}>
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8"><path d="M21 12.5l-8.5 8.5a5 5 0 0 1-7-7L14 5.5a3.3 3.3 0 0 1 4.7 4.7L10 19" /></svg>
      </button>
      <input type="file" ref={file} accept="image/*" hidden onChange={(e) => { void attach(e.target.files?.[0]); e.target.value = ""; }} />
      {image ? <span className="attached"><img src={image} alt="" />
        <button type="button" aria-label={t("Remove")} onClick={() => setImage(null)}>×</button></span> : null}
      <button type="button" className={`hush${speaking ? " on" : ""}`} aria-label={t("Hush")} title={t("Hush (Esc)")} onClick={() => void hush()}>{t("HUSH")}</button>
      {CAN_RECORD ? (
        <button type="button" className={`bmic ${mic}`} aria-label={t("Talk")}
          onClick={() => { if (mic === "busy") return; if (recording()) stopRec(false); else startRec(setMic).catch(() => setMic("")); }}>
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8"><rect x="9" y="3" width="6" height="11" rx="3" /><path d="M5 11a7 7 0 0 0 14 0M12 18v3" /></svg>
        </button>
      ) : null}
    </form>
  );
}

// ------------------------------------------------------------------------------------------- the right column

function Devices() {
  const { t } = useTx();
  const devs = devices();
  const ids = withMic(), deaf = !ids.some(listening);
  return (
    <Frame style={{ flex: "none" }} title={<>{t("DEVICES")} <small>{live.S ? `${devs.filter((d) => d.online).length}/${devs.length}` : ""}</small>
      <button className={`mini${deaf ? " muted" : ""}`} onClick={() => void setListening(ids, deaf)}>{deaf ? t("LISTEN") : t("MUTE")}</button></>}>
      <div>
        {devs.map((d) => {
          const ph = (live.S?.phases[d.id] || { phase: "idle" }).phase, hasMic = d.mic !== null && d.mic !== undefined;
          const on = listening(d.id), muted = hasMic && !on;
          let sub = !d.online ? t("offline") : d.desk ? t("at the desk") : d.idle_s != null ? t("idle {n} min", { n: Math.round(d.idle_s / 60) }) : t("online");
          if (d.online && muted) sub = t("listening off");
          if (d.place) sub = `${d.place} · ${sub}`;
          return (
            <div key={d.id} className={`dev${d.online ? "" : " off"}${ph !== "idle" ? " active" : ""}`}>
              <div className="dico"><Svg html={ICON[d.kind || ""] || ICON.satellite} /></div>
              <div style={{ minWidth: 0 }}><div className="n">{d.name}</div><div className="s">{sub}</div></div>
              <div className={`st ${ph}`}>{muted && ph === "idle" ? t("MUTED") : d.online ? t(PHASE[ph]) : t("OFF")}</div>
              {hasMic ? <button className={`mic${on ? "" : " muted"}`} aria-label={t("{name} listening", { name: d.name })}
                onClick={() => void setListening([d.id], !on)}><Svg html={on ? MIC_ON : MIC_OFF} /></button> : <span />}
            </div>
          );
        })}
      </div>
    </Frame>
  );
}

// The JOBS panel on the main screen: what waits for the user, then each work on one line (its name, how long,
// what it is doing now or what came of it). A click opens its last steps and STOP; the JOBS tab has everything.
function Agents({ S }: { S: LiveT | null }) {
  const { t } = useTx();
  const mins = useMins();
  const [open, setOpen] = useState<Set<string>>(() => new Set());
  const ags = S?.agents || [], waits = S?.waits || [];
  const run = ags.filter((a) => a.state === "running"), rest = ags.filter((a) => a.state !== "running").slice(0, 4);
  const toggle = (id: string) => setOpen((o) => { const n = new Set(o); if (n.has(id)) n.delete(id); else n.add(id); return n; });
  const card = (a: Agent) => {
    const ev = (a.events || []).slice(-1)[0];
    const bad = ["error", "timeout"].includes(a.state);
    const status = a.state === "running"
      ? (ev ? t("Now: {x}", { x: L(ev.label) + (ev.detail ? " — " + ev.detail : "") }) : t("Starting"))
      : (a.summary || "");
    const where = [a.kind ? t(KIND[a.kind] || a.kind) : "", a.folder ? String(a.folder).split(/[\\/]/).pop() : ""].filter(Boolean).join(" · ");
    return (
      <div key={a.task} className={`wcard ${a.state === "running" ? "run" : bad ? "bad" : "done"}${open.has(a.task) ? " open" : ""}`} onClick={() => toggle(a.task)}>
        <div className="top"><span className="dot" /><span className="n">{a.label || shortGoal(a.goal)}</span>
          <span className="tm">{a.state === "running" ? mins(a.started) : (AST[a.state] ? t(AST[a.state]) : "")}</span></div>
        <div className="ws">{status}</div>
        <div className="wmore"><div className="g">{where} · {a.goal || ""}</div>
          {(a.events || []).slice(-6).map((e, i) => <div className="s" key={i}>{hms(e.at)} {L(e.label)}{e.detail ? " · " + e.detail : ""}</div>)}
          {a.state === "running" ? <Sure label="STOP" style={{ marginTop: 6 }} onYes={() => api("agent_stop", { task: a.task })} /> : null}
        </div>
      </div>
    );
  };
  const empty = !waits.length && !run.length && !rest.length;
  return (
    <Frame style={{ flex: 1.3, minHeight: 0 }} title={<>{t("JOBS")} <small>{run.length ? t("{n} RUNNING", { n: run.length }) : waits.length ? t("WAITING") : ""}</small></>}>
      <div className="agent scroll">
        {waits.map((w, i) => (
          <div className="wait" key={i}><div className="wk">{t("WAITING FOR YOU")} · {w.kind && WAITK[w.kind] ? t(WAITK[w.kind]) : (w.app || "PC")}</div>{w.text}</div>
        ))}
        {run.map(card)}
        {rest.length ? <><div className="wk2">{t("FINISHED")}</div>{rest.map(card)}</> : null}
        {empty ? <div className="empty">{t("NO JOBS NOW")}</div> : null}
      </div>
    </Frame>
  );
}

function Activity({ S }: { S: LiveT | null }) {
  const { t } = useTx();
  const acts = (S?.activity || []).slice().reverse();
  return (
    <Frame style={{ flex: 1, minHeight: 0 }} title={<>{t("ACTIVITY")} <small>{acts.length || ""}</small></>}>
      <div className="feed scroll">
        {acts.length ? acts.map((a, i) => {
          const [w, d] = describe(a);
          return (
            <div className="ev" key={`${a.at}-${i}`}><time>{hm(a.at)}</time>
              <div><div>{L(w)}<span className="src">{satUp(a.sat)}</span></div>{d ? <div className="det">{L(d)}</div> : null}</div></div>
          );
        }) : <div className="empty">{t("NOTHING YET")}</div>}
      </div>
    </Frame>
  );
}
