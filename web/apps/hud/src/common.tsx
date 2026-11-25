// Small pieces the home screen's views share.
import { useEffect, useRef, useState, useSyncExternalStore, type ReactNode } from "react";

import { live, satName, subscribe } from "./store";
import { L, upper, useTx } from "./tx";

/** The live state for a view: it re-renders with every poll only while it is on screen. */
export function useLiveWhen(active: boolean): number {
  return useSyncExternalStore(subscribe, () => (active ? live.version : -1));
}

/** A panel: its title row (the title, a count, buttons at the right edge) over its content. */
export function Frame({ title, children, style, className }: { title: ReactNode; children: ReactNode; style?: React.CSSProperties; className?: string }) {
  return <section className={`frame ${className || ""}`} style={style}><h2>{title}</h2>{children}</section>;
}

/** A button that asks once: the first click shows SURE? for 3 s, the second one does it (and stays disabled). */
export function Sure({ label, onYes, className = "mini muted", style }: {
  label: string; onYes: () => Promise<unknown> | void; className?: string; style?: React.CSSProperties;
}) {
  const { t } = useTx();
  const [armed, setArmed] = useState(false);
  const [done, setDone] = useState(false);
  const timer = useRef(0);
  useEffect(() => () => clearTimeout(timer.current), []);
  return (
    <button type="button" className={className} style={style} disabled={done} onClick={async (e) => {
      e.stopPropagation();
      if (!armed) { setArmed(true); timer.current = window.setTimeout(() => setArmed(false), 3000); return; }
      setDone(true);
      try { await onYes(); } catch { /* the next state shows what happened */ }
    }}>{armed ? t("SURE?") : t(label)}</button>
  );
}

// "SAVED" next to the settings' title: shown for a moment after anything is saved, from any view.
const savedSubs = new Set<() => void>();
export function flashSaved(): void { savedSubs.forEach((f) => f()); }
export function Saved() {
  const { t } = useTx();
  const [on, setOn] = useState(false);
  useEffect(() => {
    let timer = 0;
    const f = () => { setOn(true); clearTimeout(timer); timer = window.setTimeout(() => setOn(false), 1200); };
    savedSubs.add(f);
    return () => { savedSubs.delete(f); clearTimeout(timer); };
  }, []);
  return <span className={`saved${on ? " on" : ""}`}>{t("SAVED")}</span>;
}

/** A device's (or a source's) name in capitals, as the old page showed it: "THIS SCREEN". */
export function satUp(id?: string): string {
  const n = satName(id), up = n.toUpperCase(), l = L(up);
  return l !== up ? l : upper(L(n));
}
