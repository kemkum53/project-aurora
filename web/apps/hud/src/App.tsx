// The hub's home screen (/aurora): the home screen itself, the sheet with everything else (the menu), the key gate
// and the requests of new screens.
import { useEffect, useState } from "react";

import { applyPack, type UiPack } from "@ui/i18n";

import { api, auth, screenName, setToken } from "./api";
import { Gate, ScreenRequests } from "./Gate";
import { Home } from "./Home";
import { Sheet, TABS } from "./Sheet";
import { live, useLive } from "./store";

// the old page's ?view= names
const OLD: Record<string, string> = { live: "chat" };

/** Runs fn now and again until it returns true, once there is a key. */
function whenKeyed(fn: () => Promise<boolean>, retry: number) {
  const go = async () => { if (!auth.token || !(await fn().catch(() => false))) setTimeout(go, retry); };
  void go();
}

export default function App() {
  useLive();
  const asked = new URLSearchParams(location.search).get("view") || "";
  const first = OLD[asked] || asked;
  const [tab, setTab] = useState(() => (TABS.some(([id]) => id === first) ? first : "chat"));
  const [open, setOpen] = useState(() => TABS.some(([id]) => id === first));
  const [brand, setBrand] = useState("Aurora");
  live.view = open ? tab : "home";

  useEffect(() => {
    // A browser that came in with the hub's own key takes a key of its own (screens.py): it is then listed under
    // Settings > Devices > Screens and can be removed there alone. A screen with its own key is left as it is.
    if (auth.token) api("screens/enrol", { name: screenName() }).then((r) => {
      if (r.key) setToken(r.key);
      if (r.screen) localStorage.setItem("aurora_screen", r.screen);
    }).catch(() => {});
    whenKeyed(async () => {
      const c = await api("config");
      const b = String(c.config.assistant_name || "Aurora");
      setBrand(b); document.title = b;
      return true;
    }, 3000);
    // The interface language (Settings > Assistant > Interface language): asked at start and every few minutes.
    whenKeyed(async () => { applyPack(await api<UiPack>("ui")); return true; }, 3000);
    const id = setInterval(() => { if (auth.token) api<UiPack>("ui").then(applyPack).catch(() => {}); }, 300000);
    return () => clearInterval(id);
  }, []);

  // Esc closes the sheet
  useEffect(() => {
    if (!open) return;
    const key = (e: KeyboardEvent) => {
      if (e.key !== "Escape" || e.defaultPrevented) return;
      const el = document.activeElement;
      if (el && (el.tagName === "TEXTAREA" || el.tagName === "INPUT")) return;
      e.preventDefault(); setOpen(false);
    };
    document.addEventListener("keydown", key);
    return () => document.removeEventListener("keydown", key);
  }, [open]);

  return (
    <div className="hud">
      <Home brand={brand} sheetOpen={open} openSheet={(t) => { if (t) setTab(t); setOpen(true); }} />
      <Sheet open={open} tab={tab} setTab={setTab} onClose={() => setOpen(false)} />
      <Gate />
      <ScreenRequests />
    </div>
  );
}
