// HISTORY: every request with its reply, the tools and fast paths it took, and on demand every step.
import { useCallback, useEffect, useRef, useState } from "react";

import { locale } from "@ui/i18n";

import { api, auth } from "../api";
import { Frame, satLabel, useLiveWhen } from "../common";
import { clean, describe, FAST } from "../labels";
import { devices } from "../store";
import { L, useTx } from "../tx";

type Entry = { at: number; sat?: string; user: string; reply: string; ms: number; tools?: { tool: string; args?: Record<string, unknown> }[];
  fast?: string[]; steps?: number };
type Step = { tool: string; args?: Record<string, unknown>; result?: string };
type Detail = { detail?: Step[] } | null | "loading";

// What the assistant did in one turn: every tool with its full input and result, and its own words between
// calls. Loaded on demand (the list itself stays light).
const fmtArgs = (a?: Record<string, unknown>) => Object.entries(a || {}).map(([k, v]) => `${k}: ${typeof v === "string" ? v : JSON.stringify(v)}`).join("\n");
function fmtRes(r?: string): string {
  try {
    const o = JSON.parse(r || "");
    if (o && typeof o === "object" && typeof o.text === "string" && Object.keys(o).length === 1) return o.text;
    return JSON.stringify(o, null, 2);
  } catch { return String(r || ""); }
}

function Det({ d }: { d: Detail }) {
  const { t } = useTx();
  if (d === "loading") return <div className="hdet"><div className="lbl">{t("Loading")}</div></div>;
  if (!d || !(d.detail || []).length) return <div className="hdet"><div className="lbl">{t("No details for this entry")}</div></div>;
  return (
    <div className="hdet">
      {d.detail!.map((s, i) => {
        if (s.tool === "_say") return <div className="hstep say" key={i}><div className="t">{i + 1}. {t("Thought")}</div><div className="x">{s.result}</div></div>;
        const [w] = describe(s);
        return (
          <div className="hstep" key={i}><div className="t">{i + 1}. {L(w)}<span>{s.tool}</span></div>
            {Object.keys(s.args || {}).length ? <><div className="lbl">{t("Input")}</div><pre>{fmtArgs(s.args)}</pre></> : null}
            {s.result ? <><div className="lbl">{t("Result")}</div><pre className="res">{fmtRes(s.result)}</pre></> : null}
          </div>
        );
      })}
    </div>
  );
}

export default function Hist({ active }: { active: boolean }) {
  const { t } = useTx();
  useLiveWhen(active);
  const [only, setOnly] = useState("");
  const [list, setList] = useState<Entry[] | null>(null);
  const [open, setOpen] = useState<Map<string, Detail>>(() => new Map());
  const onlyRef = useRef(only); onlyRef.current = only;
  const load = useCallback(async () => {
    if (!auth.token) return;
    try { setList(await api<Entry[]>("journal?limit=300" + (onlyRef.current ? "&only=" + onlyRef.current : ""))); } catch { /* next time */ }
  }, []);
  useEffect(() => {
    if (!active) return;
    void load();
    const id = setInterval(load, 5000);
    return () => clearInterval(id);
  }, [active, only, load]);
  const steps = async (at: string) => {
    if (open.has(at)) { setOpen((m) => { const n = new Map(m); n.delete(at); return n; }); return; }
    setOpen((m) => new Map(m).set(at, "loading"));
    let d: Detail = null;
    try { d = await api("journal_entry?at=" + encodeURIComponent(at)); } catch { d = null; }
    setOpen((m) => (m.has(at) ? new Map(m).set(at, d) : m));
  };
  // The history filters: every device, and the screens a request can come from.
  const ids = [...devices().map((d) => d.id), "phone", "ui", "schedule"];
  return (
    <div className={`view v-hist${active ? " on" : ""}`}>
      <div className="filters">
        <button className={only ? "" : "on"} onClick={() => setOnly("")}>{t("All")}</button>
        {ids.map((id) => <button key={id} className={only === id ? "on" : ""} onClick={() => setOnly(id)}>{satLabel(id)}</button>)}
      </div>
      <Frame title={<>{t("Log")} <small>{list && list.length ? t("{n} entries", { n: list.length }) : ""}</small></>}>
        <div className="scroll">
          {list === null ? null : list.length ? list.map((e) => {
            const d = new Date(e.at * 1000), key = String(e.at), isOpen = open.has(key);
            const tools = (e.tools || []).map((x, i) => { const [w, y] = describe(x); return <span className="chip" key={"t" + i}>{L(w)}{y ? " · " + String(y).slice(0, 40) : ""}</span>; });
            const fast = (e.fast || []).map((f, i) => <span className="chip fast" key={"f" + i}>{t("fast path · {x}", { x: L(FAST[f] || f) })}</span>);
            return (
              <div className="hrow" key={key}>
                <div className="when"><b>{d.toLocaleTimeString(locale(), { hour: "2-digit", minute: "2-digit", second: "2-digit" })}</b>
                  {d.toLocaleDateString(locale(), { day: "numeric", month: "short" })} · {satLabel(e.sat)}<br />{t("{n} s", { n: (e.ms / 1000).toFixed(1) })}</div>
                <div style={{ minWidth: 0 }}><div className="u">{e.user}</div><div className="a">{clean(e.reply)}</div>
                  {tools.length || fast.length ? <div className="chips">{fast}{tools}</div> : null}
                  {e.steps ? <><button className={`hdet-btn${isOpen ? " on" : ""}`} onClick={() => void steps(key)}>
                    {isOpen ? t("Hide steps") : t("Steps · {n}", { n: e.steps })}</button>{isOpen ? <Det d={open.get(key)!} /> : null}</> : null}
                </div>
              </div>
            );
          }) : <div className="empty">{t("No entries yet")}</div>}
        </div>
      </Frame>
    </div>
  );
}
