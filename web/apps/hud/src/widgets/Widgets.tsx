// Each widget on the home screen's grid, drawn in one of its sizes (grid.ts). Aurora's own read the live state; a
// plugin's or a device's widget is its panel's blocks for that size. The look is the panels' look (widgets.css).
import { createContext, useContext, useEffect, useState, type ReactNode } from "react";

import { locale } from "@ui/i18n";

import type { Live as LiveT } from "../api";
import { fullReply, taskNote } from "../labels";
import { Icon } from "../panels/icons";
import { Blocks, Video } from "../panels/Panel";
import { camKey, openOnStage } from "../stage/state";
import { devices, listening, live, setListening } from "../store";
import { L, useTx } from "../tx";
import { panelFor, type Item, type Size } from "./grid";
import { shown, visible } from "./parts";

/** The one-row sizes (2x1, 4x1): a line instead of rows. */
const low = (size: Size) => size === "xs" || size === "w";

/** What a widget can open: a tab of the sheet (nothing while editing or in the gallery). */
export const WidgetCtx = createContext<{ openSheet: (tab?: string) => void; inert: boolean }>({ openSheet: () => {}, inert: true });

function useNow(ms: number): Date {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => { const id = setInterval(() => setNow(new Date()), ms); return () => clearInterval(id); }, [ms]);
  return now;
}

/** The first camera among the devices (a camera widget without a name of its own shows it). */
export const firstCamera = () => devices().find((d) => d.kind === "camera")?.name || "";

export function Widget({ it, size }: { it: Item; size: Size }) {
  const { t } = useTx();
  const { inert } = useContext(WidgetCtx);
  switch (it.widget) {
    case "clock": return <Clock it={it} size={size} />;
    case "today": return <Card size={size} kind="today" icon="calendar" title={t("Today")}><Today it={it} size={size} /></Card>;
    case "jobs": return <Card size={size} kind="jobs" icon="jobs" title={t("Jobs")}><Jobs it={it} size={size} /></Card>;
    case "devices": return <Card size={size} kind="devices" icon="home" title={t("Devices")}><Devices it={it} size={size} /></Card>;
    case "camera": return <CameraW it={it} size={size} />;
    case "chat": return <Card size={size} kind="chat" icon="chat" title={t("Chat")}><Chat it={it} size={size} /></Card>;
    case "panel": {
      const p = panelFor(it);
      if (!p) return <div className={`wcard gone sz-${size}`}><span>{t("Not available")}</span></div>;
      const { only, skip } = visible(p, it, p.sizes?.[size] || undefined);
      return (
        <section className={`apanel wcard sz-${size} w-panel${p.own ? " own" : ""}${p.tone ? ` t-${p.tone}` : ""}`}
          onClick={(e) => { if (!inert && !(e.target as Element).closest("button, a, input, [role=switch]")) openOnStage(p.key); }}>
          <header className="wh">{p.own ? <span className="by">Aurora</span> : <span className="src">{p.sender}</span>}
            {p.icon ? <Icon name={p.icon} /> : null}{p.title ? <b>{p.title}</b> : null}</header>
          <div className="wb pb"><Blocks p={p} only={only} skip={skip} /></div>
        </section>
      );
    }
  }
}

/** The card around one of Aurora's own widgets: "Aurora", its icon and its name, then the content. */
function Card({ size, kind, icon, title, children }: { size: Size; kind: string; icon: string; title: string; children: ReactNode }) {
  const { openSheet, inert } = useContext(WidgetCtx);
  const tab = kind === "today" ? "jobs" : kind;
  return (
    <section className={`apanel own wcard sz-${size} w-${kind}`} onClick={inert ? undefined : () => openSheet(tab)}>
      <header className="wh"><span className="by">Aurora</span><Icon name={icon} /><b>{title}</b></header>
      <div className="wb">{children}</div>
    </section>
  );
}

// ------------------------------------------------------------------------------------------- clock

function Clock({ it, size }: { it: Item; size: Size }) {
  const now = useNow(1000);
  const time = now.toLocaleTimeString(locale(), { hour: "2-digit", minute: "2-digit" });
  const date = now.toLocaleDateString(locale(), size === "s" || size === "xs" ? { weekday: "short", day: "numeric" } : { weekday: "long", day: "numeric", month: "long" });
  return (
    <div className={`wcard bare w-clock sz-${size}`}>
      <div className="t">{time}</div>
      {shown(it, "date") ? <div className="d">{date}</div> : null}
      {(size === "l" || size === "xl") && shown(it, "facts") ? <Facts S={live.S} /> : null}
    </div>
  );
}

