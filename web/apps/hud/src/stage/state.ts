// The stage: what the user asked for, over the home screen (Stage.tsx). This page keeps here what is on it and
// when the user last closed it; the hub keeps the panels themselves (panels.py).
import type { Panel } from "../api";
import { isHidden } from "../panels/board";
import { changed, live } from "../store";
import type { Size } from "../widgets/grid";

export const stg = {
  opened: [] as string[],     // panels put on the stage (a tap, a talk, an urgent popup), newest last
  closedAt: 0,                // the hub's time of the last close: what came before it is over
  auto: new Set<string>(),    // popups and kept panels already put on the stage once by themselves
};

export function openOnStage(key: string): void {
  stg.opened = [...stg.opened.filter((k) => k !== key), key];
  changed();
}

// a camera widget has no panel of its own: the stage draws one for it
const CAM = "local:cam:";
export const camKey = (camera: string) => CAM + camera;
function camPanel(key: string): Panel {
  const camera = key.slice(CAM.length);
  return { key, id: key, source: "aurora", own: true, sender: "Aurora", title: camera, icon: "camera", tone: null, kind: "keep",
    where: "full", pinned: false, left_s: null, pop: null, seq: 1e9, at: 0, blocks: [["video", { camera }]] };
}
export const isLocal = (key: string) => key.startsWith("local:");

/** The panels on the stage now (newest last): a big one first, then what was opened. */
export function stagePanels(full: Panel | null, reply: Panel | null): Panel[] {
  const all = live.S?.panels || [];
  const out: Panel[] = [];
  if (reply && reply.at > stg.closedAt && !isHidden(reply.key)) out.push(reply);
  for (const k of stg.opened) {
    const p = isLocal(k) ? camPanel(k) : all.find((x) => x.key === k);
    if (p && !isHidden(p.key) && !out.includes(p)) out.push(p);
  }
  if (full && !isHidden(full.key) && !out.includes(full)) out.push(full);
  // keys the hub no longer has are forgotten
  stg.opened = stg.opened.filter((k) => isLocal(k) || all.some((x) => x.key === k));
  return out;
}

// ------------------------------------------------------------------------------------------- pinned tiles

const TKEY = "aurora_tile_sizes";
let sizes: Record<string, Size> = (() => { try { return JSON.parse(localStorage.getItem(TKEY) || "{}"); } catch { return {}; } })();

/** The size a kept panel's tile has on this screen (a camera l, the others m, until the user picks one). */
export function tileSize(p: Panel): Size {
  return sizes[p.key] || (p.blocks.some(([k]) => k === "video") ? "l" : "m");
}
export function setTileSize(key: string, size: Size): void {
  sizes = { ...sizes, [key]: size };
  try { localStorage.setItem(TKEY, JSON.stringify(sizes)); } catch { /* private mode */ }
  changed();
}
