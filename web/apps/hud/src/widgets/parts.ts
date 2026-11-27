// What is in a widget, part by part, so the user can hide some of it on a screen (the content menu while editing the
// home screen; Item.hide keeps the hidden ids). Aurora's own widgets name their parts here; a plugin's widget lists
// its own (panels.py "parts"), else each of its blocks is a part and each tile of a tiles block is one.
import type { Block, Panel } from "../api";
import { panelFor, type Item } from "./grid";

// tx: the label is Aurora's words (translated), not the sender's
export type Part = { id: string; label: string; block?: number; item?: number; tx?: boolean };

const OWN: Record<string, Part[]> = {
  clock: [{ id: "date", label: "Date" }, { id: "facts", label: "What is going on (large sizes)" }],
  today: [{ id: "waits", label: "Things waiting for you" }, { id: "plans", label: "Schedules" }],
  jobs: [{ id: "done", label: "Finished jobs" }, { id: "steps", label: "Steps (large size)" }],
  devices: [{ id: "off", label: "Devices that are off" }, { id: "mic", label: "Microphone buttons" }],
  chat: [{ id: "you", label: "Your words" }],
};

const KIND: Record<string, string> = { chart: "Chart", image: "Picture", buttons: "Buttons", progress: "Progress", list: "List",
  table: "Table", timer: "Timer", video: "Camera", media: "Now playing", toggles: "Switches", agenda: "Agenda", track: "Steps",
  qr: "QR code", gauge: "Gauge", stat: "Number", status: "Status", message: "Message" };

/** Each part of a panel widget: its own list, else its blocks (a tiles block: each tile). Labels of Aurora's own
 *  are translated by the caller (t). */
export function panelParts(p: Panel): Part[] {
  if (p.parts?.length) return p.parts.map((x) => ({ ...x }));
  const out: Part[] = [];
  p.blocks.forEach((b: Block, i) => {
    if (b[0] === "tiles") b[1].items.forEach((x, j) => out.push({ id: `${i}.${j}`, label: x.label || x.value, block: i, item: j }));
    else if (b[0] === "text") out.push({ id: `${i}`, label: b[1].value.slice(0, 32) || "Text", block: i, tx: !b[1].value });
    else out.push({ id: `${i}`, label: KIND[b[0]] || b[0], block: i, tx: true });
  });
  return out;
}

/** The parts of a placed widget (none: it has nothing to hide, a camera). own: the label is Aurora's, to translate. */
export function partsOf(it: Item): { parts: Part[]; own: boolean } {
  if (it.widget === "panel") {
    const p = panelFor(it);
    return { parts: p ? panelParts(p) : [], own: false };
  }
  return { parts: OWN[it.widget] || [], own: true };
}

export const shown = (it: Item, id: string) => !(it.hide || []).includes(id);

/** A panel widget's blocks for this size without the hidden parts, and the tiles hidden in the blocks it keeps. */
export function visible(p: Panel, it: Item, only?: number[]): { only: number[]; skip: Record<number, number[]> } {
  const idx = only || p.blocks.map((_, i) => i);
  const hide = new Set(it.hide || []);
  const gone = new Set<number>(), skip: Record<number, number[]> = {};
  for (const x of panelParts(p)) {
    if (!hide.has(x.id) || x.block === undefined) continue;
    if (x.item === undefined) gone.add(x.block);
    else (skip[x.block] ||= []).push(x.item);
  }
  return { only: idx.filter((i) => !gone.has(i)), skip };
}
