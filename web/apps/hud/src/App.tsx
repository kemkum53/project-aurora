// The hub's home screen (/aurora): the brand, the views and the clock; every view stays mounted (each keeps what
// was open, typed or scrolled in it) and only the one on screen follows the live state.
import { useEffect, useState } from "react";

import { applyPack, locale, type UiPack } from "@ui/i18n";

import { api, auth, screenName, setToken } from "./api";
import { Gate, ScreenRequests } from "./Gate";
import { HexGrid } from "./Reactor";
import { live, polled, useLive } from "./store";
import { useTx } from "./tx";
import Caps from "./views/Caps";
import Hist from "./views/Hist";
import Jobs from "./views/Jobs";
import LiveView from "./views/Live";
import Mem from "./views/Mem";
import Speech from "./views/Speech";

const VIEWS: [string, string][] = [["live", "LIVE"], ["caps", "CAPABILITIES"], ["hist", "HISTORY"], ["mem", "MEMORY"], ["speech", "VOICE"], ["jobs", "JOBS"]];

/** Runs fn now and again until it returns true, once there is a key. */
function whenKeyed(fn: () => Promise<boolean>, retry: number) {
  const go = async () => { if (!auth.token || !(await fn().catch(() => false))) setTimeout(go, retry); };
  void go();
}

export default function App() {
  const { t } = useTx();
  useLive();
  const [view, setView] = useState(() => {
    const v = new URLSearchParams(location.search).get("view");
    return v && VIEWS.some(([id]) => id === v) ? v : "live";
  });
  const [brand, setBrand] = useState("AURORA");
  live.view = view;
  // on a phone the tabs scroll sideways: the one on screen is brought into view (also when opened with ?view=);
  // only the tab row scrolls, never the page
  useEffect(() => {
    const row = document.querySelector(".views") as HTMLElement | null, b = row?.querySelector("button.on") as HTMLElement | null;
    if (!row || !b || row.scrollWidth <= row.clientWidth) return;
    const rr = row.getBoundingClientRect(), br = b.getBoundingClientRect();
    row.scrollTo({ left: row.scrollLeft + br.left - rr.left - (rr.width - br.width) / 2, behavior: "smooth" });
  }, [view]);

  useEffect(() => {
    // A browser that came in with the hub's own key takes a key of its own (screens.py): it is then listed under
    // Settings > Devices > Screens and can be removed there alone. A screen with its own key is left as it is.
    if (auth.token) api("screens/enrol", { name: screenName() }).then((r) => {
      if (r.key) setToken(r.key);
      if (r.screen) localStorage.setItem("aurora_screen", r.screen);
    }).catch(() => {});
    whenKeyed(async () => {
      const c = await api("config");
      const b = String(c.config.assistant_name || "Aurora").toUpperCase();
      setBrand(b); document.title = b;
      return true;
    }, 3000);
    // The interface language (Settings > Assistant > Interface language): asked at start and every few minutes.
    whenKeyed(async () => { applyPack(await api<UiPack>("ui")); return true; }, 3000);
    const id = setInterval(() => { if (auth.token) api<UiPack>("ui").then(applyPack).catch(() => {}); }, 300000);
    return () => clearInterval(id);
  }, []);

  const ags = live.S?.agents || [];
  const nrun = ags.filter((a) => a.state === "running").length;
  return (
    <div className="hud">
      <HexGrid />
      <div className="vignette" />
      <header className="hhead">
        <div className="brand"><img src="/static/logo.png" alt="" /><div style={{ minWidth: 0 }}><div className="name">{brand}</div><div className="sub">{t("HOME ASSISTANT")}</div></div></div>
        <div className="views" role="tablist">
          {VIEWS.map(([id, name]) => (
            <button key={id} role="tab" aria-selected={view === id} className={view === id ? "on" : ""}
              onClick={() => setView(id)}>
              {t(name)}{id === "jobs" && nrun ? ` (${nrun})` : ""}
            </button>
          ))}
        </div>
        <Clock />
      </header>
      <LiveView active={view === "live"} />
      <Caps active={view === "caps"} />
      <Hist active={view === "hist"} />
      <Mem active={view === "mem"} />
      <Speech active={view === "speech"} />
      <Jobs active={view === "jobs"} />
      <Gate />
      <ScreenRequests />
    </div>
  );
}

function Clock() {
  const { t } = useTx();
  const [now, setNow] = useState(() => new Date());
  useEffect(() => { const id = setInterval(() => setNow(new Date()), 1000); return () => clearInterval(id); }, []);
  const off = polled && Date.now() - live.lastOk > 3000;
  return (
    <div className="clock">
      <div className="t">{now.toLocaleTimeString(locale())}</div>
      <div className="d">{now.toLocaleDateString(locale(), { weekday: "long", day: "numeric", month: "long" })}</div>
      {off ? <div className="off">{t("NO CONNECTION")}</div> : null}
    </div>
  );
}
