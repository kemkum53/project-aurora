// Plugins: tools Aurora uses on the hub. Installed ones (their switch, their settings drawn from their JSON
// Schema) and adding one: a zip file, GitHub, an MCP server, or a new one from the template.
import { useEffect, useRef, useState, type ReactNode } from "react";

import { Modal, NumberInput, Page, Pill, Select, Switch, useToast } from "@ui/components";
import { Icon } from "@ui/icons";
import { useT } from "@ui/i18n";

import { useApp } from "../App";
import { call, tx, type Plugin, type Spec } from "../api";
import { Mono } from "./Overview";

// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Any = any;
type Obj = Record<string, Any>;

/** Home > Another system: the Add tab opens with the MCP server's type set to "Home system". */
export const addHome = { on: false };

// ------------------------------------------------------------------------------------------- settings window
function FieldCtl({ k, spec, value, set, saved, onChange }: {
  k: string; spec: Spec; value: Any; set: boolean; saved?: string[]; onChange: (v: Any) => void;
}) {
  const t = useT();
  const title = tx(spec.title || k);
  if (spec.type === "array" && spec.items && spec.items.type === "object") {
    const sub = spec.items.properties || {};
    const rows: Obj[] = Array.isArray(value) ? value : [];
    return (
      <div className="f objlist" style={{ gridColumn: "1/-1" }}><span>{title}</span>
        <div className="rows">{rows.map((r, i) => (
          <div className="objrow" key={r.__id ?? i}>
            {Object.entries(sub).map(([sk, s]) => (
              <FieldCtl key={sk} k={sk} spec={s} value={r[sk] ?? s.default} set={!!saved?.includes(`${k}.${r.__i ?? -1}.${sk}`)}
                onChange={(v) => onChange(rows.map((x, j) => (j === i ? { ...x, [sk]: v } : x)))} />))}
            <button className="btn ghost sm" onClick={() => onChange(rows.filter((_, j) => j !== i))}>{t("Remove")}</button>
          </div>))}</div>
        <div><button className="btn ghost sm" onClick={() => onChange([...rows, { __id: Math.random(), __i: -1 }])}>{tx(spec.add_title || "Add")}</button></div>
      </div>);
  }
  if (spec.format === "password")
    return <label className="f">{title}<input type="password" value={value ?? ""} placeholder={set ? t("saved · type to change") : ""} autoComplete="new-password" onChange={(e) => onChange(e.target.value)} /></label>;
  if (spec.type === "boolean")
    return <label className="c"><input type="checkbox" checked={!!value} onChange={(e) => onChange(e.target.checked)} /> {title}</label>;
  if (spec.enum)
    return <div className="f"><span>{title}</span><Select value={String(value ?? spec.enum[0] ?? "")} onChange={onChange} options={spec.enum.map((o) => [o, o] as [string, string])} /></div>;
  if (spec.type === "integer" || spec.type === "number")
    return <div className="f"><span>{title}</span><NumberInput value={value ?? ""} integer={spec.type === "integer"} min={spec.minimum} max={spec.maximum} onChange={onChange} /></div>;
  return <label className="f">{title}<input type={/token|key/i.test(k) ? "password" : "text"} value={value ?? ""} onChange={(e) => onChange(e.target.value)} /></label>;
}

/** What is sent: numbers as numbers, texts trimmed, a list of objects as its rows. */
function out(spec: Spec, v: Any): Any {
  if (spec.type === "array" && spec.items && spec.items.type === "object") {
    const sub = spec.items.properties || {};
    return (Array.isArray(v) ? v : []).map((r: Obj) => Object.fromEntries(Object.entries(sub).map(([k, s]) => [k, out(s, r[k] ?? s.default)])));
  }
  if (spec.type === "boolean") return !!v;
  if (spec.type === "integer" || spec.type === "number") return +(v ?? "");
  if (spec.enum) return v ?? spec.enum[0];
  return String(v ?? "").trim();
}

