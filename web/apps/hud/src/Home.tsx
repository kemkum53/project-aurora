// The home screen: the sky shows the state (listening, thinking, speaking, waiting for an answer, no connection),
// a big clock when quiet, the words in the middle while talking, and the panels Aurora, plugins and devices show.
import { useEffect, useRef, useState } from "react";

import { locale } from "@ui/i18n";

import { api, MY_SAT, type Live as LiveT, type Panel } from "./api";
import { Ask, talk } from "./Ask";
import { hush, playing, playWav, unlockAudio, type MicState } from "./audio";
import { describe, fullReply, taskNote } from "./labels";
import { hidePanel, layout, pinPanel, since, touchPanel } from "./panels/board";
import { Icon } from "./panels/icons";
import { PanelView } from "./panels/Panel";
import { paceSky, Sky } from "./sky";
import { TABS } from "./Sheet";
import { ShortcutHelp, toggleFullscreen, useShortcuts } from "./shortcuts";
import { listening, live, polled, satName, setListening, withMic } from "./store";
import { L, useTx } from "./tx";

type State = "idle" | "listening" | "thinking" | "speaking" | "ask" | "offline";
const WHO: Record<State, string> = { idle: "I'm waiting", listening: "I'm listening", thinking: "I'm thinking", speaking: "I'm speaking",
  ask: "Waiting for your answer", offline: "Can't reach the hub" };

/** The window is wide enough for the words, a panel beside them and the kept panels too. */
function useWidth(): number {
  const [w, setW] = useState(innerWidth);
  useEffect(() => { const f = () => setW(innerWidth); addEventListener("resize", f); return () => removeEventListener("resize", f); }, []);
  return w;
}

function useNow(ms: number): Date {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => { const id = setInterval(() => setNow(new Date()), ms); return () => clearInterval(id); }, [ms]);
  return now;
}

