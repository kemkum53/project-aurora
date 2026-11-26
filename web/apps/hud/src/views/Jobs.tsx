// JOBS: every job in its own card (its steps as they come), the user's schedules, and the saved tasks (memory
// folder Tasks), each with its fast way when the main PC has one (⚡).
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";

import { Modal, NumberInput, Select, useToast } from "@ui/components";
import { locale } from "@ui/i18n";

import { api, type Agent, type Schedule, type When } from "../api";
import { Frame, Sure, useLiveWhen } from "../common";
import { AST, hms, KIND } from "../labels";
import { live } from "../store";
import { L, useTx } from "../tx";
import { useMins } from "./Live";

export default function Jobs({ active }: { active: boolean }) {
  useLiveWhen(active);
  return (
    <div className={`view v-jobs${active ? " on" : ""}`}>
      <JobGrid />
      <div className="stack">
        <Schedules />
        <Tasks active={active} />
      </div>
    </div>
  );
}

function JobGrid() {
  const { t } = useTx();
  const ags = live.S?.agents || [];
  const nrun = ags.filter((a) => a.state === "running").length;
  return (
    <Frame title={<>{t("Jobs")} <small>{ags.length ? `${t("{n} running", { n: nrun })} · ${t("{n} recent", { n: ags.length })}` : ""}</small></>}>
      <div className="scroll jobgrid">
        {ags.length ? ags.map((a) => <Job key={a.task} a={a} />) : <div className="empty">{t("No jobs yet")}</div>}
      </div>
    </Frame>
  );
}

/** One task: its head, and its steps, which stay at the bottom while they come (unless scrolled up). */
function Job({ a }: { a: Agent }) {
  const { t } = useTx();
  const mins = useMins();
  const box = useRef<HTMLDivElement>(null), atBottom = useRef(true);
  const evs = a.events || [];
  useLayoutEffect(() => { if (atBottom.current && box.current) box.current.scrollTop = box.current.scrollHeight; }, [evs.length]);
  const run = a.state === "running";
  return (
    <div className={`job${run ? " run" : ""}`}>
      <div className="aghead">
        <div className={`k${run ? " run" : ""}`}><span>{a.kind ? t(KIND[a.kind] || a.kind) : ""} · {t(AST[a.state] || a.state)} · {mins(a.started)}</span>
          {run ? <Sure label="Stop" className="mini muted jtools" onYes={() => api("agent_stop", { task: a.task })} /> : null}</div>
        <div className="g">{a.goal}</div>
        {a.summary && !run ? <div className="sum">{a.summary}</div> : null}
      </div>
      <div className="evs" ref={box} onScroll={(e) => { const el = e.currentTarget; atBottom.current = el.scrollHeight - el.scrollTop - el.clientHeight < 40; }}>
        {evs.length ? evs.map((e, i) => (
          <div key={i} className={`ev ag${e.label === "Note" ? " note" : ""}`}><time>{hms(e.at)}</time>
            <div><div>{L(e.label)}</div>{e.detail ? <div className="det">{e.detail}</div> : null}</div></div>
        )) : <div className="empty">{t("Starting")}</div>}
      </div>
    </div>
  );
}

// ------------------------------------------------------------------------------------------- schedules

const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
type Kind = "morning" | "daily" | "every" | "on_leave" | "on_arrive" | "at";
type Form = { title: string; do: string; kind: Kind; time: string; days: number[]; every: number; from: string; to: string };

function toForm(i: Partial<Schedule>): Form {
  const w: When = i.when || {};
  const kind: Kind = w.morning ? "morning" : w.daily ? "daily" : w.every_min ? "every" : w.on ? (("on_" + w.on) as Kind) : w.at ? "at" : "morning";
  return { title: i.title || "", do: i.do || "", kind, time: w.morning || w.daily || "08:00", days: w.days || [0, 1, 2, 3, 4, 5, 6],
    every: w.every_min || 60, from: w.from || "09:00", to: w.to || "23:00" };
}
function fromForm(f: Form, old?: Schedule) {
  const tm = f.time || "08:00";
  const when = f.kind === "morning" ? { morning: tm } : f.kind === "daily" ? { daily: tm, days: [...f.days].sort() }
    : f.kind === "every" ? { every_min: +f.every || 60, from: f.from || "09:00", to: f.to || "23:00" }
    : f.kind === "at" ? old?.when : { on: f.kind.slice(3) };
  return { title: f.title.trim(), do: f.do.trim(), when };
}

