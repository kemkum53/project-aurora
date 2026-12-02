// The building blocks every Aurora interface uses (the hub's pages and Aurora PC's): one look, one place.
import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";

import { Icon } from "./icons";
import { useT } from "./i18n";

// ---------------------------------------------------------------------------------------------- the frame

export type NavItem = { id: string; title: string; icon: string; count?: string };

/** The sidebar and the content beside it. */
export function Shell(props: {
  brand: string; sub: ReactNode; nav: NavItem[]; page: string; onPage: (id: string) => void; foot?: ReactNode; children: ReactNode;
}) {
  const t = useT();
  return (
    <>
      <aside>
        <div className="brand">
          <img src="/logo.png" alt="" style={{ width: 36, height: 36, filter: "drop-shadow(0 0 10px rgba(181,124,255,.45))" }} />
          <span className="n">{props.brand}</span>
        </div>
        <div className="brand-sub">{props.sub}</div>
        <nav>
          {props.nav.map((n) => (
            <button key={n.id} className={n.id === props.page ? "on" : ""} onClick={() => props.onPage(n.id)}
              ref={(el) => { if (el && n.id === props.page && el.parentElement!.scrollWidth > el.parentElement!.clientWidth) el.scrollIntoView({ block: "nearest", inline: "center" }); }}>
              <Icon name={n.icon} size={18} />
              {t(n.title)}
              <span className="navcount">{n.count || ""}</span>
            </button>
          ))}
        </nav>
        <div className="side-foot">{props.foot}</div>
      </aside>
      <main>{props.children}</main>
    </>
  );
}

/** One page: its title (with actions on the right) and its content. */
export function Page({ title, desc, actions, children }: { title: ReactNode; desc?: ReactNode; actions?: ReactNode; children: ReactNode }) {
  return (
    <section className="page on">
      <div className="head"><h1>{title}{desc ? <Info>{desc}</Info> : null}</h1><span className="spacer" />{actions}</div>
      {children}
    </section>
  );
}

/** An (i) that shows its text on hover or focus. */
export const Info = ({ children }: { children: ReactNode }) =>
  <span className="info" tabIndex={0} role="note"><span className="tip">{children}</span></span>;

export const H2 = ({ children }: { children: ReactNode }) => <h2>{children}</h2>;

// ---------------------------------------------------------------------------------------------- controls

type BtnProps = {
  children: ReactNode; onClick?: () => void | Promise<void>; kind?: "primary" | "ghost" | "danger";
  small?: boolean; disabled?: boolean; title?: string; style?: React.CSSProperties;
};
/** A button; while its onClick runs (a promise) it is disabled. */
export function Button({ children, onClick, kind = "primary", small, disabled, title, style }: BtnProps) {
  const [busy, setBusy] = useState(false);
  const cls = ["btn", kind === "primary" ? "" : kind, small ? "sm" : ""].filter(Boolean).join(" ");
  return (
    <button className={cls} disabled={disabled || busy} title={title} style={style}
      onClick={async () => {
        if (!onClick) return;
        const r = onClick();
        if (r instanceof Promise) {
          setBusy(true);
          try { await r; } finally { setBusy(false); }
        }
      }}>
      {children}
    </button>
  );
}

export function Switch({ checked, onChange, disabled }: { checked: boolean; onChange: (v: boolean) => void; disabled?: boolean }) {
  return (
    <label className="switch">
      <input type="checkbox" checked={checked} disabled={disabled} onChange={(e) => onChange(e.target.checked)} />
      <span />
    </label>
  );
}

/** A dropdown in the theme: the button shows the choice; the list is drawn here (not the browser's own).
 *  Keys: arrows, Home/End, Enter or Space to choose, Esc to close. */
