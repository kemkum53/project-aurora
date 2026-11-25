import { useEffect, useState } from "react";

import { Button, H2, Modal, NumberInput, Page, Pill, Select, Switch, useToast } from "@ui/components";
import { Icon } from "@ui/icons";
import { useT } from "@ui/i18n";

import { useApp } from "../App";
import { api, type FieldSpec, type Plugin } from "../api";
import { AddPluginWindow } from "./AddPlugin";

export const STATE: Record<string, [string, "ok" | "warn" | "bad" | ""]> = {
  running: ["Running", "ok"], starting: ["Starting", "warn"], stopped: ["Off", ""], error: ["Error", "bad"],
  waiting: ["Waiting for Aurora", "warn"], login: ["Sign-in needed", "warn"],
};

type Value = string | number | boolean | string[];

/** One setting of a plugin, from its schema. */
function FieldInput({ name, spec, value, onChange }: { name: string; spec: FieldSpec; value: Value; onChange: (v: Value) => void }) {
  const t = useT();
  const title = t(spec.title || name);
  if (spec.type === "boolean")
    return <label className="c"><input type="checkbox" checked={!!value} onChange={(e) => onChange(e.target.checked)} /> {title}</label>;
  if (spec.enum)
    return <div className="f"><span>{title}</span><Select value={String(value ?? "")} onChange={onChange}
      options={spec.enum.map((o, i) => [o, t(spec.enum_titles?.[i] || o)])} />
      {spec.description ? <span className="s">{t(spec.description)}</span> : null}</div>;
  if (spec.type === "integer" || spec.type === "number")
    return <div className="f"><span>{title}</span><NumberInput value={value as number} min={spec.minimum} max={spec.maximum}
      integer={spec.type === "integer"} onChange={onChange} /></div>;
  if (spec.type === "array")
    return <label className="f">{title}<input type="text" value={((value as string[]) || []).join(", ")}
      onChange={(e) => onChange(e.target.value.split(",").map((s) => s.trim()).filter(Boolean))} /></label>;
  return <label className="f">{title}<input type="text" value={String(value ?? "")} onChange={(e) => onChange(e.target.value)} /></label>;
}

/** A plugin's settings, keys and tools in a window. */
type BrowserRow = { id: string; name: string; family: string; found: boolean; connected: boolean; version: string; old: boolean };
type BrowserState = { connected: boolean; using: string; version: string; list: BrowserRow[] };
type BrowserSteps = { ok?: boolean; error?: string; note?: string; steps?: string[]; folder?: string; file?: string };

/** The Browser plugin's window: the browsers on this PC, the extension in each, adding it, and which one to use. */
function Browsers({ p }: { p: Plugin }) {
  const t = useT();
  const toast = useToast();
  const { reload } = useApp();
  const [use, setUse] = useState(String((p.settings as Record<string, unknown>).use || ""));
  const choose = async (v: string) => {
    setUse(v);
    const r = await api<{ ok: boolean; error?: string }>("/api/plugin", { id: p.id, settings: { ...p.settings, use: v } });
    if (!r.ok) toast(r.error || "", true); else await reload();
  };
  const [st, setSt] = useState<BrowserState | null>(null);
  const [steps, setSteps] = useState<{ id: string; r: BrowserSteps } | null>(null);
  useEffect(() => {
    const load = () => api<BrowserState>("/api/browser").then(setSt).catch(() => {});
    void load();
    const timer = window.setInterval(load, 3000);
    return () => window.clearInterval(timer);
  }, []);
  const add = async (b: BrowserRow) => {
    const r = await api<BrowserSteps>("/api/browser/install", { id: b.id });
    if (r.error) return toast(r.error, true);
    setSteps({ id: b.id, r });
  };
  if (!st) return <div className="s">{t("Checking")}</div>;
  if (!st.list.length) return <div className="s">{t("No supported browser found on this PC (Zen, Firefox, Chrome, Edge, Brave).")}</div>;
  return (
    <>
    <div className="list" style={{ marginBottom: 6 }}>
      {st.list.map((b) => (
        <div key={b.id}>
          <div className="row">
            <span className={`dot ${b.connected ? (b.old ? "warn" : "ok") : ""}`} />
            <div className="grow">
              <div className="t">{b.name}{st.using === b.id && st.list.filter((x) => x.connected).length > 1 ? <> <span className="badge ok">{t("in use")}</span></> : null}</div>
              <div className="s">{b.connected
                ? (b.old ? t("Connected · extension {v}, {n} is ready", { v: b.version, n: st.version }) : t("Connected · extension {v}", { v: b.version }))
                : b.family === "chromium" ? t("Not added · loaded once from a folder") : b.id === "firefox"
                  ? t("Not added · a regular Firefox takes only signed add-ons (Developer Edition and Nightly take it)") : t("Not added")}</div>
            </div>
            {b.connected && !b.old ? null
              : <Button small kind={b.connected ? "ghost" : "primary"} onClick={() => add(b)}>{t(b.connected ? "Update" : "Add")}</Button>}
          </div>
          {steps && steps.id === b.id ? (
            <div className="row" style={{ display: "block", paddingTop: 0 }}>
              <ol className="s" style={{ margin: "0 0 6px 18px", padding: 0, lineHeight: 1.7 }}>
                {(steps.r.steps || [steps.r.note || ""]).filter(Boolean).map((x, i) => <li key={i}>{t(x)}</li>)}
              </ol>
              {steps.r.folder || steps.r.file ? (
                <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
                  <code className="s path" style={{ flex: 1, overflow: "hidden", textOverflow: "ellipsis" }}>{steps.r.folder || steps.r.file}</code>
                  <Button small kind="ghost" onClick={() => { void navigator.clipboard.writeText(steps.r.folder || steps.r.file || ""); toast(t("Copied")); }}>{t("Copy")}</Button>
                </div>) : null}
            </div>) : null}
        </div>
      ))}
      </div>
      <div className="f" style={{ marginTop: 14, maxWidth: 340 }}>
        <span>{t("Browser to use")}</span>
        <Select value={use} onChange={(v) => void choose(v)}
          options={[["", t("The one you are in")] as [string, string], ...st.list.map((b) => [b.id, b.name] as [string, string])]} />
        <span className="s">{t("When more than one browser has the extension")}</span>
      </div>
    </>
  );
}

