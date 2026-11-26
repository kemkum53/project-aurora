// The panels on the screen: where each one goes (the rules in docs/SCREEN.md), and what a tap sends to the hub.
// The hub keeps the panels (hub/app/panels.py); this page only places them and passes the user's taps on.
import { api, type Panel } from "../api";
import { changed, live } from "../store";

// ✕ shows at once; the hub's list catches up on the next poll
const hidden = new Set<string>();
// a toggle flipped here, until the hub's state has it (2 s at most)
const flipped = new Map<string, { on: boolean; until: number }>();
// popups already on screen once: they stay up even if Aurora starts speaking
const shownPops = new Set<string>();

export const isHidden = (key: string) => hidden.has(key);

export async function panelOp(body: Record<string, unknown>): Promise<any> {
  try { return await api("panel", body); } catch { return null; }
}
export function hidePanel(key: string): void {
  hidden.add(key); changed();
  void panelOp({ op: "hide", key });
}
export const pinPanel = (key: string, on: boolean) => panelOp({ op: "pin", key, on });
export const touchPanel = (key: string) => panelOp({ op: "touch", key });
export const timerOp = (key: string, action: "pause" | "resume" | "add" | "stop", seconds = 0) =>
  panelOp({ op: "timer", key, action, seconds });
export function press(key: string, button: string): Promise<any> {
  return panelOp({ op: "press", key, button });
}
export function flipToggle(key: string, id: string, on: boolean): void {
  flipped.set(key + "\u0000" + id, { on, until: Date.now() + 2000 });
  changed();
  void press(key, id);
}
export function toggleOn(key: string, id: string, hubOn: boolean): boolean {
  const f = flipped.get(key + "\u0000" + id);
  if (!f) return hubOn;
  if (Date.now() > f.until || f.on === hubOn) { flipped.delete(key + "\u0000" + id); return hubOn; }
  return f.on;
}

/** Seconds left from a value the hub gave at the last poll, counted on here between polls. */
export function since(left: number): number {
  return Math.max(0, left - (Date.now() - live.lastOk) / 1000);
}

const urgent = (p: Panel) => p.tone === "warn" || p.tone === "bad";

export type Layout = {
  side: Panel[];          // the kept panels on screen (pinned first, newest next), at most 3
  more: Panel[];          // kept panels that did not fit (in the sheet's Panels tab)
  reply: Panel | null;    // the reply's panel, beside the words
  pop: Panel | null;      // the popup on top
  behind: Panel | null;   // the one under it (scaled down on a desktop)
  queue: Panel[];         // popups waiting their turn
  full: Panel | null;     // a big panel in the middle
};

export function layout(panels: Panel[], speaking: boolean): Layout {
  // widget panels only show on the home screen's grid (widgets/)
  const all = panels.filter((p) => !hidden.has(p.key) && p.kind !== "widget");
  // a hidden panel the hub no longer has is forgotten
  for (const k of [...hidden]) if (!panels.some((p) => p.key === k)) hidden.delete(k);
  const full = all.filter((p) => p.where === "full" && p.kind !== "pop").sort((a, b) => b.seq - a.seq)[0] || null;
  const keeps = all.filter((p) => p.kind === "keep" && p !== full)
    .sort((a, b) => (+b.pinned - +a.pinned) || b.seq - a.seq);
  const reply = all.filter((p) => p.kind === "reply" && p !== full).sort((a, b) => b.seq - a.seq)[0] || null;
  // popups: urgent first, then the newest; while Aurora speaks a new calm one waits
  const pops = all.filter((p) => p.kind === "pop").sort((a, b) => (+urgent(b) - +urgent(a)) || b.seq - a.seq);
  const ready = pops.filter((p) => !speaking || urgent(p) || shownPops.has(p.key));
  ready.slice(0, 2).forEach((p) => shownPops.add(p.key));
  for (const k of [...shownPops]) if (!pops.some((p) => p.key === k)) shownPops.delete(k);
  return {
    side: keeps.slice(0, 3), more: keeps.slice(3), reply, full,
    pop: ready[0] || null, behind: ready[1] || null,
    queue: [...ready.slice(2), ...pops.filter((p) => !ready.includes(p))],
  };
}
