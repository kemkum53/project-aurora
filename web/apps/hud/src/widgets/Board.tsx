// The home screen's grid: the widgets in their cells, and editing them like a phone's home screen. A long press
// (600 ms) on a widget or on empty space starts editing; then a widget is dragged to move it (a ghost shows where it
// lands, red where it cannot), its corner handle drags it to the nearest size it has, (−) removes it and the size
// button cycles its sizes. Pointer events with capture, so touch, mouse and pen work the same; the arrow keys move
// the focused widget, + and - change its size, Delete removes it. Its content button (top right) picks the parts it
// shows on this screen (parts.ts).
import { useEffect, useRef, useState } from "react";

import { useToast } from "@ui/components";

import { pinPanel } from "../panels/board";
import { Icon } from "../panels/icons";
import { PanelView } from "../panels/Panel";
import { openOnStage, setTileSize } from "../stage/state";
import { scale } from "../scale";
import { useTx } from "../tx";
import { cells, dims, fits, freePlace, sizesOf, TEMP_SIZES, type HomeLayout, type Item, type Size, type Temp } from "./grid";
import { partsOf } from "./parts";
import { Widget, WidgetCtx } from "./Widgets";

type Drag = {
  id: string; mode: "move" | "resize"; pid: number; sx: number; sy: number; dx: number; dy: number;
  x: number; y: number; size: Size; ok: boolean;
};
const LONG_MS = 600;
const SLOP = 10;