function PluginWindow({ p, onClose }: { p: Plugin; onClose: () => void }) {
  const t = useT();
  const toast = useToast();
  const { reload } = useApp();
  const props = p.schema?.properties || {};
  const [vals, setVals] = useState<Record<string, Value>>(p.settings as Record<string, Value>);
  const [dirty, setDirty] = useState(false);
  const [keys, setKeys] = useState<Record<string, boolean>>({});
  const [keyIn, setKeyIn] = useState<Record<string, string>>({});
  const [confirm, setConfirm] = useState(false);

  // whether the vault has each key (values never come here)
  useEffect(() => {
    if (!(p.keys || []).length) return;
    api<{ keys?: { key: string; set: boolean }[] }>("/api/mcp/keys", { id: p.id })
      .then((r) => setKeys(Object.fromEntries((r.keys || []).map((k) => [k.key, k.set])))).catch(() => {});
  }, [p.id, p.keys]);

  const save = async () => {
    const r = await api<{ ok: boolean; error?: string; plugin: Plugin }>("/api/plugin", { id: p.id, settings: vals });
    toast(r.ok ? t("{x} saved", { x: r.plugin.name }) : r.error || "", !r.ok);
    if (r.ok) { setDirty(false); await reload(); }
  };
  const putKey = async (key: string) => {
    const value = keyIn[key] || "";
    if (!value.trim()) return toast(t("Type the key"), true);
    const r = await api<{ ok: boolean; error?: string; plugin: Plugin; keys?: { key: string; set: boolean }[] }>("/api/mcp/key", { id: p.id, key, value });
    setKeyIn((k) => ({ ...k, [key]: "" }));
    toast(r.ok ? t(r.plugin.state === "running" ? "{k} put in the vault, plugin running" : "{k} put in the vault", { k: key }) : r.error || "", !r.ok);
    if (r.ok) { setKeys(Object.fromEntries((r.keys || []).map((k) => [k.key, k.set]))); await reload(); }
  };
  const remove = async () => {
    const r = await api<{ ok: boolean; error?: string }>("/api/remove", { id: p.id });
    toast(r.ok ? t("Plugin removed") : r.error || "", !r.ok);
    if (r.ok) { onClose(); await reload(); }
  };

  const hasSettings = Object.keys(props).length > 0;
  // a setting changed and the window closed without Save: it is saved (2026-11-22: a choice "came back empty")
  const close = () => { if (dirty) void save(); onClose(); };
  return (
    <Modal onClose={close}
      head={<div style={{ display: "flex", alignItems: "center", gap: 12 }}>
        <span className="ico mono" style={{ background: "var(--aurora)" }}>{t(p.name || p.id)[0].toUpperCase()}</span>
        <div><div className="t">{t(p.name)}</div><div className="meta">{t(p.summary)}</div></div></div>}
      foot={<>
        {dirty ? <span className="note" style={{ marginRight: "auto", color: "var(--warn)", fontSize: 12.5 }}>{t("Not saved")}</span> : null}
        <Button kind="ghost" onClick={() => api("/api/open", { id: p.id })}><Icon name="folder" size={14} /> {t("Folder")}</Button>
        {p.builtin ? null : confirm
          ? <span className="confirm">{t("Remove it?")}<Button kind="danger" small onClick={remove}>{t("Remove")}</Button>
              <Button kind="ghost" small onClick={() => setConfirm(false)}>{t("Cancel")}</Button></span>
          : <Button kind="ghost" onClick={() => setConfirm(true)}>{t("Remove")}</Button>}
        {hasSettings ? <Button onClick={save} disabled={!dirty}>{t("Save")}</Button> : null}
      </>}>
      {p.id === "browser" ? <>
        <div className="sec">{t("Browsers")}</div>
        <Browsers p={p} />
      </> : null}
      {hasSettings ? <>
        <div className="sec">{t("Settings")}</div>
        <div className="grid">{Object.entries(props).map(([k, s]) => (
          <FieldInput key={k} name={k} spec={s} value={vals[k]} onChange={(v) => { setVals((o) => ({ ...o, [k]: v })); setDirty(true); }} />
        ))}</div>
      </> : null}
      {(p.keys || []).length ? <>
        <div className="sec">{t("Keys")}</div>
        <div className="s" style={{ margin: "0 0 10px" }}>{t("Keys stay in Aurora's vault; they are not written to this PC.")}</div>
        <div className="grid">{(p.keys || []).map((k) => (
          <label className="f" key={k}>
            <span>{k} {k in keys ? (keys[k] ? <span className="s">· {t("in the vault")}</span> : <span className="err">· {t("missing")}</span>) : null}</span>
            <span style={{ display: "flex", gap: 6 }}>
              <input type="password" autoComplete="off" placeholder={t("New value")} value={keyIn[k] || ""}
                onChange={(e) => setKeyIn((o) => ({ ...o, [k]: e.target.value }))} />
              <Button small onClick={() => putKey(k)}>{t("Save")}</Button>
            </span>
          </label>
        ))}</div>
      </> : null}
      {p.tools.length ? <>
        <div className="sec">{t("Tools")}</div>
        <div className="tools" style={{ marginTop: 0 }}>{p.tools.join(" · ")}</div>
      </> : null}
      {!hasSettings && !(p.keys || []).length && !p.tools.length ? <div className="s" style={{ marginTop: 14 }}>{t("Nothing to set for this plugin.")}</div> : null}
    </Modal>
  );
}