function SchForm({ init, onCancel, onSave }: { init: Partial<Schedule>; onCancel: () => void; onSave: (f: Form) => Promise<void> }) {
  const { t } = useTx();
  const [f, setF] = useState<Form>(() => toForm(init));
  const set = (p: Partial<Form>) => setF((x) => ({ ...x, ...p }));
  const kinds: [string, string][] = [["morning", t("Every morning, the first time you see me after this time")], ["daily", t("Every day at this time")],
    ["every", t("At intervals")], ["on_leave", t("On leaving home")], ["on_arrive", t("On arriving home")]];
  if (f.kind === "at") kinds.push(["at", t("Once (cannot be changed)")]);
  return (
    <div className="schform">
      <input type="text" placeholder={t("Name")} value={f.title} onChange={(e) => set({ title: e.target.value })} />
      <textarea placeholder={t("What to do (write it as you would tell the assistant)")} value={f.do} onChange={(e) => set({ do: e.target.value })} />
      <Select value={f.kind} options={kinds} onChange={(k) => set({ kind: k as Kind })} />
      {f.kind === "morning" || f.kind === "daily" ? <input type="time" value={f.time} onChange={(e) => set({ time: e.target.value })} /> : null}
      {f.kind === "daily" ? (
        <div className="days">{DAYS.map((d, n) => (
          <label key={d}><input type="checkbox" checked={f.days.includes(n)}
            onChange={(e) => set({ days: e.target.checked ? [...f.days, n] : f.days.filter((x) => x !== n) })} /> {t(d)}</label>
        ))}</div>
      ) : null}
      {f.kind === "every" ? (
        <div className="days">
          <label>{t("Every")} <NumberInput value={f.every} min={5} step={5} integer onChange={(n) => set({ every: n })} /> {t("min")},</label>
          <label><input type="time" value={f.from} onChange={(e) => set({ from: e.target.value })} /> -</label>
          <label><input type="time" value={f.to} onChange={(e) => set({ to: e.target.value })} /></label>
        </div>
      ) : null}
      <div className="acts"><button className="mini" onClick={onCancel}>{t("Cancel")}</button>
        <button className="mini" onClick={() => void onSave(f)}>{t("Save")}</button></div>
    </div>
  );
}

// The user's own schedules: every field can be changed here, nothing is the system's (2026-11-18).
function Schedules() {
  const { t } = useTx();
  const toast = useToast();
  const items = live.S?.schedules || [];
  const [edit, setEdit] = useState<string | null>(null);        // the schedule being edited ("new" for a new one)
  const [fresh, setFresh] = useState<Partial<Schedule>>({});
  const [templates, setTemplates] = useState<Partial<Schedule>[] | null>(null);
  const [picking, setPicking] = useState(false);
  const whenText = (w: When) => {
    if (w.on) return w.on === "leave" ? t("On leaving home") : t("On arriving home");
    if (w.morning) return t("Every morning, first sight after {t}", { t: w.morning });
    if (w.daily) return `${w.days && w.days.length < 7 ? w.days.map((d) => t(DAYS[d])).join(" ") : t("Every day")} ${w.daily}`;
    if (w.every_min) return `${t("Every {n} min", { n: w.every_min })} · ${w.from}-${w.to}`;
    if (w.at) return t("Once");
    return "";
  };
  const startNew = async () => {
    if (!templates) {
      try { setTemplates((await api("schedule_templates")).templates || []); } catch { setTemplates([]); }
    }
    setPicking(true);
  };
  const save = async (f: Form, old?: Schedule) => {
    const v = fromForm(f, old);
    if (!v.do) { toast(t("Write what to do."), true); return; }
    try {
      const r = old ? await api("schedule_update", { id: old.id, fields: v }) : await api("schedule_add", v);
      if (r.error) { toast(r.error, true); return; }
    } catch { return; }
    setEdit(null);
  };
  return (
    <Frame style={{ flex: 1 }} title={<>{t("Scheduled")} <small>{items.length || ""}</small>
      <span className="memtools"><button className="mini" onClick={() => void startNew()}>{t("New")}</button></span></>}>
      <div className="scroll">
        {edit === "new" ? <div className="sch"><SchForm init={fresh} onCancel={() => setEdit(null)} onSave={(f) => save(f)} /></div> : null}
        {items.length ? items.map((i) => (
          <div key={i.id} className={`sch${i.enabled === false ? " off" : ""}`}>
            <div className="head2">
              <div><div className="t">{i.title}</div>
                <div className="w">{whenText(i.when)}{i.enabled === false ? ` · ${t("Off")}`
                  : i.next ? " · " + new Date(i.next * 1000).toLocaleString(locale(), { weekday: "short", hour: "2-digit", minute: "2-digit" }) : ""}</div></div>
              <span className="memtools">
                <button className="mini" onClick={() => { api("schedule_update", { id: i.id, fields: { enabled: i.enabled === false } }).catch(() => {}); }}>
                  {i.enabled === false ? t("Enable") : t("Disable")}</button>
                <button className="mini" onClick={() => setEdit(i.id)}>{t("Edit")}</button>
                <Sure label="Delete" onYes={() => api("schedule_remove", { id: i.id })} />
              </span>
            </div>
            {edit === i.id ? <SchForm init={i} onCancel={() => setEdit(null)} onSave={(f) => save(f, i)} /> : <div className="r">{i.do}</div>}
          </div>
        )) : edit === "new" ? null : <div className="empty">{t("No scheduled jobs")}</div>}
      </div>
      {picking ? (
        <Modal width={520} onClose={() => setPicking(false)} head={<div className="t">{t("New")}</div>}>
          <p className="s" style={{ margin: "14px 0 10px" }}>{t("Start from a ready job or leave empty:")}</p>
          <div className="list">
            <button className="row pick" onClick={() => { setFresh({}); setEdit("new"); setPicking(false); }}>{t("Empty")}</button>
            {(templates || []).map((tp, n) => (
              <button key={n} className="row pick" onClick={() => { setFresh({ ...tp }); setEdit("new"); setPicking(false); }}>{L(tp.title || "")}</button>
            ))}
          </div>
        </Modal>
      ) : null}
    </Frame>
  );
}

