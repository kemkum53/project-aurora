// The sheet's Chat, Devices and Activity tabs (the old LIVE view's panels): the conversation, every device with its
// microphone switch, and the tools Aurora used.
import { useLayoutEffect, useRef, useState } from "react";

import { api, type Live as LiveT } from "../api";
import { Frame, satLabel, useLiveWhen } from "../common";
import { describe, fullReply, hm, ICON, MIC_OFF, MIC_ON, PHASE, Svg, taskNote } from "../labels";
import { devices, listening, live, satName, setListening, withMic } from "../store";
import { L, useTx } from "../tx";

/** "12 min" / "1 h 5 min" since t (the hub's clock). */
export function useMins() {
  const { t } = useTx();
  return (at: number) => {
    const m = Math.max(0, Math.round(((live.S?.now || Date.now() / 1000) - at) / 60));
    return m < 60 ? t("{n} min", { n: m }) : t("{h} h {m} min", { h: Math.floor(m / 60), m: m % 60 });
  };
}

export function Chat({ active }: { active: boolean }) {
  useLiveWhen(active);
  const S: LiveT | null = live.S;
  const { t } = useTx();
  const [open, setOpen] = useState<Set<string>>(() => new Set());
  const [cleared, setCleared] = useState<"" | "busy" | "done">("");
  const box = useRef<HTMLDivElement>(null);
  const atEnd = useRef(true), first = useRef(true);
  const conv = (S && (S.conversation || S.history)) || [];
  const sig = conv.map((x) => `${x.at}:${(x.assistant || "").length}`).join(",") + "|" + [...open].join(",");
  useLayoutEffect(() => {
    const el = box.current!;
    if (atEnd.current || first.current) el.scrollTop = el.scrollHeight;
    if (conv.length) first.current = false;
  }, [sig]);
  // the sheet keeps this mounted while closed (no height then): opening it shows the newest messages
  useLayoutEffect(() => {
    if (active && box.current) { box.current.scrollTop = box.current.scrollHeight; atEnd.current = true; }
  }, [active]);
  const toggle = (k: string) => setOpen((o) => { const n = new Set(o); if (n.has(k)) n.delete(k); else n.add(k); return n; });
  const forget = async () => {
    setCleared("busy");
    try { await api("forget", { sat: "ui" }); setCleared("done"); } catch { setCleared("busy"); }
    setTimeout(() => setCleared(""), 1500);
  };
  return (
    <Frame style={{ flex: 1, minHeight: 0 }} title={<>{t("Chat")}
      <button className="mini" title={t("Clears Aurora's short-term memory")} disabled={!!cleared} onClick={forget}>
        {cleared === "done" ? t("Cleared") : t("Clear")}</button></>}>
      <div className="log scroll" ref={box}
        onScroll={(e) => { const el = e.currentTarget; atEnd.current = el.scrollHeight - el.scrollTop - el.clientHeight < 120; }}>
        {conv.length ? conv.map((x) => {
          const note = taskNote(x.user), meta = `${hm(x.at)} · ${L(satName(x.sat))}`, reply = fullReply(x.assistant);
          const long = reply.length > 420, key = String(x.at);
          return (
            <div key={key} style={{ display: "contents" }}>
              {note !== null ? <div className="sys">✓ {note ? t("{x} finished", { x: note }) : t("Background task finished")}</div>
                : x.user ? <div className="b me">{x.user}<time>{meta}</time></div> : null}
              {reply ? <div className={`b ai${long ? " long" : ""}${open.has(key) ? " open" : ""}`} data-more={t("See all ›")}
                onClick={long ? () => toggle(key) : undefined}>{reply}{note !== null ? <time>{meta}</time> : null}</div> : null}
            </div>
          );
        }) : <div className="empty">{t("No conversation yet")}</div>}
      </div>
    </Frame>
  );
}

export function Devices({ active }: { active: boolean }) {
  useLiveWhen(active);
  const { t } = useTx();
  const devs = devices();
  const ids = withMic(), deaf = !ids.some(listening);
  return (
    <Frame style={{ flex: "none" }} title={<>{t("Devices")} <small>{live.S ? `${devs.filter((d) => d.online).length}/${devs.length}` : ""}</small>
      <button className={`mini${deaf ? " muted" : ""}`} onClick={() => void setListening(ids, deaf)}>{deaf ? t("Listen") : t("Mute")}</button></>}>
      <div>
        {devs.map((d) => {
          const ph = (live.S?.phases[d.id] || { phase: "idle" }).phase, hasMic = d.mic !== null && d.mic !== undefined;
          const on = listening(d.id), muted = hasMic && !on;
          let sub = !d.online ? t("offline") : d.desk ? t("at the desk") : d.idle_s != null ? t("idle {n} min", { n: Math.round(d.idle_s / 60) }) : t("online");
          if (d.online && muted) sub = t("listening off");
          if (d.place) sub = `${d.place} · ${sub}`;
          return (
            <div key={d.id} className={`dev${d.online ? "" : " off"}${ph !== "idle" ? " active" : ""}`}>
              <div className="dico"><Svg html={ICON[d.kind || ""] || ICON.satellite} /></div>
              <div style={{ minWidth: 0 }}><div className="n">{d.name}</div><div className="s">{sub}</div></div>
              <div className={`st ${ph}`}>{muted && ph === "idle" ? t("Muted") : d.online ? t(PHASE[ph]) : t("Off")}</div>
              {hasMic ? <button className={`mic${on ? "" : " muted"}`} aria-label={t("{name} listening", { name: d.name })}
                onClick={() => void setListening([d.id], !on)}><Svg html={on ? MIC_ON : MIC_OFF} /></button> : <span />}
            </div>
          );
        })}
      </div>
    </Frame>
  );
}

export function Activity({ active }: { active: boolean }) {
  useLiveWhen(active);
  const S = live.S;
  const { t } = useTx();
  const acts = (S?.activity || []).filter((a) => a.tool !== "_say").reverse();
  return (
    <Frame style={{ flex: 1, minHeight: 0 }} title={<>{t("Activity")} <small>{acts.length || ""}</small></>}>
      <div className="feed scroll">
        {acts.length ? acts.map((a, i) => {
          const [w, d] = describe(a);
          return (
            <div className="ev" key={`${a.at}-${i}`}><time>{hm(a.at)}</time>
              <div><div>{L(w)}<span className="src">{satLabel(a.sat)}</span></div>{d ? <div className="det">{L(d)}</div> : null}</div></div>
          );
        }) : <div className="empty">{t("Nothing yet")}</div>}
      </div>
    </Frame>
  );
}