export function Select({ value, options, onChange, disabled, style }: {
  value: string; options: [string, string][]; onChange: (v: string) => void; disabled?: boolean; style?: React.CSSProperties;
}) {
  const [open, setOpen] = useState(false);
  const [act, setAct] = useState(0);
  const [pos, setPos] = useState<React.CSSProperties>({});
  const btn = useRef<HTMLButtonElement>(null);
  const menu = useRef<HTMLDivElement>(null);
  const idx = Math.max(0, options.findIndex(([v]) => v === value));
  const show = () => {
    const r = btn.current!.getBoundingClientRect();
    const below = innerHeight - r.bottom - 12, above = r.top - 12, h = Math.min(options.length * 40 + 12, 340);
    const down = below >= h || below >= above;
    setPos({ left: Math.max(8, Math.min(r.left, innerWidth - Math.max(r.width, 160) - 8)), minWidth: Math.max(r.width, 160),
      ...(down ? { top: r.bottom + 6, maxHeight: Math.min(340, below) } : { top: Math.max(8, r.top - 6 - Math.min(h, above)), maxHeight: Math.min(340, above) }) });
    setAct(idx);
    setOpen(true);
  };
  const choose = (i: number) => { setOpen(false); btn.current?.focus({ preventScroll: true }); if (options[i] && options[i][0] !== value) onChange(options[i][0]); };
  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => {
      if (!menu.current?.contains(e.target as Node) && !btn.current?.contains(e.target as Node)) setOpen(false);
    };
    const scroll = (e: Event) => { if (!menu.current?.contains(e.target as Node)) setOpen(false); };
    const resize = () => setOpen(false);
    document.addEventListener("mousedown", away, true);
    document.addEventListener("scroll", scroll, true);
    window.addEventListener("resize", resize);
    return () => { document.removeEventListener("mousedown", away, true); document.removeEventListener("scroll", scroll, true); window.removeEventListener("resize", resize); };
  }, [open]);
  // the active option into view inside the list only: scrollIntoView also moved the page under it (2026-12-02,
  // Aurora PC > Connection > Admin rights)
  useEffect(() => {
    const m = menu.current, o = m?.children[act] as HTMLElement | undefined;
    if (!m || !o) return;
    if (o.offsetTop < m.scrollTop) m.scrollTop = o.offsetTop - 6;
    else if (o.offsetTop + o.offsetHeight > m.scrollTop + m.clientHeight) m.scrollTop = o.offsetTop + o.offsetHeight - m.clientHeight + 6;
  }, [open, act]);
  const key = (e: React.KeyboardEvent) => {
    if (!open) {
      if (["ArrowDown", "ArrowUp", "Enter", " "].includes(e.key)) { e.preventDefault(); show(); }
      return;
    }
    if (e.key === "ArrowDown") { e.preventDefault(); setAct((a) => Math.min(options.length - 1, a + 1)); }
    else if (e.key === "ArrowUp") { e.preventDefault(); setAct((a) => Math.max(0, a - 1)); }
    else if (e.key === "Home") { e.preventDefault(); setAct(0); }
    else if (e.key === "End") { e.preventDefault(); setAct(options.length - 1); }
    else if (e.key === "Enter" || e.key === " ") { e.preventDefault(); choose(act); }
    else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); setOpen(false); }
    else if (e.key === "Tab") setOpen(false);
  };
  return (
    <>
      <button ref={btn} type="button" className="dd-btn" style={style} disabled={disabled} aria-haspopup="listbox" aria-expanded={open}
        onClick={() => (open ? setOpen(false) : show())} onKeyDown={key}>
        <span className="v">{options[idx]?.[1] ?? ""}</span>
      </button>
      {open ? createPortal(
        <div ref={menu} className="dd-menu" role="listbox" style={pos}>
          {options.map(([v, n], i) => (
            <div key={v} role="option" aria-selected={v === value} className={`dd-opt${v === value ? " on" : ""}${i === act ? " act" : ""}`}
              onMouseMove={() => i !== act && setAct(i)} onMouseDown={(e) => { e.preventDefault(); choose(i); }}>{n}</div>
          ))}
        </div>, document.body) : null}
    </>
  );
}

/** A number with − and + beside it (the browser's own arrows are hidden). */
export function NumberInput({ value, onChange, min, max, step = 1, integer }: {
  value: number | string | undefined; onChange: (v: number) => void; min?: number; max?: number; step?: number; integer?: boolean;
}) {
  const t = useT();
  const clamp = (n: number) => Math.min(max ?? Infinity, Math.max(min ?? -Infinity, n));
  const nudge = (d: number) => onChange(clamp((Number(value) || 0) + d * step));
  return (
    <span className="num">
      <button type="button" tabIndex={-1} aria-label={t("Less")} onClick={() => nudge(-1)}>−</button>
      <input type="number" value={value ?? ""} min={min} max={max} step={step}
        onChange={(e) => { const n = integer ? parseInt(e.target.value, 10) : parseFloat(e.target.value); if (!Number.isNaN(n)) onChange(n); }} />
      <button type="button" tabIndex={-1} aria-label={t("More")} onClick={() => nudge(1)}>+</button>
    </span>
  );
}

/** A labelled field above its input. */
export function Field({ label, children, style }: { label: ReactNode; children: ReactNode; style?: React.CSSProperties }) {
  return <label className="f" style={style}>{label}{children}</label>;
}

export const Pill = ({ tone, children }: { tone?: "ok" | "bad" | "warn" | ""; children: ReactNode }) =>
  <span className={`pill ${tone || ""}`}>{children}</span>;

export const Dot = ({ tone }: { tone?: "ok" | "bad" | "warn" | "" }) => <span className={`dot ${tone || ""}`} />;

// ---------------------------------------------------------------------------------------------- blocks