export function Home({ brand, openSheet, closeSheet, setTab, sheetOpen }: {
  brand: string; openSheet: (tab?: string) => void; closeSheet: () => void; setTab: (tab: string) => void; sheetOpen: boolean;
}) {
  const { t } = useTx();
  const S = live.S, f = live.focus;
  const width = useWidth();
  const now = useNow(1000);
  const [mic, setMic] = useState<MicState>("");
  const [typing, setTyping] = useState(() => new URLSearchParams(location.search).has("type"));
  const [answered, setAnswered] = useState<string | null>(null);
  const [help, setHelp] = useState(false);

  const offline = polled && Date.now() - live.lastOk > 3000;
  const confirm = S?.confirm && S.confirm !== answered ? S.confirm : null;
  const phase = mic === "rec" ? "listening" : mic === "busy" && f.phase === "idle" ? "thinking" : f.phase;
  const state: State = offline ? "offline" : confirm ? "ask" : phase;
  const speaking = phase === "speaking" || !!playing;
  const L8 = layout(S?.panels || [], phase === "speaking");

  const last = S?.history?.[S.history.length - 1];
  const recent = !!(S && last && S.now - last.at < 45);
  const talking = state !== "idle" && state !== "offline" || recent || !!L8.reply;
  const wide = width > 900;
  // kept panels while talking: only where there is room for them
  const keepsWhileTalking = wide && (L8.reply ? width >= 1500 : width >= 1100);
  const showSide = L8.side.length > 0 && (!talking || keepsWhileTalking);
  const sideMax = wide ? 3 : 2;
  const side = L8.side.slice(0, sideMax), sideMore = L8.more.length + L8.side.length - side.length;
  const deaf = withMic().length > 0 && !withMic().some(listening);

  // a job that just finished slides in at the top
  const toast = useFinished();

  // the sky's pace follows the state
  useEffect(() => paceSky(state), [state]);

  // the panels on screen now, newest first (P pins the first, X closes a popup or the reply's panel)
  const shown = [L8.full, L8.pop, L8.behind, talking ? L8.reply : null, ...(showSide ? side : [])]
    .filter((p): p is Panel => !!p).sort((a, b) => b.seq - a.seq);

  useShortcuts({
    talk: () => talk(mic, setMic),
    esc: () => {
      if (help) return setHelp(false);
      const el = document.activeElement as HTMLElement | null;
      if (el && el.matches("input, textarea, select")) { el.blur(); return; }
      if (document.querySelector(".modal")) return false;   // a window in the sheet takes its own Esc
      if (sheetOpen) return closeSheet();
      void hush();
      if (L8.full) hidePanel(L8.full.key);
      else if (typing) setTyping(false);
    },
    type: () => {
      if (sheetOpen) closeSheet();
      setTyping(true);
      requestAnimationFrame(() => (document.querySelector(".ask textarea") as HTMLTextAreaElement | null)?.focus({ preventScroll: true }));
    },
    mute: () => { if (!withMic().length) return false; void setListening(withMic(), deaf); },
    sheet: () => (sheetOpen ? closeSheet() : openSheet()),
    tab: (k) => {
      const tab = TABS[+k - 1];
      if (!sheetOpen || !tab) return false;
      setTab(tab[0]);
    },
    pin: () => { if (!shown[0]) return false; void pinPanel(shown[0].key, !shown[0].pinned); },
    close: () => {
      const p = [L8.pop, talking ? L8.reply : null].filter((x): x is Panel => !!x).sort((a, b) => b.seq - a.seq)[0];
      if (!p) return false;
      hidePanel(p.key);
    },
    full: () => toggleFullscreen(),
    help: () => setHelp((h) => !h),
  });

  const answer = async (yes: boolean) => {
    if (!confirm) return;
    setAnswered(confirm);
    try { unlockAudio(); } catch { /* no audio here */ }
    try {
      const r = await api("ask", { sat: MY_SAT, text: yes ? "yes" : t("no") });
      if (r && r.audio) await playWav(r.audio);
    } catch { /* the state shows what came of it */ }
  };

  const place = f.sat && state !== "idle" ? L(satName(f.sat)) : brand;
  const time = now.toLocaleTimeString(locale(), { hour: "2-digit", minute: "2-digit" });
  const date = now.toLocaleDateString(locale(), { weekday: "long", day: "numeric", month: "long" });
  const popLife = (p: Panel) => (p.left_s != null && p.pop ? since(p.left_s) / p.pop : null);
  const queued = L8.queue.length + (wide ? 0 : L8.behind ? 1 : 0);
  const queueFirst = wide ? L8.queue[0] : L8.behind || L8.queue[0];

  return (
    <div className={`home s-${state}${talking ? " talking" : ""}${deaf && state === "idle" ? " deaf" : ""}${L8.full ? " has-full" : ""}${L8.pop ? " has-pop" : ""}`}>
      <Sky />

      <header className="corner">
        <span className="who">{deaf && state === "idle" ? t("Listening off") : t(WHO[state])}</span>
        {talking ? <span className="sclock">{time}</span> : null}
        <span className="place"><span className="pname">{place}</span>
          <button type="button" className="menu" aria-label={t("Menu")} title={t("History, memory, capabilities")} onClick={() => openSheet()}>
            <Icon name="menu" /></button></span>
      </header>

      <div className={`stage${L8.reply && talking ? " with-reply" : ""}${showSide ? " with-side" : ""}`}>
        {talking ? (
          <div className="words"><Caption S={S} state={state} confirm={confirm} answer={answer} /></div>
        ) : (
          <div className="clock">
            <div className="t">{time}</div>
            <div className="d">{date}</div>
            <Facts S={S} openSheet={openSheet} />
            {state === "offline" ? <div className="offmsg">{t("I can't reach the hub; trying again. The clock and the last state stay on this screen.")}</div> : null}
          </div>
        )}
        {talking && L8.reply ? <div className="replyp"><PanelView p={L8.reply} /></div> : null}
        {showSide ? (
          <div className="side">
            {side.map((p) => <PanelView key={p.key} p={p} />)}
            {sideMore > 0 ? <button type="button" className="more-chip" onClick={() => openSheet("panels")}>
              <Icon name="panels" />{t("+{n} more", { n: sideMore })}</button> : null}
          </div>
        ) : null}
      </div>

      <Ask speaking={speaking} mic={mic} setMic={setMic} typing={typing} setTyping={setTyping} />

      {toast ? <button type="button" className={`jobtoast${toast.bad ? " bad" : ""}`} onClick={() => openSheet("jobs")}>
        <span className="ok"><Icon name={toast.bad ? "alert" : "check"} /></span>
        <span className="tt">{toast.text}</span>{toast.note ? <small>· {toast.note}</small> : null}</button> : null}

      {L8.pop ? <div className="dim" aria-hidden="true" /> : null}
      <div className="pops">
        {L8.pop ? <PanelView key={L8.pop.key} p={L8.pop} className="pop" life={popLife(L8.pop)}
          onTap={L8.pop.left_s != null ? () => void touchPanel(L8.pop!.key) : undefined} /> : null}
        {L8.behind ? <PanelView key={L8.behind.key} p={L8.behind} className="pop behind" life={popLife(L8.behind)} /> : null}
      </div>
      {queued && queueFirst ? <div className="queue"><b>{queued}</b>{t("in queue")}{queueFirst.title ? `: ${queueFirst.title}` : ""}</div> : null}

      {L8.full ? <div className="fullwrap"><PanelView key={L8.full.key} p={L8.full} className="full" /></div> : null}
      {help ? <ShortcutHelp onClose={() => setHelp(false)} /> : null}
    </div>
  );
}

