// The stage over the home screen: the words of a talk and the panel it brought, as large as the screen allows.
// It closes when the user says so: the Close button, Esc or C, a tap on the empty background, a swipe down.
// The notices at the top: popups nobody asked for (a doorbell, a parcel), small; a tap opens one on the stage.
import { useRef, type ReactNode } from "react";

import type { Panel } from "../api";
import { hidePanel, since, touchPanel } from "../panels/board";
import { Icon } from "../panels/icons";
import { BigCtx, hasVideo, PanelView, Video } from "../panels/Panel";
import { useTx } from "../tx";
import { isLocal, openOnStage } from "./state";

export function Stage({ words, panel, onClose, onPin }: {
  words: ReactNode | null; panel: Panel | null; onClose: () => void; onPin: (p: Panel) => void;
}) {
  const { t } = useTx();
  const swipe = useRef<{ id: number; x: number; y: number } | null>(null);
  // the empty background: the stage itself and the boxes around the words and the panel
  const empty = (el: EventTarget) => (el as Element).matches?.(".stg, .stwords, .stpanel");
  const pin = panel && !isLocal(panel.key) && panel.kind !== "widget" ? () => onPin(panel) : null;
  return (
    <div className={`stg${words ? "" : " nowords"}${panel ? "" : " nopanel"}${panel && hasVideo(panel) ? " video" : ""}`}
      onClick={(e) => { if (empty(e.target)) onClose(); }}
      onPointerDown={(e) => { if (e.pointerType === "touch") swipe.current = { id: e.pointerId, x: e.clientX, y: e.clientY }; }}
      onPointerUp={(e) => {
        const s = swipe.current;
        swipe.current = null;
        if (!s || s.id !== e.pointerId) return;
        const dx = e.clientX - s.x, dy = e.clientY - s.y;
        if (dy > 80 && Math.abs(dx) < dy * 0.7) onClose();
      }}
      onPointerCancel={() => { swipe.current = null; }}>
      <button type="button" className="stclose" onClick={onClose} title={t("Close (Esc)")}><Icon name="close" />{t("Close")}</button>
      {words ? <div className="stwords"><div className="words">{words}</div></div> : null}
      {panel ? (
        <div className="stpanel">
          <BigCtx.Provider value={true}>
            <PanelView key={panel.key} p={panel} className="onstage fillv" onPin={pin} onClose={onClose} />
          </BigCtx.Provider>
        </div>
      ) : null}
    </div>
  );
}

/** One line per popup: its icon (a small live picture for a camera), its title, its sender, the time it has left. */
export function Notices({ pops }: { pops: Panel[] }) {
  const { t } = useTx();
  if (!pops.length) return null;
  return (
    <div className="notices" role="status">
      {pops.slice(0, 2).map((p) => {
        const cam = p.blocks.find((b) => b[0] === "video");
        const text = p.blocks.map((b) => (b[0] === "status" ? b[1].text : b[0] === "text" ? b[1].value : b[0] === "message" ? b[1].text : ""))
          .find((x) => x) || "";
        const life = p.left_s != null && p.pop ? Math.max(0, Math.min(1, since(p.left_s) / p.pop)) : null;
        return (
          <div key={p.key} className={`notice${p.tone ? ` t-${p.tone}` : ""}`}>
            <button type="button" className="nmain" onClick={() => { void touchPanel(p.key); openOnStage(p.key); }}
              title={t("Open")}>
              <span className="nico">{cam && cam[0] === "video" ? <Video camera={cam[1].camera} /> : <Icon name={p.icon || "info"} />}</span>
              <span className="ntxt"><b>{p.title || text || p.sender}</b>
                <small>{p.own ? "Aurora" : p.sender}{p.title && text ? ` · ${text}` : ""}</small></span>
            </button>
            <button type="button" className="nx" aria-label={t("Close")} onClick={() => hidePanel(p.key)}><Icon name="close" /></button>
            {life != null ? <span className="life" style={{ width: `${life * 100}%` }} /> : null}
          </div>
        );
      })}
    </div>
  );
}
