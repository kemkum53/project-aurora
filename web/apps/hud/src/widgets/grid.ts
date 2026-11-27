// The home screen's grid (hub/app/home.py keeps it per screen): the cells, the widget sizes, the background themes,
// a default layout per screen, and the rules the hub applies too (a widget fits the grid and overlaps none).
import { useEffect, useState } from "react";

import { api, auth, type Panel } from "../api";
import { scale } from "../scale";
import { live } from "../store";

export type Size = "xs" | "s" | "w" | "m" | "l" | "xl";
export type Kind = "clock" | "today" | "jobs" | "devices" | "camera" | "chat" | "panel";
// hide: the parts of it the user hid on this screen (parts.ts)
export type Item = { id: string; widget: Kind; size: Size; x: number; y: number; panel?: string; camera?: string; hide?: string[] };
export type HomeLayout = { grid: string; theme: string; items: Item[] };

// the hub's tables (GET /api/hub/home replaces them)
export const meta = {
  grids: { "4x6": [4, 6], "8x5": [8, 5], "12x6": [12, 6] } as Record<string, [number, number]>,
  sizes: { xs: [2, 1], s: [2, 2], w: [4, 1], m: [4, 2], l: [4, 4], xl: [6, 4] } as Record<Size, [number, number]>,
  themes: ["lava", "aurora", "stars", "mist", "dusk", "plain"],
};
export const SIZE_ORDER: Size[] = ["xs", "s", "w", "m", "l", "xl"];
/** The sizes a kept panel shown for now gets (a timer's card needs two rows). */
export const TEMP_SIZES: Size[] = ["s", "m", "l", "xl"];

/** The sizes each of Aurora's own widgets comes in. */
const OWN_SIZES: Record<Exclude<Kind, "panel">, Size[]> = {
  clock: ["xs", "s", "w", "m", "l", "xl"], today: ["xs", "s", "w", "m", "l", "xl"], jobs: ["xs", "s", "w", "m", "l"],
  devices: ["xs", "s", "w", "m", "l"], camera: ["s", "m", "l", "xl"], chat: ["w", "m", "l"],
};

export const dims = (size: Size) => meta.sizes[size] || [2, 2];
/** A grid's columns and rows; "4x9" and the like (not one of the hub's) are the phone view below. */
export function cells(grid: string): [number, number] {
  if (meta.grids[grid]) return meta.grids[grid];
  const m = /^(\d+)x(\d+)$/.exec(grid);
  return m ? [+m[1], +m[2]] : [8, 5];
}

export const widgetPanels = (): Panel[] => (live.S?.panels || []).filter((p) => p.kind === "widget");
export const panelFor = (it: Item) => (it.widget === "panel" ? widgetPanels().find((p) => p.key === it.panel) || null : null);

/** The sizes a widget is offered in (a plugin's widget: the ones it lists), only those that fit the grid. */
export function sizesOf(it: Pick<Item, "widget" | "panel">, grid?: string): Size[] {
  let out: Size[];
  if (it.widget === "panel") {
    const p = widgetPanels().find((q) => q.key === it.panel);
    out = p?.sizes ? SIZE_ORDER.filter((s) => p.sizes![s]?.length) : ["m", "l"];
  } else out = OWN_SIZES[it.widget] || ["m"];
  if (!grid) return out;
  const [c, r] = cells(grid);
  return out.filter((s) => dims(s)[0] <= c && dims(s)[1] <= r);
}

/** Whether an item at (x, y) in its size fits the grid and overlaps none of the others (skip: its own id). */
export function fits(items: Item[], grid: string, it: Pick<Item, "size" | "x" | "y">, skip?: string): boolean {
  const [c, r] = cells(grid), [w, h] = dims(it.size);
  if (it.x < 0 || it.y < 0 || it.x + w > c || it.y + h > r) return false;
  return !items.some((o) => {
    if (o.id === skip) return false;
    const [ow, oh] = dims(o.size);
    return it.x < o.x + ow && o.x < it.x + w && it.y < o.y + oh && o.y < it.y + h;
  });
}