function PluginCard({ p, onOpen }: { p: Plugin; onOpen: () => void }) {
  const t = useT();
  const toast = useToast();
  const { S, reload } = useApp();
  const [busy, setBusy] = useState(false);
  const [loginUrl, setLoginUrl] = useState("");
  const [label, tone]: [string, "ok" | "warn" | "bad" | ""] = p.enabled ? (STATE[p.state] || [p.state, ""]) : ["Off", ""];
  const caps = Object.fromEntries(S.capabilities.map((c) => [c.id, c]));

  const toggle = async (on: boolean) => {
    setBusy(true);
    const r = await api<{ ok: boolean; error?: string; plugin: Plugin }>("/api/plugin", { id: p.id, enabled: on });
    toast(r.ok ? t(r.plugin.enabled ? (r.plugin.state === "error" ? "{x} could not start" : "{x} turned on") : "{x} turned off", { x: r.plugin.name })
      : r.error || "", !r.ok || r.plugin.state === "error");
    await reload();
    setBusy(false);
  };
  const login = async () => {
    const r = await api<{ error?: string; url?: string }>("/api/mcp/login", { id: p.id });
    if (r.error) return toast(r.error, true);
    setLoginUrl(r.url || "");
    // the browser comes back to this PC; the plugin starts then
    for (let n = 0; n < 100; n++) {
      await new Promise((ok) => setTimeout(ok, 3000));
      const s = await reload();
      const q = s.plugins.find((x) => x.id === p.id);
      if (q && q.state === "running") { setLoginUrl(""); toast(t("{x}: signed in", { x: q.name })); return; }
    }
  };

  const hasMore = Object.keys(p.schema?.properties || {}).length || (p.keys || []).length;
  return (
    <div className={`card ${p.enabled ? "" : "off"}`} id={`p_${p.id}`}>
      <div className="top">
        <span className="ico mono" style={{ background: "var(--aurora)" }}>{t(p.name || p.id)[0].toUpperCase()}</span>
        <div className="grow">
          <div className="t">{t(p.name)}</div>
          <div className="meta">{p.builtin ? t("Built-in") : t("added")}{p.remote ? ` · ${t("remote")}` : ""}</div>
        </div>
        <Switch checked={p.enabled} disabled={busy} onChange={toggle} />
      </div>
      <div className="s">{t(p.summary)}</div>
      {(p.abilities || []).length ? <div className="chips">{(p.abilities || []).map((a) => (
        <span key={a.title} className="chip" title={a.summary ? t(a.summary) : undefined}>{t(a.title)}</span>
      ))}</div> : p.capabilities.length ? <div className="chips">{p.capabilities.map((id) => (
        <span key={id} className={`chip ${caps[id] && !caps[id].on ? "off" : ""}`}>{caps[id] ? t(caps[id].title) : id}</span>
      ))}</div> : null}
      {p.error && p.enabled ? <div className="err">{p.error}</div> : null}
      {loginUrl ? <div className="s">{t("The sign-in page opened in the browser. If it did not,")}{" "}
        <a href={loginUrl} target="_blank" rel="noopener">{t("click here")}</a>.</div> : null}
      <div className="foot">
        <Pill tone={tone}>{t(label)}</Pill>
        <span style={{ flex: 1 }} />
        {p.enabled && p.remote && (p.state === "login" || p.auth === "oauth")
          ? <Button small onClick={login}>{t(p.state === "login" ? "Sign in" : "Sign in again")}</Button> : null}
        <Button kind="ghost" small onClick={onOpen}>{t(hasMore ? "Settings" : "Details")}</Button>
      </div>
    </div>
  );
}

