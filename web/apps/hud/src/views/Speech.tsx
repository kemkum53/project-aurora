// VOICE: what speech recognition heard, checked by the user (kept to measure new models).
import { useCallback, useEffect, useRef, useState } from "react";

import { locale } from "@ui/i18n";

import { api, auth } from "../api";
import { Frame, satLabel, useLiveWhen } from "../common";
import { useTx } from "../tx";

type Item = { id: string; at: number; device?: string; heard: string; truth?: string; checked?: boolean; secs: number; ms?: number | null; engine?: string };
type Stats = { total?: number; checked?: number; right?: number; wer?: number | null };

function norm(t?: string) { return String(t || "").toLowerCase().replace(/[^\p{L}\p{N}\s%']/gu, " ").split(/\s+/).filter(Boolean).join(" "); }

let audio: HTMLAudioElement | null = null;
async function play(id: string) {
  try {
    const r = await fetch("/api/hub/speech/wav?id=" + encodeURIComponent(id), { headers: { "Authorization": "Bearer " + auth.token } });
    if (!r.ok) return;
    if (audio) { audio.pause(); URL.revokeObjectURL(audio.src); }
    audio = new Audio(URL.createObjectURL(await r.blob()));
    void audio.play();
  } catch { /* nothing to play */ }
}

export default function Speech({ active }: { active: boolean }) {
  const { t } = useTx();
  useLiveWhen(active);
  const [only, setOnly] = useState("unchecked");
  const [items, setItems] = useState<Item[] | null>(null);
  const [stats, setStats] = useState<Stats>({});
  const latest = useRef<Item[]>([]);
  const onlyRef = useRef(only); onlyRef.current = only;
  const box = useRef<HTMLDivElement>(null);
  const load = useCallback(async () => {
    if (!auth.token) return;
    let r: { items?: Item[]; stats?: Stats };
    try { r = await api("speech?limit=200" + (onlyRef.current ? "&only=" + onlyRef.current : "")); } catch { return; }
    latest.current = r.items || [];
    setStats(r.stats || {});
    // a correction being typed is not wiped by the reload
    if (document.activeElement && document.activeElement.classList.contains("truth")) return;
    setItems(latest.current);
  }, []);
  useEffect(() => {
    if (!active) return;
    void load();
    const id = setInterval(load, 10000);
    return () => clearInterval(id);
  }, [active, only, load]);
  const act = async (m: Item, a: string, row: HTMLElement) => {
    if (a === "play") return play(m.id);
    try {
      if (a === "right") await api("speech/label", { id: m.id, truth: m.heard });
      else if (a === "save") await api("speech/label", { id: m.id, truth: (row.querySelector(".truth") as HTMLInputElement).value });
      else if (a === "none") await api("speech/label", { id: m.id, truth: "" });
      else if (a === "undo") await api("speech/label", { id: m.id, checked: false });
      else if (a === "del") { if (!confirm(t("Delete this recording?"))) return; await api("speech/remove", { id: m.id }); }
    } catch { /* the reload shows it */ }
    (document.activeElement as HTMLElement | null)?.blur();
    void load();
  };
  const st = stats;
  const n = latest.current.length;
  const statLine = `${t("{n} recordings", { n: st.total || 0 })} · ${t("{n} checked", { n: st.checked || 0 })}`
    + (st.checked ? ` · ${t("{n} exactly right", { n: st.right })}` + (st.wer != null ? ` · ${t("word error {x}%", { x: (st.wer * 100).toFixed(1) })}` : "") : "");
  return (
    <div className={`view v-speech${active ? " on" : ""}`}>
      <div className="filters">
        {([["unchecked", "Unchecked"], ["checked", "Checked"], ["", "All"]] as const).map(([k, l]) =>
          <button key={k} className={only === k ? "on" : ""} onClick={() => setOnly(k)}>{t(l)}</button>)}
        <span className="stats">{statLine}</span>
      </div>
      <Frame title={<>{t("Recognised commands")} <small>{n ? t("{n} recordings", { n }) : ""}</small></>}>
        <div className="speechhelp">{t("Listen; if that is exactly what was said, RIGHT, otherwise type the right text and SAVE. If there is no speech (noise, TV), NO SPEECH. Checked ones are kept to measure new models.")}</div>
        <div className="scroll" ref={box}>
          {items === null ? null : items.length ? items.map((m) => {
            const d = new Date(m.at * 1000);
            const verdict = !m.checked ? null : m.truth === "" ? <span className="ok">{t("No speech")}</span>
              : norm(m.truth) === norm(m.heard) ? <span className="ok">{t("Right")}</span> : <><span className="bad">{t("Corrected:")}</span> {m.truth}</>;
            return (
              <div className="hrow srow" key={m.id} onClick={(e) => {
                const b = (e.target as HTMLElement).closest("button[data-a]") as HTMLElement | null;
                if (b) void act(m, b.dataset.a!, e.currentTarget);
              }}>
                <div className="when"><b>{d.toLocaleTimeString(locale(), { hour: "2-digit", minute: "2-digit" })}</b>
                  {d.toLocaleDateString(locale(), { day: "numeric", month: "short" })} · {satLabel(m.device)}<br />
                  {t("{n} s audio", { n: m.secs })}{m.ms != null ? ` · ${t("{n} ms", { n: m.ms })}` : ""}</div>
                <div style={{ minWidth: 0 }}>
                  <div className="u">{m.heard ? m.heard : <span style={{ color: "var(--dim)" }}>{t("(empty)")}</span>}</div>
                  <div className="a" style={{ fontSize: 11, color: "var(--dim)" }}>{m.engine || ""}{verdict ? <> · {verdict}</> : null}</div>
                  {m.checked ? null : <input type="text" className="truth" defaultValue={m.heard} spellCheck={false}
                    onKeyDown={(e) => { if (e.key === "Enter") { const row = e.currentTarget.closest(".srow") as HTMLElement; void act(m, "save", row); } }} />}
                  <div className="acts"><button className="mini" data-a="play">{t("Listen")}</button>
                    {m.checked ? <button className="mini" data-a="undo">{t("Undo")}</button> : <>
                      <button className="mini" data-a="right">{t("Right")}</button><button className="mini" data-a="save">{t("Save")}</button>
                      <button className="mini" data-a="none">{t("No speech")}</button></>}
                    <button className="mini" data-a="del">{t("Delete")}</button></div>
                </div>
              </div>
            );
          }) : <div className="empty">{t("No recordings")}</div>}
        </div>
      </Frame>
    </div>
  );
}