/** The first free place for a size, row by row (null: none). */
export function freePlace(items: Item[], grid: string, size: Size, skip?: string): { x: number; y: number } | null {
  const [c, r] = cells(grid);
  for (let y = 0; y < r; y++) for (let x = 0; x < c; x++) if (fits(items, grid, { size, x, y }, skip)) return { x, y };
  return null;
}

/** The layout on another grid: widgets that still fit stay, the others go to the first free places (smaller when
 *  their size does not fit at all); those with no room left are dropped (returned apart). */
export function reflow(L: HomeLayout, grid: string): { layout: HomeLayout; dropped: Item[] } {
  const kept: Item[] = [], moved: Item[] = [], dropped: Item[] = [];
  for (const it of L.items) (fits(kept, grid, it) ? kept : moved).push(it);
  for (const it of moved) {
    // its own size first, then the smaller ones it has
    const ok = sizesOf(it, grid), n = SIZE_ORDER.indexOf(it.size);
    const tries = [it.size, ...ok.filter((s) => SIZE_ORDER.indexOf(s) < n).reverse()];
    let done = false;
    for (const size of tries) {
      if (!ok.includes(size)) continue;
      const at = freePlace(kept, grid, size);
      if (at) { kept.push({ ...it, size, ...at }); done = true; break; }
    }
    if (!done) dropped.push(it);
  }
  return { layout: { ...L, grid, items: kept }, dropped };
}

/** A grid whose cells would be too narrow on this screen (under 60 px: an 8x5 or a 12x6 on a phone). */
export const tooFine = (grid: string) => cells(grid)[0] > 4 && (innerWidth / (scale.z || 1) - 40) / cells(grid)[0] < 60;

/** A layout made for a wider screen, shown on a phone: the widgets in their order (top to bottom, left to right)
 *  packed into 4 columns and as many rows as they need (the page scrolls). Only for showing; editing it starts
 *  from reflow(layout, "4x6"). */
export function phoneView(L: HomeLayout): HomeLayout {
  const order = [...L.items].sort((a, b) => a.y - b.y || a.x - b.x);
  const rows = Math.max(6, order.reduce((n, it) => n + dims(it.size)[1], 0));
  const grid = `4x${rows}`, kept: Item[] = [];
  for (const it of order) {
    const ok = sizesOf(it, "4x6"), n = SIZE_ORDER.indexOf(it.size);
    const size = ok.includes(it.size) ? it.size : ok.filter((s) => SIZE_ORDER.indexOf(s) < n).pop() || ok[0];
    if (!size) continue;
    const at = freePlace(kept, grid, size);
    if (at) kept.push({ ...it, size, ...at });
  }
  const used = kept.reduce((n, it) => Math.max(n, it.y + dims(it.size)[1]), 6);
  return { ...L, grid: `4x${used}`, items: kept };
}

/** A kept panel (a timer, what is playing) shown for now in a free place of the grid; never saved. */
export type Temp = { p: Panel; size: Size; x: number; y: number };

/** The kept panels (in their order: pinned first, newest next) in the grid's free places, in their size or smaller;
 *  the ones with no place left come back apart (the "+N" chip). grow: the grid gets the rows they need (the phone
 *  view, which scrolls). */
