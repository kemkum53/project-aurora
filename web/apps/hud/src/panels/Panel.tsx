// One panel and its 19 kinds of blocks, drawn the same way whoever sent it (the look is in panels.css).
// Aurora's own panels have the aurora border and "Aurora" as the sender; any other shows its sender's name.
import { createContext, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import qrcode from "qrcode-generator";

import { cameraFrame, hubPicture, type Block, type Panel, type Tone } from "../api";
import { useTx } from "../tx";
import { flipToggle, hidePanel, pinPanel, press, since, timerOp, toggleOn } from "./board";
import { Icon } from "./icons";

const tone = (t?: Tone | null) => (t ? ` t-${t}` : "");
const clamp01 = (x: number) => Math.max(0, Math.min(1, x));
const mmss = (s: number) => {
  const n = Math.max(0, Math.ceil(s)), h = Math.floor(n / 3600), m = Math.floor((n % 3600) / 60), x = String(n % 60).padStart(2, "0");
  return h ? `${h}:${String(m).padStart(2, "0")}:${x}` : `${m}:${x}`;
};

type Ctx = { p: Panel; hasButtons: boolean };

/** On the stage: a picture or a camera gets a full screen button. */
export const BigCtx = createContext(false);

/** A picture's box alone on the whole screen (black around), or back. */
export function toggleFs(el: Element | null): void {
  if (document.fullscreenElement) void document.exitFullscreen?.().catch(() => {});
  else if (el) void el.requestFullscreen?.().catch(() => {});
}

export const hasVideo = (p: Panel) => p.blocks.some(([k]) => k === "video");
export const hasArt = (p: Panel) => p.blocks.some(([k, b]) => k === "image" && !!(b as { art?: boolean })?.art);

export function PanelView({ p, className = "", life, onTap, onPin, onClose }: {
  p: Panel; className?: string; life?: number | null; onTap?: () => void;
  onPin?: (() => void) | null;     // null: no Pin button (a widget, the camera)
  onClose?: () => void;            // instead of hiding it (the stage closes)
}) {
  const { t } = useTx();
  return (
    <section className={`apanel${p.own ? " own" : ""}${tone(p.tone)}${hasVideo(p) ? " has-video" : ""}${hasArt(p) ? " has-art" : ""} ${className}`} onClick={onTap}>
      <header className="ph">
        {p.own ? <span className="by">Aurora</span> : <span className="src">{p.sender}</span>}
        {p.icon ? <Icon name={p.icon} /> : null}
        {p.title ? <b className="pt">{p.title}</b> : null}
        <span className="pacts">
          {onPin === null ? null : <button type="button" className="pbtn" onClick={(e) => {
            e.stopPropagation();
            if (onPin && !p.pinned) onPin(); else void pinPanel(p.key, !p.pinned);
          }}>{p.pinned ? t("Unpin") : t("Pin")}</button>}
          <button type="button" className="pbtn x" aria-label={t("Close")} onClick={(e) => { e.stopPropagation(); if (onClose) onClose(); else hidePanel(p.key); }}>
            <Icon name="close" /></button>
        </span>
      </header>
      <div className="pb"><Blocks p={p} /></div>
      {life != null ? <span className="life" style={{ width: `${clamp01(life) * 100}%` }} /> : null}
    </section>
  );
}

/** A panel's blocks (only those at the places in `only`, for a widget's size); stats and gauges that follow each
 *  other stand side by side. */
/** A panel's blocks (only: these, by place); skip: tiles left out, per block (a widget's hidden parts). */
export function Blocks({ p, only, skip }: { p: Panel; only?: number[]; skip?: Record<number, number[]> }) {
  const blocks = (only ? only.filter((i) => p.blocks[i]) : p.blocks.map((_, i) => i)).map((i): Block => {
    const b = p.blocks[i], gone = skip?.[i];
    return gone && b[0] === "tiles" ? ["tiles", { ...b[1], items: b[1].items.filter((_, j) => !gone.includes(j)) }] : b;
  }).filter((b) => b[0] !== "tiles" || b[1].items.length);
  const ctx: Ctx = { p, hasButtons: blocks.some(([k]) => k === "buttons") };
  const rows: ReactNode[] = [];
  let run: { kind: string; items: ReactNode[] } | null = null;
  blocks.forEach((b, i) => {
    const el = <BlockView key={i} b={b} ctx={ctx} />;
    if (b[0] === "stat" || b[0] === "gauge") {
      if (!run || run.kind !== b[0]) { run = { kind: b[0], items: [] }; rows.push(<div className="b-row" key={"r" + i}>{run.items}</div>); }
      run.items.push(el);
      return;
    }
    run = null;
    rows.push(el);
  });
  return <>{rows}</>;
}

function BlockView({ b, ctx }: { b: Block; ctx: Ctx }) {
  switch (b[0]) {
    case "text": return <div className={`b-text ${b[1].size}`}>{b[1].value}</div>;
    case "stat": {
      const v = b[1];
      return <div className={`b-stat${tone(v.tone)}`}>{v.icon ? <Icon name={v.icon} /> : null}<span>{v.label}</span><b>{v.value}</b>
        {v.note ? <small>{v.note}</small> : null}</div>;
    }
    case "list": {
      const v = b[1], Tag = v.numbered ? "ol" : "ul";
      const bad = v.failed || [], skip = v.skipped || [], notes = v.notes || [];
      // short notes (a script's "skipped") sit beside the item; a detail line (where a parcel is) goes under it
      const inline = notes.some(Boolean) && notes.every((n) => !n || n.length <= 18);
      return <Tag className={`b-list${v.items.length > 8 || inline ? " dense" : ""}${inline ? " inl" : ""}`}>{v.items.map((it, i) => {
        const st = v.done.includes(i) ? "done" : bad.includes(i) ? "bad" : skip.includes(i) ? "skip" : v.current === i ? "now" : "";
        const mark = { done: "✓", bad: "✗", skip: "–", now: "▶" }[st as "done"] ?? (v.numbered ? i + 1 : "•");
        return <li key={i} className={st}>
          <span className="n">{mark}</span><span>{it}{notes[i] ? <small>{notes[i]}</small> : null}</span></li>;
      })}</Tag>;
    }
    case "progress": {
      const v = b[1];
      return <div className={`b-progress${tone(v.tone)}`}>{v.label ? <span>{v.label}</span> : null}
        <div className="bar"><i style={{ width: `${clamp01(v.value) * 100}%` }} /></div></div>;
    }
    case "chart": return <Chart v={b[1]} />;
    case "image": return <Picture src={b[1].src} alt={b[1].alt || ""} art={!!b[1].art} />;
    case "video": return <Video camera={b[1].camera} />;
    case "timer": return <Timer v={b[1]} ctx={ctx} />;
    case "buttons": return <Buttons items={b[1].items} pkey={ctx.p.key} />;
    case "gauge": {
      const v = b[1], pct = clamp01(v.max ? v.value / v.max : 0);
      const num = Number.isInteger(v.value) ? v.value : +v.value.toFixed(1);
      return <div className={`b-gauge${tone(v.tone)}`}>
        <svg viewBox="0 0 120 70"><path d="M10 64a50 50 0 01100 0" className="track" />
          <path d="M10 64a50 50 0 01100 0" className="arc" strokeDasharray="157" strokeDashoffset={157 * (1 - pct)} /></svg>
        <b>{num}{v.unit}</b><span>{v.label}</span></div>;
    }
    case "table": {
      const v = b[1];
      return <div className="b-tablewrap"><table className="b-table">
        {v.head ? <thead><tr>{v.head.map((c, i) => <th key={i}>{c}</th>)}</tr></thead> : null}
        <tbody>{v.rows.map((r, i) => <tr key={i}>{r.map((c, j) => <td key={j}>{c}</td>)}</tr>)}</tbody></table></div>;
    }
    case "media": {
      const v = b[1];
      return <div className="b-media"><div className={`cover${v.playing ? " playing" : ""}`}><i /><i /><i /></div>
        <div className="meta"><b>{v.title}</b>{v.artist ? <span>{v.artist}</span> : null}
          {v.progress != null ? <div className="bar"><i style={{ width: `${clamp01(v.progress) * 100}%` }} /></div> : null}
        </div><Icon name={v.playing ? "play" : "pause"} className="i state" /></div>;
    }
    case "tiles": return <div className="b-tiles">{b[1].items.map((x, i) =>
      <div key={i} className={`btile${tone(x.tone)}`}><Icon name={x.icon} /><b>{x.value}</b><span>{x.label}</span></div>)}</div>;
    case "toggles": return <Toggles items={b[1].items} pkey={ctx.p.key} />;
    case "message": {
      const v = b[1], who = String(v.from || "?");
      return <div className="b-message"><span className="av">{who.trim()[0]?.toLocaleUpperCase() || "?"}</span>
        <div><div className="top"><b>{who}</b>{v.time ? <span>{v.time}</span> : null}</div><p>{v.text}</p></div></div>;
    }
    case "agenda": return <div className="b-agenda">{b[1].items.map((x, i) =>
      <div className="ag" key={i}><time>{x.time}</time><div><span>{x.text}</span>{x.note ? <small>{x.note}</small> : null}</div></div>)}</div>;
    case "track": {
      const v = b[1];
      return <div className="b-track">{v.steps.map((s, i) =>
        <div key={i} className={`stp${i < v.at ? " done" : i === v.at ? " now" : ""}`}><i /><span>{s}</span></div>)}</div>;
    }
    case "status": {
      const v = b[1];
      const ic = v.icon || ({ ok: "check", warn: "alert", bad: "alert", info: "info" } as Record<string, string>)[v.tone] || "info";
      return <div className={`b-status${tone(v.tone || "info")}`}><Icon name={ic} /><span>{v.text}</span></div>;
    }
    case "qr": return <Qr value={b[1].value} label={b[1].label} />;
  }
}

function Chart({ v }: { v: Extract<Block, ["chart", unknown]>[1] }) {
  const vs = v.values, cs = v.compare || [];
  const max = Math.max(...vs, ...cs), lo = v.kind === "line" ? Math.min(...vs, ...(cs.length ? cs : vs)) : 0;
  const min = v.kind === "line" ? lo - (max - lo) * 0.1 : Math.min(0, lo);
  const y = (n: number) => 100 - ((n - min) / (max - min || 1)) * 92;
  // a few labels under the chart: the first, the last and some between
  const labels = v.labels || [];
  const step = Math.max(1, Math.ceil(labels.length / 6));
  const shown = labels.map((l, i) => (i % step === 0 || i === labels.length - 1 ? l : ""));
  return (
    <div className="b-chartbox">
      {v.unit ? <span className="unit">{v.unit}</span> : null}
      {v.kind === "line" ? (() => {
        const pts = (a: number[]) => a.map((n, i) => `${(i / (a.length - 1 || 1)) * 400},${y(n)}`).join(" ");
        return <div className="b-chart"><svg viewBox="0 0 400 100" preserveAspectRatio="none">
          <polygon points={`0,100 ${pts(vs)} 400,100`} className="area" />
          {cs.length ? <polyline points={pts(cs)} className="cmp" /> : null}
          <polyline points={pts(vs)} className="val" /></svg></div>;
      })() : (
        <div className="b-chart bars">{vs.map((n, i) =>
          <span key={i} className="bc">{cs[i] != null ? <i className="cmp" style={{ height: `${100 - y(cs[i])}%` }} /> : null}
            <i className={i === vs.length - 1 ? "last" : ""} style={{ height: `${Math.max(2, 100 - y(n))}%` }} /></span>)}</div>
      )}
      {labels.length ? <div className={`labels${v.kind === "line" ? " ends" : ""}`}>{shown.map((l, i) => <span key={i}>{l}</span>)}</div> : null}
    </div>
  );
}

/** The camera's latest frame about every 300 ms (one request at a time), while the block is on screen and the
 *  page is visible; 2 s after an error. The placeholder shows until the first frame and after an error. */
/** A picture; on the stage with a full screen button. */
function Picture({ src, alt, art = false }: { src: string; alt: string; art?: boolean }) {
  const { t } = useTx();
  const big = useContext(BigCtx);
  const box = useRef<HTMLDivElement>(null);
  const shown = useHubPicture(src);
  return (
    <div ref={box} className={`b-image${art ? " art" : ""}`}>
      {shown ? <img src={shown} alt={alt} draggable={false} /> : null}
      {big ? <button type="button" className="fsbtn" aria-label={t("Full screen")} title={t("Full screen (F)")}
        onClick={(e) => { e.stopPropagation(); toggleFs(box.current); }}><Icon name="expand" /></button> : null}
    </div>
  );
}

/** A big picture comes as the hub's address (/api/hub/panel_image?..&v=..), fetched with the key; the last one stays
 *  until the next is in, so a picture that changes every few seconds (a browser's live view) does not flicker. */
function useHubPicture(src: string): string {
  const own = src.startsWith("/api/");
  const [url, setUrl] = useState(own ? "" : src);
  useEffect(() => {
    if (!own) { setUrl(src); return; }
    const ctl = new AbortController();
    let made = "";
    hubPicture(src, ctl.signal).then((b) => {
      made = URL.createObjectURL(b);
      setUrl((old) => { if (old.startsWith("blob:")) setTimeout(() => URL.revokeObjectURL(old), 1000); return made; });
    }).catch(() => { /* the last one stays */ });
    return () => ctl.abort();
  }, [src, own]);
  useEffect(() => () => { if (url.startsWith("blob:")) URL.revokeObjectURL(url); }, []);  // eslint-disable-line react-hooks/exhaustive-deps
  return url;
}

export function Video({ camera }: { camera: string }) {
  const { t } = useTx();
  const big = useContext(BigCtx);
  const box = useRef<HTMLDivElement>(null);
  const [src, setSrc] = useState("");
  const [bad, setBad] = useState(false);
  useEffect(() => {
    let alive = true, seen = true, busy = false, timer = 0, url = "";
    let ctl: AbortController | null = null;
    const can = () => alive && seen && document.visibilityState === "visible";
    const later = (ms: number) => { clearTimeout(timer); timer = window.setTimeout(tick, ms); };
    async function tick() {
      timer = 0;
      if (!can() || busy) return;
      busy = true;
      let wait = 300;
      ctl = new AbortController();
      try {
        const blob = await cameraFrame(camera, ctl.signal);
        if (!alive) return;
        const old = url;
        url = URL.createObjectURL(blob);
        setSrc(url); setBad(false);
        // the old picture is decoded already; its URL can go
        if (old) setTimeout(() => URL.revokeObjectURL(old), 1000);
      } catch {
        if (!alive) return;
        setBad(true); wait = 2000;
      } finally { busy = false; ctl = null; }
      if (can()) later(wait);
    }
    const wake = () => { if (can() && !busy && !timer) void tick(); };
    const vis = () => { if (document.visibilityState === "visible") wake(); };
    document.addEventListener("visibilitychange", vis);
    // off screen (scrolled away on a phone): no frames
    const io = typeof IntersectionObserver === "function" && box.current
      ? new IntersectionObserver(([e]) => { seen = e.isIntersecting; wake(); }) : null;
    if (io && box.current) io.observe(box.current);
    void tick();
    return () => {
      alive = false; clearTimeout(timer); ctl?.abort();
      document.removeEventListener("visibilitychange", vis); io?.disconnect();
      if (url) URL.revokeObjectURL(url);
      setSrc("");
    };
  }, [camera]);
  const shown = src && !bad;
  return (
    <div ref={box} className={`b-image cam${shown ? " on" : ""}`}>
      {shown ? <img src={src} alt={camera} draggable={false} /> : null}
      <span className="live">{t("Live")}</span><span className="camname">{camera}</span>
      {big ? <button type="button" className="fsbtn" aria-label={t("Full screen")} title={t("Full screen (F)")}
        onClick={(e) => { e.stopPropagation(); toggleFs(box.current); }}><Icon name="expand" /></button> : null}
    </div>
  );
}

function Timer({ v, ctx }: { v: Extract<Block, ["timer", unknown]>[1]; ctx: Ctx }) {
  const { t } = useTx();
  const left = v.running ? since(v.left) : v.left;
  const pct = v.seconds ? left / v.seconds : 0;
  const k = ctx.p.key;
  return (
    <div className={`b-timer${v.done ? " done" : v.running ? "" : " paused"}`}>
      <div className="ring">
        <svg viewBox="0 0 120 120"><circle cx="60" cy="60" r="52" className="track" />
          <circle cx="60" cy="60" r="52" className="arc" strokeDasharray="326.7" strokeDashoffset={326.7 * (1 - clamp01(pct))} /></svg>
        <b>{v.done ? t("Done") : mmss(left)}</b>
      </div>
      {v.label ? <span className="tl">{v.label}</span> : null}
      {ctx.hasButtons ? null : (
        <div className="b-buttons tbtns">
          {!v.done ? <button type="button" onClick={(e) => { e.stopPropagation(); void timerOp(k, "add", 60); }}>{t("+1 min")}</button> : null}
          {!v.done ? <button type="button" onClick={(e) => { e.stopPropagation(); void timerOp(k, v.running ? "pause" : "resume"); }}>
            {v.running ? t("Pause") : t("Resume")}</button> : null}
          <button type="button" onClick={(e) => { e.stopPropagation(); void timerOp(k, "stop"); }}>{v.done ? t("Close") : t("Stop")}</button>
        </div>
      )}
    </div>
  );
}

function Buttons({ items, pkey }: { items: { id: string; label: string }[]; pkey: string }) {
  const [busy, setBusy] = useState("");
  return (
    <div className="b-buttons">
      {items.map((b, i) => (
        <button type="button" key={b.id} className={i === 0 && items.length > 1 ? "main" : ""} disabled={busy === b.id}
          onClick={async (e) => { e.stopPropagation(); setBusy(b.id); await press(pkey, b.id); setBusy(""); }}>{b.label}</button>
      ))}
    </div>
  );
}

function Toggles({ items, pkey }: { items: { id: string; label: string; on: boolean; icon: string | null }[]; pkey: string }) {
  return (
    <div className="b-toggles">
      {items.map((x) => {
        const on = toggleOn(pkey, x.id, x.on);
        return (
          <button type="button" key={x.id} className={`tg${on ? " on" : ""}`} role="switch" aria-checked={on}
            onClick={(e) => { e.stopPropagation(); flipToggle(pkey, x.id, !on); }}>
            {x.icon ? <Icon name={x.icon} /> : null}<span>{x.label}</span><i className="sw" />
          </button>
        );
      })}
    </div>
  );
}

/** A real QR code (qrcode-generator), drawn as one SVG path; the text goes in as UTF-8 bytes. */
function Qr({ value, label }: { value: string; label: string | null }) {
  const { d, n } = useMemo(() => {
    try {
      const q = qrcode(0, "M");
      q.addData(String.fromCharCode(...new TextEncoder().encode(value)), "Byte");
      q.make();
      const size = q.getModuleCount();
      let path = "";
      for (let r = 0; r < size; r++) for (let c = 0; c < size; c++) if (q.isDark(r, c)) path += `M${c} ${r}h1v1h-1z`;
      return { d: path, n: size };
    } catch { return { d: "", n: 21 }; }
  }, [value]);
  return (
    <div className="b-qr">
      <svg viewBox={`-2 -2 ${n + 4} ${n + 4}`} role="img" aria-label={label || "QR"} shapeRendering="crispEdges"><path d={d} /></svg>
      {label ? <span>{label}</span> : null}
    </div>
  );
}
