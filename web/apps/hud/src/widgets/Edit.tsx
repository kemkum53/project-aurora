// Editing the home screen: the bar at the bottom (add a widget, the grid, the background, every screen, done) and
// the gallery with every widget there is, each with a live preview in the size under the pointer.
import { useState } from "react";

import { useToast } from "@ui/components";

import { Icon } from "../panels/icons";
import { devices } from "../store";
import { useTx } from "../tx";
import { NAMES } from "./Board";
import { dims, freePlace, meta, newId, reflow, sizesOf, tooFine, widgetPanels, type HomeLayout, type Item, type Kind, type Size } from "./grid";
import { firstCamera, Widget, WidgetCtx } from "./Widgets";

export const THEME_NAMES: Record<string, string> = { lava: "Lava lamp", aurora: "Northern lights", stars: "Night sky", mist: "Mist",
  dusk: "Dusk", plain: "Plain" };

export function EditBar({ layout, onChange, onGallery, onEverywhere, onDone }: {
  layout: HomeLayout; onChange: (L: HomeLayout) => void; onGallery: () => void; onEverywhere: () => void; onDone: () => void;
}) {
  const { t } = useTx();
  const toast = useToast();
  const regrid = (grid: string) => {
    if (grid === layout.grid) return;
    const { layout: next, dropped } = reflow(layout, grid);
    onChange(next);
    if (dropped.length) toast(dropped.length === 1 ? t("1 widget did not fit and was removed") : t("{n} widgets did not fit and were removed", { n: dropped.length }), true);
  };
  return (
    <div className="editbar" role="toolbar" aria-label={t("Edit home screen")}>
      <button type="button" className="eb add" onClick={onGallery}><Icon name="plus" />{t("Add widget")}</button>
      <div className="seg" role="group" aria-label={t("Grid")}>
        <Icon name="grid" />
        {Object.keys(meta.grids).map((g) => (
          <button type="button" key={g} className={g === layout.grid ? "on" : ""} aria-pressed={g === layout.grid}
            disabled={tooFine(g)} title={tooFine(g) ? t("Too fine for this screen") : undefined} onClick={() => regrid(g)}>{g.replace("x", "×")}</button>
        ))}
      </div>
      <div className="swatches" role="group" aria-label={t("Background theme")}>
        {meta.themes.map((th) => (
          <button type="button" key={th} className={`swatch th-${th}${th === layout.theme ? " on" : ""}`} aria-pressed={th === layout.theme}
            title={t(THEME_NAMES[th] || th)} aria-label={t(THEME_NAMES[th] || th)} onClick={() => onChange({ ...layout, theme: th })} />
        ))}
      </div>
      <button type="button" className="eb" onClick={onEverywhere}>{t("Apply to every screen")}</button>
      <button type="button" className="eb done" onClick={onDone}>{t("Done")}</button>
    </div>
  );
}

type Entry = { key: string; name: string; sender: string; base: Pick<Item, "widget" | "panel" | "camera"> };

/** Every widget there is: Aurora's own (a camera widget per camera) and the plugins' and devices' widget panels. */
function entries(t: (s: string) => string): Entry[] {
  const own: Entry[] = (["clock", "today", "jobs", "devices", "chat"] as Kind[]).map((w) => ({ key: w, name: t(NAMES[w]), sender: "Aurora", base: { widget: w } }));
  const cams = devices().filter((d) => d.kind === "camera");
  for (const c of cams) own.push({ key: "cam:" + c.id, name: `${t("Camera")} · ${c.name}`, sender: "Aurora", base: { widget: "camera", camera: c.name } });
  if (!cams.length) own.push({ key: "camera", name: t("Camera"), sender: "Aurora", base: { widget: "camera", camera: firstCamera() } });
  const plug: Entry[] = widgetPanels().map((p) => ({ key: p.key, name: p.title || p.id, sender: p.own ? "Aurora" : p.sender, base: { widget: "panel", panel: p.key } }));
  return [...own, ...plug];
}

export function Gallery({ layout, onChange, onClose }: { layout: HomeLayout; onChange: (L: HomeLayout) => void; onClose: () => void }) {
  const { t } = useTx();
  const toast = useToast();
  const add = (e: Entry, size: Size) => {
    const at = freePlace(layout.items, layout.grid, size);
    if (!at) { toast(t("No free place for this size"), true); return; }
    onChange({ ...layout, items: [...layout.items, { id: newId(), size, ...at, ...e.base } as Item] });
    onClose();
  };
  return (
    <div className="gallery-wrap" onClick={onClose}>
      <section className="gallery" role="dialog" aria-label={t("Add widget")} onClick={(e) => e.stopPropagation()}>
        <header><b>{t("Add widget")}</b><small>{t("Pick a size: it goes to the first free place.")}</small>
          <button type="button" className="sclose" aria-label={t("Close")} onClick={onClose}><Icon name="close" /></button></header>
        <div className="gitems">
          <WidgetCtx.Provider value={{ openSheet: () => {}, inert: true }}>
            {entries(t).map((e) => <GalleryItem key={e.key} e={e} grid={layout.grid} add={add} />)}
          </WidgetCtx.Provider>
        </div>
      </section>
    </div>
  );
}

function GalleryItem({ e, grid, add }: { e: Entry; grid: string; add: (e: Entry, s: Size) => void }) {
  const { t } = useTx();
  const sizes = sizesOf(e.base, grid);
  const [shown, setShown] = useState<Size>(sizes[0] || "m");
  if (!sizes.length) return null;
  const [w, h] = dims(shown);
  const it = { id: "preview", size: shown, x: 0, y: 0, ...e.base } as Item;
  return (
    <div className="gitem">
      <div className="gtop"><b>{e.name}</b><small>{e.sender}</small></div>
      <div className="gprev" style={{ "--w": w, "--h": h, "--mh": Math.max(...sizes.map((s) => dims(s)[1])) } as React.CSSProperties} aria-hidden="true">
        <div className={`wtile sz-${shown}`}><div className="wiggle"><Widget it={it} size={shown} /></div></div>
      </div>
      <div className="gsizes">
        {sizes.map((s) => (
          <button type="button" key={s} className={s === shown ? "on" : ""} onMouseEnter={() => setShown(s)} onFocus={() => setShown(s)}
            onClick={() => add(e, s)} aria-label={t("Add in size {s}", { s: s.toUpperCase() })}>
            <b>{s.toUpperCase()}</b><small>{dims(s).join("×")}</small></button>
        ))}
      </div>
    </div>
  );
}