export function placeTemps(L: HomeLayout, panels: Panel[], grow = false, pref: (p: Panel) => Size = () => "m"):
  { layout: HomeLayout; temps: Temp[]; more: Panel[] } {
  const [c, r] = cells(L.grid);
  const grid = grow ? `${c}x${r + 2 * panels.length}` : L.grid;
  const taken: Item[] = [...L.items], temps: Temp[] = [], more: Panel[] = [];
  for (const p of panels) {
    // the size it has (pinned: the one picked for it), else a smaller one
    const n = TEMP_SIZES.indexOf(pref(p));
    const size = TEMP_SIZES.slice(0, Math.max(0, n) + 1).reverse().find((s) => dims(s)[0] <= c && freePlace(taken, grid, s));
    if (!size) { more.push(p); continue; }
    const at = freePlace(taken, grid, size)!;
    taken.push({ id: "temp:" + p.key, widget: "panel", size, ...at });
    temps.push({ p, size, ...at });
  }
  const rows = grow ? temps.reduce((n, t) => Math.max(n, t.y + dims(t.size)[1]), r) : r;
  return { layout: grow ? { ...L, grid: `${c}x${rows}` } : L, temps, more };
}

export const newId = () => "w" + Math.random().toString(36).slice(2, 9);

// ------------------------------------------------------------------------------------------- the default

/** The grid this screen gets when nothing is saved: a phone or tablet held upright 4x6, a very wide one 12x6. */
export function gridForScreen(): string {
  const w = innerWidth, h = innerHeight;
  if (w < 900 && h > w) return "4x6";
  if (w >= 1800) return "12x6";
  return "8x5";
}

/** A large clock bottom left, today and the jobs at the right. */
export function defaultLayout(grid = gridForScreen()): HomeLayout {
  const at = (widget: Kind, size: Size, x: number, y: number): Item => ({ id: widget, widget, size, x, y });
  const items = grid === "4x6" ? [at("today", "s", 0, 2), at("jobs", "s", 2, 2), at("clock", "m", 0, 4)]
    : grid === "12x6" ? [at("clock", "xl", 0, 2), at("today", "m", 8, 2), at("jobs", "m", 8, 4)]
    : [at("clock", "l", 0, 1), at("today", "s", 4, 1), at("jobs", "s", 6, 1)];
  return { grid, theme: "lava", items };
}

// ------------------------------------------------------------------------------------------- the hub

export type Saved = { layout: HomeLayout; saved: boolean; ready: boolean };

/** This screen's layout from the hub (asked once there is a key); the default for this screen until one is saved. */
export function useHomeLayout(): [Saved, (L: HomeLayout, saved?: boolean) => void] {
  const [st, setSt] = useState<Saved>(() => ({ layout: defaultLayout(), saved: false, ready: false }));
  useEffect(() => {
    let alive = true, timer = 0;
    const ask = async () => {
      if (!auth.token) { timer = window.setTimeout(ask, 500); return; }
      try {
        const r = await api("home");
        if (!alive) return;
        if (r.grids) meta.grids = r.grids;
        if (r.sizes) meta.sizes = r.sizes;
        if (r.themes) meta.themes = r.themes;
        setSt(r.layout ? { layout: r.layout, saved: true, ready: true } : (s) => ({ ...s, ready: true }));
      } catch { if (alive) timer = window.setTimeout(ask, 3000); }
    };
    void ask();
    return () => { alive = false; clearTimeout(timer); };
  }, []);
  // nothing saved yet: the default follows the screen (a phone turned, a window resized)
  useEffect(() => {
    if (st.saved) return;
    const f = () => setSt((s) => (s.saved || s.layout.grid === gridForScreen() ? s : { ...s, layout: { ...defaultLayout(), theme: s.layout.theme } }));
    addEventListener("resize", f);
    return () => removeEventListener("resize", f);
  }, [st.saved]);
  return [st, (layout, saved = st.saved) => setSt({ layout, saved, ready: true })];
}

/** Saves a layout for this screen (everywhere: for every screen); the hub's answer: {ok, layout, errors}. */
export async function saveLayout(layout: HomeLayout, everywhere = false): Promise<{ ok: boolean; layout?: HomeLayout; errors?: string[] }> {
  try { return await api("home", { layout, everywhere }); } catch { return { ok: false, errors: ["not saved"] }; }
}
