// Aurora PC's page: Overview, Capabilities, Plugins, Add plugin, Connection, and the first-run wizard.
import { createContext, useCallback, useContext, useEffect, useState } from "react";

import { Shell } from "@ui/components";
import { applyPack, useT } from "@ui/i18n";

import { api, type State } from "./api";
import Caps from "./pages/Caps";
import Connection from "./pages/Connection";
import Home from "./pages/Home";
import Plugins from "./pages/Plugins";
import Voice from "./pages/Voice";
import Wizard from "./pages/Wizard";

type Ctx = { S: State; reload: () => Promise<State>; go: (page: string) => void; openWizard: (step?: number) => void };
const AppCtx = createContext<Ctx>(null as unknown as Ctx);
export const useApp = () => useContext(AppCtx);

const PAGES: [string, string, string][] = [
  ["home", "Overview", "home"], ["caps", "Capabilities", "caps"], ["voice", "Voice", "speaker"], ["plugins", "Plugins", "plugins"],
  ["link", "Connection", "link"],
];

// Nothing is reloaded while the user types or a window is open (the reload would reset what they do).
const busyUi = () => !!document.querySelector("input:focus, select:focus, textarea:focus, .modal");

export default function App() {
  const t = useT();
  const [S, setS] = useState<State | null>(null);
  const [page, setPage] = useState(location.hash.slice(1) || "home");
  const [wizard, setWizard] = useState<number | null>(null);

  const reload = useCallback(async () => {
    const s = await api<State>("/api/state");
    applyPack(s.ui);
    setS(s);
    return s;
  }, []);

  useEffect(() => {
    void reload();
    const id = window.setInterval(() => { if (!busyUi()) void reload(); }, 10000);
    const hash = () => setPage(location.hash.slice(1) || "home");
    window.addEventListener("hashchange", hash);
    // a fresh install opens the wizard by itself
    api<{ open?: boolean }>("/api/setup").then((s) => { if (s.open) setWizard(0); }).catch(() => {});
    return () => { window.clearInterval(id); window.removeEventListener("hashchange", hash); };
  }, [reload]);

  const go = useCallback((p: string) => { location.hash = p; setPage(p); }, []);
  if (!S) return null;

  const running = S.plugins.filter((p) => p.enabled && p.state === "running").length;
  const capsOn = S.capabilities.filter((c) => c.on).length;
  const count: Record<string, string> = { plugins: `${running}/${S.plugins.length}`, caps: `${capsOn}/${S.capabilities.length}` };
  const nav = PAGES.map(([id, title, icon]) => ({ id, title, icon, count: count[id] }));
  const Body = { home: Home, caps: Caps, voice: Voice, plugins: Plugins, link: Connection }[page] || Home;

  return (
    <AppCtx.Provider value={{ S, reload, go, openWizard: (step = 0) => setWizard(step) }}>
      <Shell brand="AURORA PC" sub={`${S.config.name} · ${S.adp.device_id || t("not paired")}`} nav={nav} page={page} onPage={go}
        foot={<div className="s" style={{ padding: "0 10px" }}>{t("Version {v}", { v: S.version })}</div>}>
        <Body />
      </Shell>
      {wizard !== null ? <Wizard start={wizard} onClose={() => setWizard(null)} /> : null}
    </AppCtx.Provider>
  );
}