export function Board({ layout, editing, onChange, onEdit, openSheet, temps = [] }: {
  layout: HomeLayout; editing: boolean; onChange: (L: HomeLayout) => void; onEdit: () => void;
  openSheet: (tab?: string) => void; temps?: Temp[];
}) {
  const { t } = useTx();
  const toast = useToast();
  const grid = useRef<HTMLDivElement>(null);
  const [drag, setDrag] = useState<Drag | null>(null);
  const [menu, setMenu] = useState<string | null>(null);      // the widget whose content menu is open
  const press = useRef<{ timer: number; x: number; y: number; pid: number; id: string | null } | null>(null);
  const [cols, rows] = cells(layout.grid);
  const items = layout.items;

  // the cell size: the grid fills the area, but a cell stays between 0.62 and 1.15 times as tall as it is wide
  // (a short wide screen gets a narrower grid in the middle; a tall phone scrolls when a cell would get too low)
  const wrap = useRef<HTMLDivElement>(null);
  const [cell, setCell] = useState<[number, number] | null>(null);
  useEffect(() => {
    const el = wrap.current;
    if (!el) return;
    const fit = () => {
      const cs = getComputedStyle(el);
      // while editing, room at the foot for the controls that stand out of the lowest tiles (size, resize) and the
      // edit bar: they were cut off at the area's edge or lay under the bar (2026-11-26)
      const bar = editing ? document.querySelector<HTMLElement>(".editbar") : null;
      const foot = editing ? 14 + (bar ? Math.max(0, el.getBoundingClientRect().bottom - bar.getBoundingClientRect().top + 8) : 0) : 0;
      const w = el.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight), h = el.clientHeight - parseFloat(cs.paddingTop) - foot;
      if (!w || !h) return;
      const g = cols >= 12 ? 16 : cols <= 4 ? 10 : 14;
      // the phone view's tall grid (grid.ts phoneView) has cells as tall as a 4x6 grid's; it scrolls
      const fitRows = cols === 4 ? Math.min(rows, 6) : rows;
      let cw = (w - g * (cols - 1)) / cols, ch = (h - g * (fitRows - 1)) / fitRows;
      if (ch > cw * 1.15) ch = cw * 1.15;
      if (ch < cw * 0.62) cw = ch / 0.62;
      // a low cell scrolls (readable widgets), except while editing: then the whole grid is in view with its controls
      if (!editing || cols === 4) ch = Math.max(ch, Math.min(cw, 84));
      setCell([Math.floor(cw), Math.floor(ch)]);
    };
    fit();
    const raf = requestAnimationFrame(fit);         // the edit bar is laid out after this
    const ro = new ResizeObserver(fit);
    ro.observe(el);
    return () => { cancelAnimationFrame(raf); ro.disconnect(); };
  }, [cols, rows, editing]);

  // a long press ends in a click on what was under the finger: that one click is swallowed
  const swallow = useRef(false);
  useEffect(() => {
    const f = (e: MouseEvent) => { if (swallow.current) { swallow.current = false; e.stopPropagation(); e.preventDefault(); } };
    addEventListener("click", f, true);
    return () => removeEventListener("click", f, true);
  }, []);
  useEffect(() => () => { if (press.current) clearTimeout(press.current.timer); }, []);

  /** The grid's cell pitch in screen pixels (the page may be zoomed, scale.ts). */
  const pitch = () => {
    const el = grid.current!, r = el.getBoundingClientRect(), cs = getComputedStyle(el);
    const z = r.width / (el.offsetWidth || r.width || 1);
    const gx = (parseFloat(cs.columnGap) || 0) * z, gy = (parseFloat(cs.rowGap) || 0) * z;
    return { r, px: (r.width + gx) / cols, py: (r.height + gy) / rows };
  };
  const set = (id: string, change: Partial<Item>) => onChange({ ...layout, items: items.map((it) => (it.id === id ? { ...it, ...change } : it)) });
  const remove = (id: string) => onChange({ ...layout, items: items.filter((it) => it.id !== id) });

  /** The next (or previous) size this widget has that fits where it is; else a free place for it. */
  const cycle = (it: Item, step = 1) => {
    const all = sizesOf(it, layout.grid);
    if (all.length < 2) { toast(t("This widget has one size"), false); return; }
    const i = all.indexOf(it.size);
    const order = step > 0 ? [...all.slice(i + 1), ...all.slice(0, Math.max(0, i))] : all.slice(0, Math.max(0, i)).reverse();
    if (!order.length) return;
    for (const size of order) if (fits(items, layout.grid, { ...it, size }, it.id)) return set(it.id, { size });
    if (step > 0) for (const size of order) {
      const at = freePlace(items, layout.grid, size, it.id);
      if (at) return set(it.id, { size, ...at });
    }
    toast(t("No room for another size"), true);
  };

  const down = (e: React.PointerEvent<HTMLDivElement>) => {
    if (e.pointerType === "mouse" && e.button !== 0) return;
    const target = e.target as Element;
    // the kept panels below the grid (a phone) are not part of it
    if (target.closest(".wtemp")) return;
    const tile = target.closest("[data-wid]") as HTMLElement | null;
    const act = (target.closest("[data-act]") as HTMLElement | null)?.dataset.act;
    const id = tile?.dataset.wid || null;
    if (!editing) {
      // a long press starts editing (and, with a mouse or a pen, goes on as a drag of the widget under it)
      if (press.current) clearTimeout(press.current.timer);
      const pid = e.pointerId, x = e.clientX, y = e.clientY;
      press.current = {
        pid, x, y, id, timer: window.setTimeout(() => {
          press.current = null;
          swallow.current = true;
          setTimeout(() => { swallow.current = false; }, 800);
          try { navigator.vibrate?.(12); } catch { /* no vibration here */ }
          onEdit();
          const it = items.find((w) => w.id === id);
          if (it && e.pointerType !== "touch" && wrap.current) {
            try { wrap.current.setPointerCapture(pid); } catch { /* the pointer is gone */ }
            setDrag({ id: it.id, mode: "move", pid, sx: x, sy: y, dx: 0, dy: 0, x: it.x, y: it.y, size: it.size, ok: true });
          }
        }, LONG_MS),
      };
      return;
    }
    if (!id || act === "remove" || act === "size" || act === "parts") return;
    const it = items.find((w) => w.id === id);
    if (!it) return;
    e.preventDefault();
    e.currentTarget.setPointerCapture(e.pointerId);
    (tile as HTMLElement).focus({ preventScroll: true });
    setDrag({ id, mode: act === "resize" ? "resize" : "move", pid: e.pointerId, sx: e.clientX, sy: e.clientY, dx: 0, dy: 0,
      x: it.x, y: it.y, size: it.size, ok: true });
  };

  const move = (e: React.PointerEvent<HTMLDivElement>) => {
    const p = press.current;
    if (p && p.pid === e.pointerId && Math.hypot(e.clientX - p.x, e.clientY - p.y) > SLOP) { clearTimeout(p.timer); press.current = null; }
    if (!drag || drag.pid !== e.pointerId || !grid.current) return;
    const it = items.find((w) => w.id === drag.id);
    if (!it) return;
    const { r, px, py } = pitch();
    const dx = e.clientX - drag.sx, dy = e.clientY - drag.sy;
    if (drag.mode === "move") {
      const x = it.x + Math.round(dx / px), y = it.y + Math.round(dy / py);
      setDrag({ ...drag, dx, dy, x, y, ok: fits(items, layout.grid, { size: it.size, x, y }, it.id) });
    } else {
      // the size nearest to where the corner is now, among this widget's sizes
      const w = (e.clientX - r.left) / px - it.x, h = (e.clientY - r.top) / py - it.y;
      let best = it.size, bd = Infinity;
      for (const s of sizesOf(it, layout.grid)) {
        const [sw, sh] = dims(s), d = (w - sw) ** 2 + (h - sh) ** 2;
        if (d < bd) { bd = d; best = s; }
      }
      setDrag({ ...drag, dx, dy, size: best, ok: fits(items, layout.grid, { size: best, x: it.x, y: it.y }, it.id) });
    }
  };

  const up = (e: React.PointerEvent<HTMLDivElement>) => {
    const p = press.current;
    if (p && p.pid === e.pointerId) { clearTimeout(p.timer); press.current = null; }
    if (!drag || drag.pid !== e.pointerId) return;
    const it = items.find((w) => w.id === drag.id);
    setDrag(null);
    if (!it || e.type === "pointercancel" || !drag.ok) return;
    if (drag.mode === "move" && (drag.x !== it.x || drag.y !== it.y)) set(it.id, { x: drag.x, y: drag.y });
    if (drag.mode === "resize" && drag.size !== it.size) set(it.id, { size: drag.size });
  };

  const key = (e: React.KeyboardEvent, it: Item) => {
    if (!editing) return;
    const step: Record<string, [number, number]> = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };
    if (step[e.key]) {
      e.preventDefault();
      const [sx, sy] = step[e.key], x = it.x + sx, y = it.y + sy;
      if (fits(items, layout.grid, { size: it.size, x, y }, it.id)) set(it.id, { x, y });
    } else if (e.key === "+" || e.key === "=") { e.preventDefault(); cycle(it, 1); }
    else if (e.key === "-") { e.preventDefault(); cycle(it, -1); }
    else if (e.key === "Delete" || e.key === "Backspace") { e.preventDefault(); remove(it.id); }
  };

  const z = scale.z || 1;
  const ghost = drag && (drag.mode === "resize" || drag.dx || drag.dy) ? (() => {
    const [w, h] = dims(drag.size);
    const x = Math.max(0, Math.min(cols - w, drag.x)), y = Math.max(0, Math.min(rows - h, drag.y));
    return <div className={`ghost${drag.ok ? "" : " bad"}`} style={{ gridColumn: `${x + 1} / span ${w}`, gridRow: `${y + 1} / span ${h}` }} />;
  })() : null;

  return (
    <div ref={wrap} className={`board-wrap${editing ? " editing" : ""}`} onContextMenu={(e) => e.preventDefault()}
      onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={up}>
      <div ref={grid} className={`board g${cols}${drag ? " dragging" : ""}`} style={{ "--cols": cols, "--rows": rows, ...(cell ? { "--cw": cell[0] + "px", "--ch": cell[1] + "px" } : {}) } as React.CSSProperties}
>
        {editing ? Array.from({ length: cols * rows }, (_, i) =>
          <span key={"c" + i} className="cell" style={{ gridColumn: (i % cols) + 1, gridRow: Math.floor(i / cols) + 1 }} />) : null}
        {ghost}
        {/* kept panels in free places for now: not part of the layout, not moved */}
        {temps.map((tp) => {
          const [w, h] = dims(tp.size);
          const ok = TEMP_SIZES.filter((s) => dims(s)[0] <= cols), next = ok[(ok.indexOf(tp.size) + 1) % ok.length];
          return (
            <div key={"t" + tp.p.key} className={`wtile wtemp sz-${tp.size}${tp.p.pinned ? " pinned" : ""}`}
              style={{ gridColumn: `${tp.x + 1} / span ${w}`, gridRow: `${tp.y + 1} / span ${h}` }}
              onClick={(e) => {
                // a tap opens it big on the stage (not a tap on its own buttons and switches)
                if (editing || (e.target as Element).closest("button, a, input, [role=switch]")) return;
                openOnStage(tp.p.key);
              }}>
              <PanelView p={tp.p} className={`wcard fillv sz-${tp.size}`} />
              {editing && !tp.p.pinned ? <span className="tempmark">{t("Temporary")}</span> : null}
              {editing && tp.p.pinned ? (
                <>
                  <button type="button" className="wact wrm" aria-label={t("Unpin")} title={t("Unpin")}
                    onClick={() => void pinPanel(tp.p.key, false)}><Icon name="minus" /></button>
                  <button type="button" className="wact wsz" title={t("Size")}
                    onClick={() => setTileSize(tp.p.key, next)}>{tp.size.toUpperCase()}</button>
                </>
              ) : null}
            </div>
          );
        })}
        <WidgetCtx.Provider value={{ openSheet, inert: editing }}>
          {items.map((it, i) => {
            const d = drag && drag.id === it.id ? drag : null;
            const size = d && d.mode === "resize" && d.ok ? d.size : it.size;
            const [w, h] = dims(size);
            const style: React.CSSProperties = { gridColumn: `${it.x + 1} / span ${w}`, gridRow: `${it.y + 1} / span ${h}`,
              ["--i" as string]: i % 4 };
            if (d && d.mode === "move") style.transform = `translate(${d.dx / z}px, ${d.dy / z}px) scale(1.03)`;
            const many = sizesOf(it, layout.grid).length > 1;
            const hasParts = editing && partsOf(it).parts.length > 0;
            return (
              <div key={it.id} data-wid={it.id} className={`wtile sz-${size}${d ? " held" : ""}`} style={style}
                tabIndex={editing ? 0 : -1} onKeyDown={(e) => key(e, it)}
                aria-label={editing ? t("{x} widget, arrows move it, + and - change its size", { x: t(NAMES[it.widget] || it.widget) }) : undefined}>
                <div className="wiggle"><Widget it={it} size={size} /></div>
                {editing ? (
                  <>
                    <span className="wcover" />
                    <button type="button" data-act="remove" className="wact wrm" aria-label={t("Remove")} title={t("Remove")}
                      onClick={() => remove(it.id)}><Icon name="minus" /></button>
                    {many ? <button type="button" data-act="size" className="wact wsz" title={t("Size")}
                      onClick={() => cycle(it)}>{size.toUpperCase()}</button> : null}
                    {hasParts ? <button type="button" data-act="parts" className="wact wpart" aria-label={t("Content")} title={t("Content")}
                      onClick={() => setMenu(it.id)}><Icon name="edit" /></button> : null}
                    {many ? <span data-act="resize" className="whandle" title={t("Drag to change the size")}><Icon name="resize" /></span> : null}
                  </>
                ) : null}
              </div>
            );
          })}
        </WidgetCtx.Provider>
      </div>
      {editing ? <div className="espace" aria-hidden="true" /> : null}
      {editing && menu && items.some((w) => w.id === menu) ? (
        <PartsMenu it={items.find((w) => w.id === menu)!} onClose={() => setMenu(null)}
          onHide={(hide) => set(menu, { hide: hide.length ? hide : undefined })} />
      ) : null}
    </div>
  );
}