export function Tile({ k, v, s, dot, icon, onClick }: {
  k: ReactNode; v: ReactNode; s?: ReactNode; dot?: "ok" | "bad" | "warn" | ""; icon?: string; onClick?: () => void;
}) {
  return (
    <div className={`tile${onClick ? " go" : ""}`} onClick={onClick}>
      {icon ? <span className="ti"><Icon name={icon} /></span> : null}
      <div className="k">{k}</div>
      <div className="v">{dot ? <Dot tone={dot} /> : null}{v}</div>
      <div className="s">{s}</div>
    </div>
  );
}

export const List = ({ children }: { children: ReactNode }) => <div className="list">{children}</div>;

/** A row: icon, title and a line under it, and its control on the right. */
export function Row({ icon, title, sub, children, titleAttr, style }: {
  icon?: ReactNode; title: ReactNode; sub?: ReactNode; children?: ReactNode; titleAttr?: string; style?: React.CSSProperties;
}) {
  return (
    <div className="row" title={titleAttr} style={style}>
      {icon}
      <div className="grow">
        <div className="t">{title}</div>
        {sub ? <div className="s">{sub}</div> : null}
      </div>
      {children}
    </div>
  );
}

/** The big card at the top of an overview: the logo, a greeting, a sentence, chips and actions. */
export function Hero({ hi, say, chips, actions }: { hi: ReactNode; say?: ReactNode; chips?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="hero">
      <span className="orb"><img src="/logo.png" alt="" /></span>
      <div className="grow">
        <p className="hi">{hi}</p>
        {say ? <p className="say">{say}</p> : null}
        {chips ? <div className="chips">{chips}</div> : null}
      </div>
      {actions ? <div className="acts">{actions}</div> : null}
    </div>
  );
}

/** A panel with a title row (icon, title, a count, an action) over its content. */
export function Box({ icon, title, n, action, children, className }: {
  icon?: string; title: ReactNode; n?: ReactNode; action?: ReactNode; children: ReactNode; className?: string;
}) {
  return (
    <div className={`panel box ${className || ""}`}>
      <div className="bh">
        {icon ? <span className="ti"><Icon name={icon} /></span> : null}
        <span className="t">{title}</span>{n != null ? <span className="n">{n}</span> : null}
        <span className="spacer" />{action}
      </div>
      {children}
    </div>
  );
}

/** "Good morning" etc. by the hour. */
export function greeting(t: (s: string) => string): string {
  const h = new Date().getHours();
  return t(h < 5 ? "Good night" : h < 12 ? "Good morning" : h < 18 ? "Good afternoon" : "Good evening");
}

export const Banner = ({ children }: { children: ReactNode }) => <div className="banner">{children}</div>;

/** A window over the page; Esc and a click outside close it. */
export function Modal({ head, children, foot, onClose, width }: {
  head: ReactNode; children: ReactNode; foot?: ReactNode; onClose: () => void; width?: number;
}) {
  const t = useT();
  useEffect(() => {
    const key = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    document.addEventListener("keydown", key);
    return () => document.removeEventListener("keydown", key);
  }, [onClose]);
  return (
    <div className="modal" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="sheet" role="dialog" aria-modal="true" style={width ? { width: `min(${width}px, 94vw)` } : undefined}>
        <div className="top">
          <div className="grow">{head}</div>
          <button className="btn ghost sm" title={t("Close (Esc)")} onClick={onClose}><Icon name="close" size={14} /></button>
        </div>
        <div className="mbody">{children}</div>
        {foot ? <div className="mfoot">{foot}</div> : null}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------------------------- toast

type Toast = (text: string, bad?: boolean) => void;
const ToastCtx = createContext<Toast>(() => {});

export function ToastProvider({ children }: { children: ReactNode }) {
  const [msg, setMsg] = useState<{ text: string; bad: boolean; on: boolean }>({ text: "", bad: false, on: false });
  const timer = useRef<number>(0);
  const show = useCallback<Toast>((text, bad = false) => {
    setMsg({ text, bad, on: true });
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => setMsg((m) => ({ ...m, on: false })), 2800);
  }, []);
  // code outside React (an API helper) shows one with: dispatchEvent(new CustomEvent("aurora-toast", {detail}))
  useEffect(() => {
    const on = (e: Event) => { const d = (e as CustomEvent).detail || {}; show(String(d.text || ""), !!d.bad); };
    window.addEventListener("aurora-toast", on);
    return () => window.removeEventListener("aurora-toast", on);
  }, [show]);
  return (
    <ToastCtx.Provider value={show}>
      {children}
      <div className={`toast${msg.on ? " show" : ""}${msg.bad ? " bad" : ""}`}>{msg.text}</div>
    </ToastCtx.Provider>
  );
}

export const useToast = () => useContext(ToastCtx);
