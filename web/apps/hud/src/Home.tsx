// The home screen: the sky shows the state (listening, thinking, speaking, waiting for an answer, no connection),
// the widgets on their grid when quiet (widgets/), and over them the stage (stage/): the words of a talk and the
// panel it brought, until the user closes it. Popups nobody asked for are small notices at the top.
import { useEffect, useRef, useState } from "react";

import { useToast } from "@ui/components";
import { locale } from "@ui/i18n";

import { api, MY_SAT, type Live as LiveT, type Panel } from "./api";
import { Ask, talk } from "./Ask";
import { hush, playing, playWav, unlockAudio, type MicState } from "./audio";
import { describe, fullReply, taskNote } from "./labels";
import { hidePanel, isHidden, layout, pinPanel, touchPanel } from "./panels/board";
import { Icon } from "./panels/icons";
import { hasVideo, toggleFs } from "./panels/Panel";
import { paceSky, Sky } from "./sky";
import { TABS } from "./Sheet";
import { ShortcutHelp, toggleFullscreen, useShortcuts } from "./shortcuts";
import { Notices, Stage } from "./stage/Stage";
import { isLocal, openOnStage, stagePanels, stg, tileSize } from "./stage/state";
import { changed, listening, live, polled, satName, setListening, withMic } from "./store";
import { L, useTx } from "./tx";
import { Board } from "./widgets/Board";
import { EditBar, Gallery } from "./widgets/Edit";
import { phoneView, placeTemps, reflow, saveLayout, tooFine, useHomeLayout, type HomeLayout } from "./widgets/grid";

type State = "idle" | "listening" | "thinking" | "speaking" | "ask" | "offline";
const WHO: Record<State, string> = { idle: "I'm waiting", listening: "I'm listening", thinking: "I'm thinking", speaking: "I'm speaking",
  ask: "Waiting for your answer", offline: "Can't reach the hub" };

function useNow(ms: number): Date {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => { const id = setInterval(() => setNow(new Date()), ms); return () => clearInterval(id); }, [ms]);
  return now;
}