/** Jobs running, things waiting, the next schedule, what is playing: one line each, a tap opens its tab. */
function Facts({ S }: { S: LiveT | null }) {
  const { t } = useTx();
  const { openSheet, inert } = useContext(WidgetCtx);
  if (!S) return null;
  const run = (S.agents || []).filter((a) => a.state === "running").length;
  const waits = (S.waits || []).length;
  const next = upcoming(S)[0];
  const media = (S.panels || []).flatMap((p) => p.blocks).find((b) => b[0] === "media" && b[1].playing);
  const items: [string, string, string][] = [];
  if (media && media[0] === "media") items.push(["music", t("{x} playing", { x: media[1].title }), "panels"]);
  if (run) items.push(["jobs", run === 1 ? t("1 job running") : t("{n} jobs running", { n: run }), "jobs"]);
  if (waits) items.push(["wait", waits === 1 ? t("1 thing waiting for you") : t("{n} things waiting for you", { n: waits }), "jobs"]);
  if (next) items.push(["calendar", `${when(next.next!)} · ${next.title}`, "jobs"]);
  if (!items.length) return null;
  return (
    <div className="facts">
      {items.map(([ic, text, tab], i) => (
        <button type="button" key={i} tabIndex={inert ? -1 : 0} onClick={inert ? undefined : () => openSheet(tab)}>
          <Icon name={ic} className="fi" /><span>{text}</span></button>
      ))}
    </div>
  );
}

const upcoming = (S: LiveT) => (S.schedules || []).filter((s) => s.enabled !== false && s.next && s.next > S.now).sort((a, b) => a.next! - b.next!);

function when(at: number): string {
  const d = new Date(at * 1000), today = new Date().toDateString() === d.toDateString();
  return d.toLocaleString(locale(), today ? { hour: "2-digit", minute: "2-digit" } : { weekday: "short", hour: "2-digit", minute: "2-digit" });
}

// ------------------------------------------------------------------------------------------- today

function Today({ it, size }: { it: Item; size: Size }) {
  const { t } = useTx();
  const S = live.S;
  if (!S) return null;
  const rows: { time: string; text: string; wait?: boolean }[] = [
    ...(shown(it, "waits") ? S.waits || [] : []).map((w) => ({ time: "", text: L(w.text || w.kind || ""), wait: true })),
    ...(shown(it, "plans") ? upcoming(S) : []).map((s) => ({ time: when(s.next!), text: s.title })),
  ];
  if (!rows.length) return <div className="wempty">{t("Nothing planned")}</div>;
  if (low(size)) {
    const r = rows.find((x) => !x.wait) || rows[0];
    return <div className="wline">{r.wait ? <Icon name="wait" /> : r.time ? <time className="wt">{r.time}</time> : null}
      <span>{r.text}</span>{rows.length > 1 ? <small>+{rows.length - 1}</small> : null}</div>;
  }
  if (size === "s") {
    const r = rows.find((x) => !x.wait) || rows[0];
    return (
      <div className="wnext"><small className="lbl">{r.wait ? t("Waiting for you") : t("Next")}</small>
        <span>{r.time ? `${r.time} · ${r.text}` : r.text}</span>
        {rows.length > 1 ? <small>{t("+{n} more", { n: rows.length - 1 })}</small> : null}</div>
    );
  }
  const n = size === "m" ? 3 : size === "l" ? 6 : 8;
  return (
    <div className="wrows">
      {rows.slice(0, n).map((r, i) => (
        <div key={i} className={`wrow${r.wait ? " wait" : ""}`}>
          {r.wait ? <span className="wt"><Icon name="wait" /></span> : <time className="wt">{r.time}</time>}<span>{r.text}</span></div>
      ))}
    </div>
  );
}

// ------------------------------------------------------------------------------------------- jobs