function PluginWindow({ p, onClose }: { p: Plugin; onClose: () => void }) {
  const t = useT();
  const a = useApp();
  const toast = useToast();
  const props = (p.schema && p.schema.properties) || {};
  const saved = p.secrets_set || [];
  const [vals, setVals] = useState<Obj>(() => Object.fromEntries(Object.entries(props).map(([k, s]) => {
    const v = p.settings[k];
    if (s.format === "password") return [k, ""];
    if (s.type === "array" && s.items?.type === "object")
      return [k, (Array.isArray(v) ? v : []).map((r: Obj, i: number) => {
        const row: Obj = { ...r, __id: i, __i: i };
        Object.entries(s.items!.properties || {}).forEach(([sk, ss]) => { if (ss.format === "password") row[sk] = ""; });
        return row;
      })];
    return [k, v];
  })));
  const [busy, setBusy] = useState(false);
  const save = async () => {
    setBusy(true);
    try {
      const settings = Object.fromEntries(Object.entries(props).map(([k, s]) => [k, out(s, vals[k])]));
      const r = await call("/api/hub/plugins", { id: p.id, settings });
      toast(r.ok ? t("{x} saved", { x: r.plugin.name }) : tx(r.error), !r.ok);
      if (r.ok) { onClose(); await a.loadPlugins(); }
    } finally { setBusy(false); }
  };
  return (
    <Modal onClose={onClose}
      head={<div style={{ display: "flex", alignItems: "center", gap: 12 }}><Mono name={p.name} />
        <div className="grow" style={{ minWidth: 0 }}><div className="t">{tx(p.name)}</div><div className="meta">{tx(p.summary)}</div></div></div>}
      foot={<><span className="grow" style={{ flex: 1 }} /><button className="btn ghost" onClick={onClose}>{t("Cancel")}</button>
        <button className="btn" disabled={busy} onClick={() => void save()}>{t("Save")}</button></>}>
      <div className="grid pl-grid" style={{ padding: "16px 0 4px" }}>
        {Object.entries(props).map(([k, s]) => (
          <FieldCtl key={k} k={k} spec={s} value={vals[k]} saved={saved} set={saved.includes(k)} onChange={(v) => setVals((x) => ({ ...x, [k]: v }))} />))}
      </div>
    </Modal>
  );
}

// ------------------------------------------------------------------------------------------- a plugin's card
export function PluginCard({ p, onSettings }: { p: Plugin; onSettings: () => void }) {
  const t = useT();
  const a = useApp();
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const [ask, setAsk] = useState(false);
  const has = Object.keys((p.schema && p.schema.properties) || {}).length > 0;
  const state = !p.enabled ? <Pill>{t("Off")}</Pill> : p.running ? <Pill tone="ok">{t("Running")}</Pill> : <Pill tone="bad">{t("Error")}</Pill>;
  return (
    <div className={`card ${p.enabled ? "" : "off"}`} id={`pl_${p.id}`}>
      <div className="top"><Mono name={p.name} />
        <div className="grow"><div className="t">{tx(p.name)}</div><div className="s">{tx(p.summary)}</div>
          {p.id === "web" ? <div className="s" style={{ marginTop: 2 }}>{t("Uses the SearXNG service")}</div> : null}</div>
        <Switch checked={p.enabled} disabled={busy} onChange={async (on) => {
          setBusy(true);
          const r = await call("/api/hub/plugins", { id: p.id, enabled: on });
          toast(r.ok ? `${tx(r.plugin.name)} ${t(r.plugin.enabled ? "turned on" : "turned off")}` : tx(r.error), !r.ok);
          await a.loadPlugins(); setBusy(false);
        }} /></div>
      <div className="foot">{state}{p.kind === "url" ? <> <Pill>{t("on the network")}</Pill></> : null}<span className="grow" />
        {has ? <button className="btn ghost sm" onClick={onSettings}>{t("Settings")}</button> : null}
        {p.builtin ? null : ask
          ? <span className="confirm">{t("Remove it?")}<button className="btn danger sm" onClick={async () => {
            setAsk(false); const r = await call("/api/hub/plugins/remove", { id: p.id }); toast(r.ok ? t("Removed") : tx(r.error), !r.ok); await a.loadPlugins();
          }}>{t("Remove")}</button><button className="btn ghost sm" onClick={() => setAsk(false)}>{t("Cancel")}</button></span>
          : <button className="btn ghost sm" onClick={() => setAsk(true)}>{t("Remove")}</button>}
      </div>
    </div>
  );
}

/** The settings window of one plugin, opened from a card (here and under Services). */
export function usePluginWindow() {
  const a = useApp();
  const [open, setOpen] = useState<string | null>(null);
  const p = open ? a.plugins.find((x) => x.id === open) : null;
  return { show: setOpen, node: p ? <PluginWindow key={p.id} p={p} onClose={() => setOpen(null)} /> : null };
}

// ------------------------------------------------------------------------------------------- adding one
type Res = { ok?: boolean; exists?: boolean; error?: string; id?: string; plugin?: { name: string } };