// ------------------------------------------------------------------------------------------- the words

function Caption({ S, state, confirm, answer }: { S: LiveT | null; state: State; confirm: string | null; answer: (yes: boolean) => void }) {
  const { t } = useTx();
  const f = live.focus;
  const last = S?.history?.[S.history.length - 1];
  const heardNow = S && f.sat && S.heard[f.sat] && S.now - S.heard[f.sat].at < 30 ? S.heard[f.sat].text : "";
  const lastUser = last && taskNote(last.user) === null ? last.user || "" : "";
  const you = heardNow || (S && last && S.now - last.at < 45 ? lastUser : "");
  if (state === "offline") return <div className="you">{t("I can't reach the hub; trying again. The clock and the last state stay on this screen.")}</div>;
  if (state === "ask") return (
    <>
      <div className="you">{t("This needs your yes")}</div>
      <div className="aur">{confirm}</div>
      <div className="yesno">
        <button type="button" className="yes" onClick={() => answer(true)}>{t("Yes")}</button>
        <button type="button" onClick={() => answer(false)}>{t("No")}</button>
        <small>{t("or say “yes”")}</small>
      </div>
    </>
  );
  if (state === "listening") {
    const partial = S && f.sat && S.heard[f.sat] && S.now - S.heard[f.sat].at < 8 ? S.heard[f.sat].text : "";
    return <div className={`partial${partial ? "" : " quiet"}`}>{partial || t("Go ahead…")}<span className="caret" /></div>;
  }
  if (state === "thinking") {
    const since0 = (S && f.sat && S.phases[f.sat]?.at) || 0;
    const act = (S?.activity || []).filter((a) => a.at >= since0 - 1).slice(-1)[0];
    let doing = "";
    if (act) { const [w, d] = describe(act); doing = L(w) + (d ? `: ${L(d)}` : ""); }
    return (
      <>
        {you ? <div className="you">“{you}”</div> : null}
        <div className="partial quiet">{t("One moment…")}</div>
        {doing ? <div className="doing"><span className="spin" />{doing}</div> : null}
      </>
    );
  }
  if (state === "speaking" && S?.speech) {
    const sp = S.speech;
    const total = Math.max(0.1, sp.env.length * sp.step);
    const p = ((Date.now() + live.skew) / 1000 - sp.at - 0.35) / total;
    return (
      <>
        {you ? <div className="you">“{you}”</div> : null}
        <Words text={sp.text} upTo={p} />
      </>
    );
  }
  // just spoken (or a reply without speech): the last turn, all lit
  const reply = last && S && S.now - last.at < 45 ? fullReply(last.assistant) : "";
  return (
    <>
      {you ? <div className="you">“{you}”</div> : null}
      {reply ? <Words text={reply} upTo={1} /> : null}
    </>
  );
}

