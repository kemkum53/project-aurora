// The sheet from the bottom (the menu button): everything that is not the home screen, one tab each. Every tab
// stays mounted (each keeps what was open, typed or scrolled in it); only the one on screen follows the live state.
import { useEffect, useRef } from "react";

import type { Panel } from "./api";
import { PanelView } from "./panels/Panel";
import { Icon } from "./panels/icons";
import { live, useLive } from "./store";
import { useTx } from "./tx";
import Caps from "./views/Caps";
import Hist from "./views/Hist";
import Jobs from "./views/Jobs";
import { Activity, Chat, Devices } from "./views/Live";
import Mem from "./views/Mem";
import Speech from "./views/Speech";

export const TABS: [string, string][] = [["chat", "Chat"], ["hist", "History"], ["jobs", "Jobs"], ["panels", "Panels"],
  ["devices", "Devices"], ["mem", "Memory"], ["caps", "Capabilities"], ["speech", "Voice"], ["activity", "Activity"]];

export function Sheet({ open, tab, setTab, onClose, onEditHome }: {
  open: boolean; tab: string; setTab: (t: string) => void; onClose: () => void; onEditHome: () => void;
}) {
  const { t } = useTx();
  useLive();
  const row = useRef<HTMLDivElement>(null);
  // the tab on screen is brought into view when the row scrolls sideways (a phone)
  useEffect(() => {
    const r = row.current, b = r?.querySelector("button.on") as HTMLElement | null;
    if (!r || !b || r.scrollWidth <= r.clientWidth) return;
    r.scrollTo({ left: b.offsetLeft - (r.clientWidth - b.clientWidth) / 2, behavior: "smooth" });
  }, [tab, open]);
  const ags = live.S?.agents || [];
  const nrun = ags.filter((a) => a.state === "running").length;
  const npan = (live.S?.panels || []).filter((p) => p.kind !== "widget").length;
  const on = (id: string) => open && tab === id;
  return (
    <>
      <div className={`scrim${open ? " on" : ""}`} onClick={onClose} />
      <section className={`sheet${open ? " on" : ""}`} aria-hidden={!open} role="dialog" aria-label={t("Menu")}>
        <div className="grab" onClick={onClose} />
        <div className="stabs-wrap">
          <div className="stabs" role="tablist" ref={row}>
            {TABS.map(([id, name]) => (
              <button type="button" key={id} role="tab" aria-selected={tab === id} className={tab === id ? "on" : ""} onClick={() => setTab(id)}>
                {t(name)}{id === "jobs" && nrun ? <small>{nrun}</small> : id === "panels" && npan ? <small>{npan}</small> : null}
              </button>
            ))}
            <button type="button" className="stab-link" onClick={onEditHome}><Icon name="edit" />{t("Edit home screen")}</button>
            <a className="stab-link" href="/settings"><Icon name="settings" />{t("Settings")}</a>
          </div>
          <button type="button" className="sclose" aria-label={t("Close")} onClick={onClose}><Icon name="close" /></button>
        </div>
        <div className="sbody">
          <div className={`view v-one${on("chat") ? " on" : ""}`}><Chat active={on("chat")} /></div>
          <Hist active={on("hist")} />
          <Jobs active={on("jobs")} />
          <Panels active={on("panels")} />
          <div className={`view v-one${on("devices") ? " on" : ""}`}><Devices active={on("devices")} /></div>
          <Mem active={on("mem")} />
          <Caps active={on("caps")} />
          <Speech active={on("speech")} />
          <div className={`view v-one${on("activity") ? " on" : ""}`}><Activity active={on("activity")} /></div>
        </div>
      </section>
    </>
  );
}

/** Every panel on the screens now, also the kept ones that did not fit at the side. */
function Panels({ active }: { active: boolean }) {
  const { t } = useTx();
  const ps: Panel[] = active ? (live.S?.panels || []).filter((p) => p.kind !== "widget").sort((a, b) => (+b.pinned - +a.pinned) || b.seq - a.seq) : [];
  return (
    <div className={`view v-panels${active ? " on" : ""}`}>
      {ps.length ? <div className="pgrid">{ps.map((p) => <PanelView key={p.key} p={p} />)}</div>
        : <div className="empty">{t("No panels on the screen")}</div>}
    </div>
  );
}