function Result({ r, retry, onShow }: { r: Res | string | null; retry?: () => void; onShow: (id: string) => void }) {
  const t = useT();
  if (r == null) return <div className="result" />;
  if (typeof r === "string") return <div className="result">{r}</div>;
  if (r.ok) return <div className="result"><span className="dot ok" /> {t("{x} added, off.", { x: r.plugin!.name })} <button className="btn ghost sm" onClick={() => onShow(r.id!)}>{t("Show")}</button></div>;
  if (r.exists && retry) return <div className="result"><span className="confirm">{tx(r.error)}.<button className="btn danger sm" onClick={retry}>{t("Replace")}</button></span></div>;
  return <div className="result"><span className="result err">{tx(r.error)}</span></div>;
}

function AddTab({ onShow, home }: { onShow: (id: string) => void; home: boolean }) {
  const t = useT();
  const a = useApp();
  const toast = useToast();
  const [zip, setZip] = useState<Res | string | null>(null);
  const [zipRetry, setZipRetry] = useState<(() => void) | undefined>();
  const [over, setOver] = useState(false);
  const [gh, setGh] = useState({ url: "", busy: false });
  const [ghRes, setGhRes] = useState<Res | string | null>(null);
  const [mcp, setMcp] = useState({ mode: "url", id: "", name: "", url: "", token: "", command: "", summary: "", category: home ? "home" : "" });
  const [mcpRes, setMcpRes] = useState<Res | string | null>(null);
  const [nw, setNw] = useState({ id: "", name: "", summary: "" });
  const [nwRes, setNwRes] = useState<Res | string | null>(null);
  const file = useRef<HTMLInputElement>(null);
  const mcpId = useRef<HTMLInputElement>(null);
  useEffect(() => { if (home) mcpId.current?.focus(); }, [home]);
  const done = (r: Res) => { if (r.ok) { toast(t("{x} added", { x: r.plugin!.name })); void a.loadPlugins(); } };
  const sendZip = async (f: File | undefined, replace = false) => {
    if (!f) return;
    setZip(t("Uploading {x}", { x: f.name })); setZipRetry(undefined);
    const r: Res = await call(`/api/hub/plugins/install/zip${replace ? "?replace=1" : ""}`, await f.arrayBuffer(), { raw: true });
    setZip(r); setZipRetry(() => () => void sendZip(f, true)); done(r);
  };
  const github = async (replace: boolean) => {
    const url = gh.url.trim(); if (!url) return;
    setGh((g) => ({ ...g, busy: true })); setGhRes(t("Downloading"));
    const r: Res = await call("/api/hub/plugins/install/github", { url, replace });
    setGhRes(r); done(r); setGh((g) => ({ ...g, busy: false }));
  };
  const set = (k: keyof typeof mcp) => (e: React.ChangeEvent<HTMLInputElement>) => setMcp({ ...mcp, [k]: e.target.value });
  return (
    <div className="cards add-cards">
      <div className="card"><div className="top"><span className="ico"><Icon name="zip" /></span><div className="grow"><div className="t">{t("Zip file")}</div></div></div>
        <div className={`drop${over ? " over" : ""}`} onClick={() => file.current?.click()}
          onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)}
          onDrop={(e) => { e.preventDefault(); setOver(false); void sendZip(e.dataTransfer.files[0]); }}>{t("Drop or choose a zip file")}</div>
        <input type="file" ref={file} accept=".zip" hidden onChange={(e) => void sendZip(e.target.files?.[0])} />
        <Result r={zip} retry={zipRetry} onShow={onShow} /></div>
      <div className="card"><div className="top"><span className="ico"><Icon name="git" /></span><div className="grow"><div className="t">GitHub</div></div></div>
        <label className="f">{t("Repository URL")}<input type="text" value={gh.url} placeholder="https://github.com/user/plugin" onChange={(e) => setGh({ ...gh, url: e.target.value })} /></label>
        <div className="foot"><span className="grow" /><button className="btn" disabled={gh.busy} onClick={() => void github(false)}>{t("Install")}</button></div>
        <Result r={ghRes} retry={() => void github(true)} onShow={onShow} /></div>
      <div className="card"><div className="top"><span className="ico"><Icon name="plug" /></span><div className="grow"><div className="t">{t("MCP server")}</div></div></div>
        <div className="seg">{[["url", "Address"], ["command", "Command"]].map(([m, n]) =>
          <button key={m} className={mcp.mode === m ? "on" : ""} onClick={() => setMcp({ ...mcp, mode: m })}>{t(n)}</button>)}</div>
        <div className="grid"><label className="f">ID<input ref={mcpId} type="text" value={mcp.id} placeholder="hue" onChange={set("id")} /></label>
          <label className="f">{t("Name")}<input type="text" value={mcp.name} placeholder="Philips Hue" onChange={set("name")} /></label></div>
        {mcp.mode === "url" ? <>
          <label className="f">{t("Address")}<input type="text" value={mcp.url} placeholder="http://192.168.1.20:8000/mcp" onChange={set("url")} /></label>
          <label className="f">{t("Token (if any)")}<input type="password" value={mcp.token} onChange={set("token")} /></label></>
          : <label className="f">{t("Command")}<input type="text" value={mcp.command} placeholder="python3 server.py" onChange={set("command")} /></label>}
        <div className="grid"><label className="f">{t("What it does")}<input type="text" value={mcp.summary} onChange={set("summary")} /></label>
          <div className="f"><span>{t("Type")}</span><Select value={mcp.category} onChange={(v) => setMcp({ ...mcp, category: v })}
            options={[["", t("General")], ["home", t("Home system")]]} /></div></div>
        <div className="foot"><span className="grow" /><button className="btn" onClick={async () => {
          const r: Res = await call("/api/hub/plugins/install/mcp", {
            id: mcp.id.trim(), name: mcp.name.trim(), summary: mcp.summary.trim(), category: mcp.category,
            url: mcp.mode === "url" ? mcp.url.trim() : "", token: mcp.mode === "url" ? mcp.token.trim() : "",
            command: mcp.mode === "command" ? mcp.command.trim() : "" });
          setMcpRes(r); done(r);
        }}>{t("Add")}</button></div>
        <Result r={mcpRes} onShow={onShow} /></div>
      <div className="card"><div className="top"><span className="ico"><Icon name="spark" /></span><div className="grow"><div className="t">{t("New plugin")}</div></div></div>
        <div className="grid"><label className="f">ID<input type="text" value={nw.id} placeholder="weather" onChange={(e) => setNw({ ...nw, id: e.target.value })} /></label>
          <label className="f">{t("Name")}<input type="text" value={nw.name} placeholder={t("Weather")} onChange={(e) => setNw({ ...nw, name: e.target.value })} /></label></div>
        <label className="f">{t("What it does")}<input type="text" value={nw.summary} onChange={(e) => setNw({ ...nw, summary: e.target.value })} /></label>
        <div className="foot"><span className="grow" /><button className="btn" onClick={async () => {
          const r: Res = await call("/api/hub/plugins/install/new", { id: nw.id.trim(), name: nw.name.trim(), summary: nw.summary.trim() });
          setNwRes(r); done(r);
        }}>{t("Create")}</button></div>
        <Result r={nwRes} onShow={onShow} /></div>
    </div>
  );
}