// ------------------------------------------------------------------------------------------- saved tasks and their fast ways

type Input = { type?: string; default?: unknown };
type Fast = { name: string; title?: string; version?: number; steps: number; background?: boolean; needs_fix?: boolean;
  inputs?: Record<string, Input>; last_run?: { ok: boolean; at: number; seconds?: number | null; skipped?: string[]; error?: string; params?: Record<string, unknown> } };
type StepSpec = { do: string; label?: string; list?: string; steps?: StepSpec[] };

function stepLabels(steps?: StepSpec[], path = ""): string[] {
  return (steps || []).flatMap((x, n) => {
    const me = `${path}${n + 1}. ${x.label || x.do}`;
    return x.do === "each" ? [`${me} (${x.list})`, ...stepLabels(x.steps, `${path}${n + 1}.`)] : [me];
  });
}

type SavedTask = { title: string; path?: string | null; fast?: Fast | null };

function Tasks({ active }: { active: boolean }) {
  const { t } = useTx();
  const toast = useToast();
  const [data, setData] = useState<{ online?: boolean; tasks?: SavedTask[] } | null>(null);
  const [openS, setOpenS] = useState<string | null>(null);
  const [runS, setRunS] = useState<string | null>(null);
  const [steps, setSteps] = useState<Record<string, string[]>>({});
  const [going, setGoing] = useState(false);
  const at = useRef(0), runRef = useRef(runS); runRef.current = runS;
  const load = useCallback(async () => {
    try { setData(await api("tasks")); at.current = Date.now(); } catch { /* next time */ }
  }, []);
  useEffect(() => {
    if (!active) return;
    void load();
    const id = setInterval(() => { if (!runRef.current && Date.now() - at.current > 15000) void load(); }, 5000);
    return () => clearInterval(id);
  }, [active, load]);
  const ago = (s: number) => {
    const m = Math.round((Date.now() / 1000 - s) / 60);
    return m < 1 ? t("just now") : m < 60 ? t("{x} min ago", { x: m }) : m < 1440 ? t("{x} h ago", { x: Math.round(m / 60) }) : t("{x} d ago", { x: Math.round(m / 1440) });
  };
  const showSteps = async (n: string) => {
    const on = openS === n ? null : n;
    setOpenS(on);
    if (on && !steps[n]) {
      let l: string[];
      try { l = stepLabels((await api("fast?name=" + encodeURIComponent(n))).steps); } catch { l = ["?"]; }
      setSteps((s) => ({ ...s, [n]: l }));
    }
  };
  // a task with a fast way runs it (with its inputs); one without is done by the agent from its note
  const go = async (task: SavedTask, form: HTMLElement | null) => {
    const params: Record<string, unknown> = {};
    form?.querySelectorAll<HTMLInputElement>("[data-in]").forEach((i) => {
      const v = i.value.trim(); if (!v) return;
      params[i.dataset.in!] = i.dataset.type === "list" ? v.split(",").map((x) => x.trim()).filter(Boolean)
        : i.dataset.type === "number" ? +v : v;
    });
    setGoing(true);
    let r: { error?: string } = {};
    try { r = await api("task_run", { name: task.fast?.name || task.title, ...(task.fast ? { params } : {}) }); } catch { /* offline */ }
    setGoing(false); setRunS(null);
    if (r.error) toast(r.error, true); else toast(t("Started: {x}", { x: task.title }));
    setTimeout(load, 3000);
  };
  const list = data?.tasks || [];
  return (
    <Frame style={{ flex: 1.2 }} title={<>{t("Tasks")} <small>{list.length || ""}</small></>}>
      <div className="scroll">
        {!data ? <div className="empty">{t("Loading")}</div>
          : !list.length ? <div className="empty">{t("No saved tasks yet: do a job with Aurora once, then say “save this as a task”.")}</div> : list.map((task) => {
            const s = task.fast;
            if (!s) return (
              <div className="scr" key={task.title}>
                <div className="head2">
                  <div><div className="t">{task.title}</div><div className="w">{t("Done by the agent from its note")}</div></div>
                  <span className="memtools"><button className="mini" disabled={going || !data.online} title={data.online ? "" : t("The PC is not connected")}
                    onClick={() => void go(task, null)}>{t("Run")}</button></span>
                </div>
              </div>
            );
            const lr = s.last_run, inputs = Object.entries(s.inputs || {});
            const sk = lr?.skipped || [];
            return (
              <div className="scr" key={task.title}>
                <div className="head2">
                  <div><div className="t"><span className="fastb" title={t("Has a fast way: fixed steps, in seconds")}>⚡</span>{task.title}</div>
                    <div className="w">{t("Fast")} · {t("{x} steps", { x: s.steps })} · {s.background ? t("Background") : t("Uses the screen")}{s.needs_fix ? ` · ${t("Needs fix")}` : ""}</div></div>
                  <span className="memtools"><button className="mini" onClick={() => setRunS(runS === s.name ? null : s.name)}>{t("Run")}</button>
                    <button className="mini muted" onClick={() => void showSteps(s.name)}>{openS === s.name ? t("Close") : t("Steps")}</button></span>
                </div>
                {lr ? <div className={`r${lr.ok ? "" : " bad"}`}>{lr.ok ? t("Last run {x}", { x: ago(lr.at) }) : t("Stopped {x}", { x: ago(lr.at) })}
                  {lr.seconds != null ? ` · ${t("{x} s", { x: lr.seconds })}` : ""}
                  {sk.length ? ` · ${t("skipped: {x}", { x: sk.slice(0, 3).join(", ") + (sk.length > 3 ? ` +${sk.length - 3}` : "") })}` : ""}
                  {!lr.ok && lr.error ? ` · ${lr.error.slice(0, 160)}` : ""}</div> : <div className="r">{t("Never run")}</div>}
                {runS === s.name ? (
                  <div className="run">
                    {inputs.map(([k, i]) => {
                      const v = lr?.params && lr.params[k] !== undefined ? lr.params[k] : i.default;
                      const val = Array.isArray(v) ? v.join(", ") : v == null ? "" : String(v);
                      return <label key={k}>{i.type === "list" ? t("{x} (comma separated)", { x: k }) : k}
                        <input type="text" data-in={k} data-type={i.type || ""} defaultValue={val} /></label>;
                    })}
                    <div><button className="mini" disabled={going} onClick={(e) => void go(task, (e.currentTarget.closest(".run") as HTMLElement))}>{t("Start")}</button>{" "}
                      <button className="mini muted" onClick={() => setRunS(null)}>{t("Cancel")}</button></div>
                  </div>
                ) : null}
                {openS === s.name ? (steps[s.name] ? <ol>{steps[s.name].map((x, n) => <li key={n}>{x}</li>)}</ol> : <div className="r">…</div>) : null}
              </div>
            );
          })}
      </div>
    </Frame>
  );
}