function Jobs({ it, size }: { it: Item; size: Size }) {
  const { t } = useTx();
  const ags = [...(live.S?.agents || [])].filter((a) => a.state === "running" || shown(it, "done")).sort((a, b) => (+(b.state === "running") - +(a.state === "running")) || b.started - a.started);
  if (!ags.length) return <div className="wempty">{t("No jobs")}</div>;
  const run = ags.filter((a) => a.state === "running").length;
  const name = (a: (typeof ags)[0]) => a.label || a.goal || a.task;
  if (low(size)) return (
    <div className="wline"><b>{run}</b><span>{run ? name(ags[0]) : t("No jobs running")}</span>
      {ags.length > 1 ? <small>+{ags.length - 1}</small> : null}</div>
  );
  if (size === "s") return (
    <div className="wbig"><b>{run}</b><span>{run === 1 ? t("1 job running") : t("{n} jobs running", { n: run })}</span>
      <small>{name(ags[0])}</small></div>
  );
  const first = ags[0];
  const steps = (size === "l" || size === "xl") && shown(it, "steps") ? (first.events || []).slice(-4) : [];
  return (
    <div className="wrows">
      {ags.slice(0, size === "m" ? 3 : 2).map((a) => (
        <div key={a.task} className={`wrow wjob js-${a.state}`}><span className="wdot" /><span>{name(a)}</span>
          {a.state === "running" && a.events?.length ? <small>{L(a.events[a.events.length - 1].label)}</small> : null}</div>
      ))}
      {steps.length ? (
        <div className="b-track wsteps">{steps.map((e, i) =>
          <div key={i} className={`stp${i < steps.length - 1 || first.state !== "running" ? " done" : " now"}`}><i /><span>{L(e.label)}</span></div>)}</div>
      ) : null}
    </div>
  );
}

// ------------------------------------------------------------------------------------------- devices

function Devices({ it, size }: { it: Item; size: Size }) {
  const { t } = useTx();
  const { inert } = useContext(WidgetCtx);
  const devs = devices().filter((d) => d.online || shown(it, "off"));
  const on = devs.filter((d) => d.online).length;
  if (low(size)) return (
    <div className="wline"><b>{on}<small>/{devs.length}</small></b><span>{t("online")}</span>
      <span className="dots">{devs.map((d) => <i key={d.id} className={d.online ? "on" : ""} />)}</span></div>
  );
  if (size === "s") return (
    <div className="wbig"><b>{on}<small>/{devs.length}</small></b><span>{t("online")}</span>
      <span className="dots">{devs.map((d) => <i key={d.id} className={d.online ? "on" : ""} />)}</span></div>
  );
  return (
    <div className="wrows">
      {devs.slice(0, size === "m" ? 3 : 8).map((d) => {
        const hasMic = d.mic !== null && d.mic !== undefined && shown(it, "mic"), heard = listening(d.id);
        return (
          <div key={d.id} className={`wrow wdev${d.online ? " on" : ""}`}><span className="wdot" /><span>{d.name}</span>
            {hasMic ? <button type="button" className={`wmic${heard ? "" : " muted"}`} tabIndex={inert ? -1 : 0}
              aria-label={t("{name} listening", { name: d.name })}
              onClick={(e) => { e.stopPropagation(); if (!inert) void setListening([d.id], !heard); }}>
              <Icon name={heard ? "mic" : "micoff"} /></button> : null}</div>
        );
      })}
    </div>
  );
}

// ------------------------------------------------------------------------------------------- camera and chat

function CameraW({ it, size }: { it: Item; size: Size }) {
  const cam = it.camera || firstCamera();
  const { inert } = useContext(WidgetCtx);
  return (
    <section className={`apanel own wcard sz-${size} w-camera`} onClick={inert || !cam ? undefined : () => openOnStage(camKey(cam))}>
      <Video camera={cam} />
    </section>
  );
}

function Chat({ it, size }: { it: Item; size: Size }) {
  const { t } = useTx();
  const conv = (live.S && (live.S.conversation || live.S.history)) || [];
  const last = [...conv].reverse().find((x) => taskNote(x.user) === null && (x.user || x.assistant));
  if (!last) return <div className="wempty">{t("No conversation yet")}</div>;
  return (
    <div className={`wchat${size === "m" ? " short" : size === "w" ? " line" : ""}`}>
      {last.user && shown(it, "you") && size !== "w" ? <p className="you">“{last.user}”</p> : null}
      {last.assistant ? <p className="aur">{fullReply(last.assistant)}</p> : null}
    </div>
  );
}