/** A widget's content menu: a switch per part it has; what is off is hidden on this screen. */
function PartsMenu({ it, onHide, onClose }: { it: Item; onHide: (hide: string[]) => void; onClose: () => void }) {
  const { t } = useTx();
  const { parts, own } = partsOf(it);
  const hide = it.hide || [];
  useEffect(() => {
    // Escape closes the menu only (not editing too)
    const f = (e: KeyboardEvent) => { if (e.key === "Escape") { e.stopImmediatePropagation(); onClose(); } };
    addEventListener("keydown", f, true);
    return () => removeEventListener("keydown", f, true);
  }, [onClose]);
  return (
    <div className="parts-wrap" onPointerDown={(e) => e.stopPropagation()} onClick={onClose}>
      <section className="partsbox" role="dialog" aria-label={t("Content")} onClick={(e) => e.stopPropagation()}>
        <header><b>{t("Content")}</b><small>{t("What this widget shows on this screen")}</small>
          <button type="button" className="sclose" aria-label={t("Close")} onClick={onClose}><Icon name="close" /></button></header>
        <div className="prows">
          {parts.map((x) => {
            const on = !hide.includes(x.id);
            return (
              <button type="button" key={x.id} role="switch" aria-checked={on} className={`prow${on ? " on" : ""}`}
                onClick={() => onHide(on ? [...hide, x.id] : hide.filter((h) => h !== x.id))}>
                <span>{own || x.tx ? t(x.label) : x.label}</span><i className="sw" /></button>
            );
          })}
        </div>
        {hide.length ? <button type="button" className="eb" onClick={() => onHide([])}>{t("Show all")}</button> : null}
      </section>
    </div>
  );
}

export const NAMES: Record<string, string> = { clock: "Clock", today: "Today", jobs: "Jobs", devices: "Devices", camera: "Camera",
  chat: "Chat", panel: "Widget" };