/** The reply, its words lighting up as they are spoken (by the share of the speech's time gone). */
function Words({ text, upTo }: { text: string; upTo: number }) {
  const words = text.split(/(\s+)/);
  const n = words.filter((w) => w.trim()).length;
  const said = Math.round(Math.max(0, Math.min(1, upTo)) * n);
  let i = 0;
  return (
    <div className={`aur${text.length > 220 ? " long" : ""}`}>
      {words.map((w, k) => (w.trim() ? <span key={k} className={`w${i++ < said ? " said" : ""}`}>{w}</span> : w))}
    </div>
  );
}

// ------------------------------------------------------------------------------------------- facts and the toast

function Facts({ S, openSheet }: { S: LiveT | null; openSheet: (tab?: string) => void }) {
  const { t } = useTx();
  if (!S) return null;
  const run = (S.agents || []).filter((a) => a.state === "running").length;
  const waits = (S.waits || []).length;
  const next = (S.schedules || []).filter((s) => s.enabled !== false && s.next && s.next > S.now).sort((a, b) => a.next! - b.next!)[0];
  const media = (S.panels || []).flatMap((p) => p.blocks).find((b) => b[0] === "media" && b[1].playing);
  const items: [string, string, string][] = [];
  if (media && media[0] === "media") items.push(["music", t("{x} playing", { x: media[1].title }), "panels"]);
  if (run) items.push(["jobs", run === 1 ? t("1 job running") : t("{n} jobs running", { n: run }), "jobs"]);
  if (waits) items.push(["wait", waits === 1 ? t("1 thing waiting for you") : t("{n} things waiting for you", { n: waits }), "jobs"]);
  if (next) {
    const d = new Date(next.next! * 1000), today = new Date().toDateString() === d.toDateString();
    const when = d.toLocaleString(locale(), today ? { hour: "2-digit", minute: "2-digit" } : { weekday: "short", hour: "2-digit", minute: "2-digit" });
    items.push(["calendar", `${when} · ${next.title}`, "jobs"]);
  }
  if (!items.length) return null;
  return (
    <div className="facts">
      {items.map(([ic, text, tab], i) => <button type="button" key={i} onClick={() => openSheet(tab)}><Icon name={ic} className="fi" />{text}</button>)}
    </div>
  );
}

type Toast = { text: string; note: string; bad: boolean };
function useFinished(): Toast | null {
  const { t } = useTx();
  const prev = useRef<Map<string, string> | null>(null);
  const [toast, setToast] = useState<Toast | null>(null);
  const timer = useRef(0);
  const ags = live.S?.agents || [];
  const sig = ags.map((a) => a.task + ":" + a.state).join(",");
  useEffect(() => {
    if (!live.S) return;
    const now = new Map(ags.map((a) => [a.task, a.state]));
    if (prev.current) {
      const done = ags.find((a) => a.state !== "running" && prev.current!.get(a.task) === "running");
      if (done) {
        const mins = Math.max(1, Math.round(((live.S.now || Date.now() / 1000) - done.started) / 60));
        const bad = ["error", "timeout"].includes(done.state);
        setToast({ text: bad ? t("{x} did not finish", { x: done.label || done.goal || "" }) : t("{x} finished", { x: done.label || done.goal || "" }),
          note: t("{n} min", { n: mins }), bad });
        clearTimeout(timer.current);
        timer.current = window.setTimeout(() => setToast(null), 8000);
      }
    }
    prev.current = now;
  }, [sig]);
  useEffect(() => () => clearTimeout(timer.current), []);
  return toast;
}