export default function Plugins() {
  const t = useT();
  const a = useApp();
  const home = useRef(addHome.on).current;
  addHome.on = false;
  const [tab, setTab] = useState(home ? "add" : "installed");
  const win = usePluginWindow();
  const mine = a.plugins.filter((x) => !x.builtin);
  const show = async (id: string) => {
    setTab("installed");
    const list = await a.loadPlugins();
    setTimeout(() => document.getElementById(`pl_${id}`)?.scrollIntoView({ behavior: "smooth" }), 50);
    if (list.find((x) => x.id === id && x.schema && Object.keys(x.schema.properties || {}).length)) win.show(id);
  };
  const empty: ReactNode = (
    <div className="panel" style={{ gridColumn: "1/-1", textAlign: "center", padding: 34 }}>
      <div style={{ fontWeight: 600, fontSize: 15 }}>{t("No plugins added yet")}</div>
      <div className="s" style={{ color: "var(--dim)", margin: "6px 0 16px" }}>{t("Add one from a zip file, GitHub or an MCP server, or start your own.")}</div>
      <button className="btn" onClick={() => setTab("add")}>{t("Add a plugin")}</button>
    </div>);
  return (
    <Page title={t("Plugins")} desc={t("Tools Aurora uses on the hub. Turn one off and Aurora stops using it.")}>
      <div className="tabs">{[["installed", "Installed"], ["add", "Add"]].map(([k, n]) =>
        <button key={k} className={tab === k ? "on" : ""} onClick={() => setTab(k)}>{t(n)}</button>)}</div>
      {tab === "installed" ? <div className="cards">{mine.length ? mine.map((p) => <PluginCard key={p.id} p={p} onSettings={() => win.show(p.id)} />) : empty}</div>
        : <AddTab onShow={(id) => void show(id)} home={home} />}
      {win.node}
    </Page>
  );
}