export default function Plugins() {
  const t = useT();
  const toast = useToast();
  const { S, reload } = useApp();
  const [openId, setOpenId] = useState<string | null>(() => sessionStorage.getItem("pc_open_plugin"));
  const [adding, setAdding] = useState(() => sessionStorage.getItem("pc_add_plugin") === "1");
  useEffect(() => { sessionStorage.removeItem("pc_open_plugin"); sessionStorage.removeItem("pc_add_plugin"); }, []);
  const byName = (a: Plugin, b: Plugin) => (Number(b.enabled) - Number(a.enabled)) || a.name.localeCompare(b.name);
  const builtin = S.plugins.filter((p) => p.builtin).sort(byName);
  const mine = S.plugins.filter((p) => !p.builtin).sort(byName);
  const grid = { gridTemplateColumns: "repeat(auto-fill, minmax(320px, 1fr))" };
  const open = S.plugins.find((p) => p.id === openId);
  const rescan = async () => {
    const r = await api<{ new?: string[] }>("/api/rescan", {});
    toast(r.new && r.new.length ? t("New: {x}", { x: r.new.join(", ") }) : t("No new plugins"));
    await reload();
  };
  return (
    <Page title={t("Plugins")} desc={t("Each plugin brings Aurora new tools. Turn one off and Aurora stops using it.")} actions={<>
      <Button kind="ghost" onClick={() => api("/api/open", {})}><Icon name="folder" size={14} /> {t("Open folder")}</Button>
      <Button kind="ghost" onClick={rescan}>{t("Rescan")}</Button></>}>
      <H2>{t("Built in")}</H2>
      <div className="s" style={{ margin: "-6px 0 12px" }}>{t("Come with Aurora PC. They can be turned off, not removed.")}</div>
      <div className="cards" style={grid}>
        {builtin.map((p) => <PluginCard key={p.id} p={p} onOpen={() => setOpenId(p.id)} />)}
      </div>
      <H2>{t("Your plugins")}</H2>
      {mine.length ? <div className="cards" style={grid}>
        {mine.map((p) => <PluginCard key={p.id} p={p} onOpen={() => setOpenId(p.id)} />)}
      </div> : <div className="s" style={{ marginBottom: 12 }}>{t("None yet. Add an MCP server or a plugin someone made.")}</div>}
      <div style={{ marginTop: 16 }}><Button onClick={() => setAdding(true)}><Icon name="add" size={14} /> {t("Add plugin")}</Button></div>
      {open ? <PluginWindow p={open} onClose={() => setOpenId(null)} /> : null}
      {adding ? <AddPluginWindow onClose={() => setAdding(false)} onOpen={(id) => { setAdding(false); setOpenId(id); }} /> : null}
    </Page>
  );
}