export function Home({ brand, openSheet, closeSheet, setTab, sheetOpen, editing, setEditing, editAsk = 0 }: {
  brand: string; openSheet: (tab?: string) => void; closeSheet: () => void; setTab: (tab: string) => void; sheetOpen: boolean;
  editing: boolean; setEditing: (on: boolean) => void; editAsk?: number;
}) {
  const { t } = useTx();
  const toast = useToast();
  const [saved, setHome] = useHomeLayout();
  const [gallery, setGallery] = useState(false);
  const dirty = useRef(false);
  const S = live.S, f = live.focus;
  const now = useNow(1000);
  const [mic, setMic] = useState<MicState>("");
  const [typing, setTyping] = useState(() => new URLSearchParams(location.search).has("type"));
  const [answered, setAnswered] = useState<string | null>(null);
  const [help, setHelp] = useState(false);

  const offline = polled && Date.now() - live.lastOk > 3000;
  const hubNow = S?.now || Date.now() / 1000;
  // after the user closed the stage the hub's phase counts as idle until it changes again
  const phaseAt = (f.sat && S?.phases[f.sat]?.at) || 0;
  const hubPhase = f.phase !== "idle" && phaseAt <= stg.closedAt ? "idle" : f.phase;
  const confirm = S?.confirm && S.confirm !== answered ? S.confirm : null;
  const phase = mic === "rec" ? "listening" : mic === "busy" && hubPhase === "idle" ? "thinking" : hubPhase;
  const state: State = offline ? "offline" : confirm ? "ask" : phase;
  const speaking = phase === "speaking" || !!playing;
  const L8 = layout(S?.panels || [], phase === "speaking");
  const deaf = withMic().length > 0 && !withMic().some(listening);

  // ---------- the stage: open while a talk goes on and 10 s after it, and while it shows a panel
  const active = state === "listening" || state === "thinking" || state === "speaking" || state === "ask" || speaking;
  const ended = useRef(0);
  if (active) ended.current = hubNow;
  const last = S?.history?.[S.history.length - 1];
  const lastAt = last && last.at > stg.closedAt ? last.at : 0;
  const talkEnd = Math.max(ended.current > stg.closedAt ? ended.current : 0, lastAt);
  const after = !active && talkEnd > 0 && hubNow - talkEnd < AFTER_S;
  // kept panels Aurora showed during this talk go on the stage (and stay there until it is closed)
  useEffect(() => {
    if (!(active || after) || !S) return;
    for (const p of S.panels || []) {
      if (p.kind === "keep" && !p.pinned && p.at > stg.closedAt && hubNow - p.at < 60 && !stg.auto.has(p.key)) {
        stg.auto.add(p.key); openOnStage(p.key);
      }
    }
  });
  const onStage = stagePanels(L8.full, active || after ? L8.reply : null);
  const main = onStage[onStage.length - 1] || null;
  const words = active || after;
  const stageOpen = !editing && (words || !!main);
  // an urgent popup while the stage is open opens on it; the others are a small notice
  const pops = (S?.panels || []).filter((p) => p.kind === "pop" && !isHidden(p.key) && !stg.opened.includes(p.key))
    .sort((a, b) => (+urgent(b) - +urgent(a)) || b.seq - a.seq);
  useEffect(() => {
    if (!stageOpen) return;
    for (const p of pops) if (urgent(p) && !stg.auto.has(p.key)) { stg.auto.add(p.key); void touchPanel(p.key); openOnStage(p.key); }
  });

  const closeStage = (keep?: string) => {
    void hush();
    for (const p of new Set([...onStage, ...(L8.reply ? [L8.reply] : [])])) {
      // a kept card goes back home (a tile), it is not taken away: only its own ✕ removes it
      if (p.key === keep || isLocal(p.key) || p.pinned || p.kind === "widget" || p.kind === "keep") continue;
      hidePanel(p.key);
    }
    stg.opened = []; stg.closedAt = hubNow; ended.current = 0;
    if (confirm) setAnswered(confirm);
    if (document.fullscreenElement) void document.exitFullscreen?.().catch(() => {});
    changed();
  };
  const pinToHome = (p: Panel) => { void pinPanel(p.key, true); closeStage(p.key); };
  // back home by itself 10 s after the talk, when only a reply panel without a camera is left
  useEffect(() => {
    if (stageOpen && !words && !speaking && main && main.kind === "reply" && !hasVideo(main)) closeStage();
  });

  // a job that just finished slides in at the top
  const finished = useFinished();

  // a grid too fine for this screen (a TV's layout on a phone): its widgets packed in 4 columns; edited as a 4x6
  const fine = !editing && tooFine(saved.layout.grid);
  const home = fine ? { ...saved, layout: phoneView(saved.layout) } : saved;
  // kept panels: tiles in the grid's free places (pinned ones in the size picked for them), the rest behind a chip
  const keeps = [...L8.side, ...L8.more].filter((p) => p.pinned || !stg.opened.includes(p.key));
  const kept = placeTemps(home.layout, keeps, fine, tileSize);
  // the sky's pace follows the state (a new theme starts new animations: paced again)
  const theme = home.layout.theme;
  useEffect(() => paceSky(state), [state, theme]);

  // ---------- editing the home screen
  const change = (L: HomeLayout) => { dirty.current = true; setHome(L); };
  const startEdit = () => {
    if (sheetOpen) closeSheet();
    if (stageOpen) closeStage();
    if (fine) {
      const { layout: L, dropped } = reflow(phoneView(saved.layout), "4x6");
      change(L);
      if (dropped.length) toast(dropped.length === 1 ? t("1 widget did not fit and was removed") : t("{n} widgets did not fit and were removed", { n: dropped.length }), true);
    }
    setEditing(true);
  };
  // "Edit home screen" in the sheet: the same start (it set editing alone, so a phone got the TV's 12x6 grid squeezed)
  useEffect(() => { if (editAsk && !editing) startEdit(); }, [editAsk]);  // eslint-disable-line react-hooks/exhaustive-deps
  const finish = async (everywhere = false) => {
    setGallery(false);
    setEditing(false);
    if (!dirty.current && !everywhere) return;
    const r = await saveLayout(home.layout, everywhere);
    if (r.ok && r.layout) { dirty.current = false; setHome(r.layout, true); }
    if (!r.ok || r.errors?.length) toast((r.errors || []).join("; ") || t("Not saved"), true);
    else toast(everywhere ? t("Saved for every screen") : t("Home screen saved"));
  };

  useShortcuts({
    talk: () => talk(mic, setMic),
    esc: () => {
      if (help) return setHelp(false);
      if (gallery) return setGallery(false);
      if (editing) { void finish(); return; }
      const el = document.activeElement as HTMLElement | null;
      if (el && el.matches("input, textarea, select")) { el.blur(); return; }
      if (document.querySelector(".modal")) return false;   // a window in the sheet takes its own Esc
      if (sheetOpen) return closeSheet();
      if (document.fullscreenElement && document.fullscreenElement !== document.documentElement) { void document.exitFullscreen(); return; }
      if (stageOpen) return closeStage();
      void hush();
      if (typing) setTyping(false);
    },
    stage: () => { if (!stageOpen) return false; closeStage(); },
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
    pin: () => {
      if (main && stageOpen && !isLocal(main.key) && main.kind !== "widget") return pinToHome(main);
      const p = kept.temps[0]?.p;
      if (!p) return false;
      void pinPanel(p.key, !p.pinned);
    },
    close: () => {
      // a picture in full screen: Esc only leaves full screen
      if (document.fullscreenElement && document.fullscreenElement !== document.documentElement) {
        void document.exitFullscreen?.().catch(() => {});
        return;
      }
      if (pops[0]) return hidePanel(pops[0].key);
      if (stageOpen) return closeStage();
      return false;
    },
    full: () => {
      // the stage's picture alone, else the page
      const pic = stageOpen ? document.querySelector(".stg .b-image") : null;
      if (pic || document.fullscreenElement) toggleFs(pic); else toggleFullscreen();
    },
    help: () => setHelp((h) => !h),
    edit: () => { if (editing) void finish(); else startEdit(); },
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

  return (
    <div className={`home s-${state}${stageOpen ? " talking on-stage" : ""}${editing ? " editing-home" : ""}${deaf && state === "idle" ? " deaf" : ""}`}>
      <Sky theme={theme} />

      <header className="corner">
        <span className="who">{editing ? t("Editing the home screen") : deaf && state === "idle" ? t("Listening off") : t(WHO[state])}</span>
        {stageOpen ? <span className="sclock">{time}</span> : null}
        <span className="place">
          {/* kept panels with no free place on the grid: in the sheet's Panels tab */}
          {kept.more.length && !stageOpen ? <button type="button" className="more-chip gmore" onClick={() => openSheet("panels")}>
            <Icon name="panels" />{t("+{n} more", { n: kept.more.length })}</button> : null}
          <span className="pname">{place}</span>
          <button type="button" className="menu" aria-label={t("Menu")} title={t("History, memory, capabilities")} onClick={() => openSheet()}>
            <Icon name="menu" /></button></span>
      </header>

      <div className="area">
        <Board layout={kept.layout} editing={editing} onChange={change} onEdit={startEdit} openSheet={openSheet}
          temps={kept.temps} />
        {stageOpen ? <Stage panel={main} onClose={() => closeStage()} onPin={pinToHome}
          words={words ? <Caption S={S} state={state} confirm={confirm} answer={answer} since={stg.closedAt} /> : null} /> : null}
      </div>

      {editing ? null : <Ask speaking={speaking} mic={mic} setMic={setMic} typing={typing} setTyping={setTyping} />}
      {editing ? <EditBar layout={home.layout} onChange={change} onGallery={() => setGallery(true)} onEverywhere={() => void finish(true)}
        onDone={() => void finish()} /> : null}
      {editing && gallery ? <Gallery layout={home.layout} onChange={change} onClose={() => setGallery(false)} /> : null}

      {finished && !pops.length ? <button type="button" className={`jobtoast${finished.bad ? " bad" : ""}`} onClick={() => openSheet("jobs")}>
        <span className="ok"><Icon name={finished.bad ? "alert" : "check"} /></span>
        <span className="tt">{finished.text}</span>{finished.note ? <small>· {finished.note}</small> : null}</button> : null}
      {editing ? null : <Notices pops={pops} />}
      {help ? <ShortcutHelp onClose={() => setHelp(false)} /> : null}
    </div>
  );
}

// the stage stays this long after a talk (its words); a panel keeps it open until it is closed. 20 s was too long:
// the words had been read while they were spoken (2026-11-26)
const AFTER_S = 10;
const STEPS_SHOWN = 5;
const urgent = (p: Panel) => p.tone === "warn" || p.tone === "bad";

// ------------------------------------------------------------------------------------------- the words

function Caption({ S, state, confirm, answer, since }: {
  S: LiveT | null; state: State; confirm: string | null; answer: (yes: boolean) => void; since: number;
}) {
  const { t } = useTx();
  const f = live.focus;
  const last0 = S?.history?.[S.history.length - 1];
  const last = last0 && last0.at > since ? last0 : undefined;
  const heardNow = S && f.sat && S.heard[f.sat] && S.heard[f.sat].at > since && S.now - S.heard[f.sat].at < 30 ? S.heard[f.sat].text : "";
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
    // the turn's steps as they go, each marked when it ends, under the assistant's own words about what it does
    // (one line, the step running now, was all the screen showed of a minute's work in a browser, 2026-11-26)
    const since0 = (S && f.sat && S.phases[f.sat]?.at) || 0;
    const acts = (S?.activity || []).filter((a) => a.at >= since0 - 1 && (!f.sat || !a.sat || a.sat === f.sat));
    const note = [...acts].reverse().find((a) => a.tool === "_say")?.text;
    const all = acts.filter((a) => a.tool !== "_say"), steps = all.slice(-STEPS_SHOWN);
    return (
      <>
        {you ? <div className="you">“{you}”</div> : null}
        <div className={`partial${note ? " note" : " quiet"}`}>{note || t("One moment…")}</div>
        {steps.length ? <ol className="turnsteps">
          {all.length > steps.length ? <li className="earlier"><span className="mk" /><span className="stl">{t("+{n} steps before", { n: all.length - steps.length })}</span></li> : null}
          {steps.map((a, i) => {
            const [w, d] = describe(a), st = a.ok === undefined ? "run" : a.ok ? "ok" : "bad";
            return (
              <li key={`${a.at}-${i}`} className={st}>
                <span className="mk">{st === "run" ? <span className="spin" /> : st === "ok" ? "✓" : "✗"}</span>
                <span className="stl">{L(w)}{d ? <em>{L(d)}</em> : null}</span>
                {a.detail ? <small>{a.detail}</small> : null}
              </li>
            );
          })}
        </ol> : null}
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
  // just spoken (or a reply without speech): the last turn, all lit. An announcement spoken after it (a job's
  // result) is not a turn: it stays instead, it went the moment its speech ended (2026-11-26).
  const sp = S?.speech;
  const head = (x: string) => x.replace(/[^\p{L}\p{N}]+/gu, "").slice(0, 30).toLowerCase();
  const told = sp && sp.at > since && S && S.now - sp.at < 45 && (!last || (sp.at > last.at && !head(fullReply(last.assistant)).startsWith(head(sp.text).slice(0, 15))))
    ? sp.text : "";
  if (told) return <Words text={told} upTo={1} />;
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

// ------------------------------------------------------------------------------------------- the toast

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
