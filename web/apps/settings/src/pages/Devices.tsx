// Devices: computers, satellites, cameras and phones paired with Aurora (ADP, docs/adp-v1.md: the device asks to pair
// from its own page; the same six digits show here), older devices on the arm protocol, and screens (browsers).
import { useEffect, useRef, useState, type ReactNode } from "react";

import { Banner, Info, Modal, NumberInput, Page, Pill, Select, Switch, useToast } from "@ui/components";
import { Icon } from "@ui/icons";
import { tr, useT } from "@ui/i18n";

import { useApp } from "../App";
import { ago, call, code6, getKey, KIND, KIND_ORDER, tx, type AdpDevice, type Arm, type Screen, type Spec } from "../api";
import { rich } from "../rich";

// Permissions a device may ask for after it was paired (adp-v1-level2.md §3), in words.
const SCOPE_NAMES: Record<string, string> = { "ticket:elevate": "administrator permission (UAC approval, typing into administrator windows)",
  "ticket:unlock": "unlocking the lock screen", "secret:use": "using an item from the vault", "task": "reporting tasks",
  "redact": "masking text against the vault", "vault_names": "seeing the names in the vault", "notify": "notifications",
  "manage": "managing Aurora (seeing jobs, devices and the chat, stopping jobs, muting)" };
const PERM: Record<string, string> = { allow: "Allow", ask: "Ask me first", deny: "Off" };
const RISK: Record<string, string> = { low: "low risk", medium: "medium risk", high: "high risk" };
const SCREEN_OPEN_S = 180;       // seen this recently = open (a HUD asks every second, a tab in the background every minute)

const kindIcon = (k: string) => (["pc", "camera", "satellite", "phone"].includes(k) ? k : "devices");
const Ico = ({ kind }: { kind: string }) => <span className="ico"><Icon name={kindIcon(kind)} /></span>;
const Code = ({ c }: { c: string }) => <b style={{ fontSize: "1.4em", letterSpacing: ".15em" }}>{code6(c)}</b>;

function Confirm({ ask, onYes, yes, danger, text }: { ask: ReactNode; onYes: () => void; yes: string; danger?: boolean; text?: string }) {
  const [on, setOn] = useState(false);
  const t = useT();
  return on ? <>
    {text ? <span className="s">{text}</span> : null}
    <button className="btn ghost sm" onClick={() => setOn(false)}>{t("Cancel")}</button>
    <button className={`btn sm${danger ? " danger" : ""}`} onClick={() => { setOn(false); onYes(); }}>{yes}</button>
  </> : <button className="btn ghost sm" onClick={() => setOn(true)}>{ask}</button>;
}

/** A device setting's text or number: sent when it is committed (Enter, leaving the field, − or +). */
function CommitField({ sch, v, disabled, send }: { sch: Spec; v: unknown; disabled: boolean; send: (v: unknown) => void }) {
  const num = sch.type === "integer" || sch.type === "number";
  const [x, setX] = useState(v == null ? "" : String(v));
  const sent = useRef(v == null ? "" : String(v));        // a value is sent once (Enter and then leaving the field)
  useEffect(() => { setX(v == null ? "" : String(v)); sent.current = v == null ? "" : String(v); }, [v]);
  const commit = (val: string) => {
    if (val === sent.current) return;
    sent.current = val;
    send(sch.type === "integer" ? parseInt(val, 10) : sch.type === "number" ? parseFloat(val) : val);
  };
  if (num) return (
    <span className="num-wrap" onBlur={() => commit(x)} onKeyDown={(e) => { if (e.key === "Enter") commit(x); }}>
      <NumberInput value={x} min={sch.minimum} max={sch.maximum} integer={sch.type === "integer"}
        onChange={(n) => { setX(String(n)); if ((document.activeElement as HTMLElement | null)?.tagName !== "INPUT") commit(String(n)); }} />
    </span>);
  return <input type="text" value={x} title={x} disabled={disabled} onChange={(e) => setX(e.target.value)}
    onBlur={() => commit(x)} onKeyDown={(e) => { if (e.key === "Enter") commit(x); }} />;
}

/** A device's details (its settings, tools, administrator approval). */
function DeviceDetails({ d }: { d: AdpDevice }) {
  const t = useT();
  const a = useApp();
  const toast = useToast();
  const off = !d.online;
  const props = (d.settings && d.settings.schema && d.settings.schema.properties) || {}, vals = (d.settings && d.settings.values) || {};
  const send = async (k: string, v: unknown) => {
    const r = await call("/api/hub/adp/config", { device_id: d.device_id, values: { [k]: v } });
    toast(r.ok ? t("Sent to the device") : tx(r.error), !r.ok); setTimeout(() => void a.loadAdp(), 600);
  };
  const row = ([k, sch]: [string, Spec], title: string) => {
    const v = vals[k];
    const num = sch.type === "integer" || sch.type === "number";
    const range = num && sch.minimum != null && sch.maximum != null;
    const ctl = sch.type === "boolean" ? <Switch checked={!!v} disabled={off} onChange={(x) => void send(k, x)} />
      : sch.enum ? <Select value={String(v ?? "")} disabled={off} onChange={(x) => void send(k, x)}
        options={sch.enum.map((o, i) => [o, (sch.enumNames || [])[i] || o] as [string, string])} />
      : <CommitField sch={sch} v={v} disabled={off} send={(x) => void send(k, x)} />;
    const hint = sch.description || (range ? `${sch.minimum}–${sch.maximum}` : "");
    return <div className="row" key={k}><div className="grow"><div className="t">{tx(title)}</div>{hint ? <div className="s">{tx(hint)}</div> : null}</div>{ctl}</div>;
  };
  // A device's settings in sections: "Plugin: X" opens section X, and "X · key" rows below it go into it
  // without the prefix (Aurora PC names its plugin settings that way).
  const groups: [string, ReactNode[]][] = [["", []]];
  for (const e of Object.entries(props)) {
    const title = e[1].title || e[0], m = /^Plugin: (.+)$/.exec(title);
    if (m) { groups.push([m[1], [row(e, "On")]]); continue; }
    const g = groups[groups.length - 1], pre = g[0] && title.startsWith(g[0] + " · ");
    if (g[0] && !pre && !title.includes(" · ")) groups.push(["", [row(e, title)]]);
    else g[1].push(row(e, pre ? title.slice(g[0].length + 3) : title));
  }
  return <>
    {!d.revoked && Object.keys(props).length ? groups.filter((g) => g[1].length).map(([name, rows], i) => (
      <div key={i}><div className="sec">{name ? name : i ? t("More settings") : t("Device settings")}</div><div className="list">{rows}</div></div>)) : null}
    {(d.scopes || []).includes("ticket:elevate") ? <><div className="sec">{t("Administrator approval")}</div><div className="list"><div className="row">
      <div className="grow"><div className="t">{t("Windows administrator prompts")}</div><div className="s">{t('When a task wants to answer "Yes" to one')}</div></div>
      <Select value={d.elevate || "ask"} options={[["ask", t("Ask me first")], ["allow", t("Approve without asking")], ["never", t("Never")]]}
        onChange={async (v) => { const r = await call("/api/hub/adp/elevate_policy", { device_id: d.device_id, policy: v }); toast(r.ok ? t("Saved") : tx(r.error), !r.ok); await a.loadAdp(); }} />
    </div></div></> : null}
    {!d.revoked && d.tools.length ? <><div className="sec">{t("What Aurora may do here")}</div><div className="list">{d.tools.map((x) => (
      <div className="row" key={x.name}>
        <div className="grow"><div className="t">{x.name}<span className={`risk ${x.risk}`}>{t(RISK[x.risk] || x.risk)}</span></div>
          <div className="s" title={x.description || ""}>{tx(x.description || "")}{x.confirm ? `${x.description ? " · " : ""}${t("the device asks first")}` : ""}</div></div>
        <Select value={x.permission} options={Object.entries(PERM).map(([k, v]) => [k, t(v)] as [string, string])}
          onChange={async (v) => { const r = await call("/api/hub/adp/tool", { device_id: d.device_id, tool: x.name, permission: v }); toast(r.ok ? `${x.name}: ${t(PERM[v])}` : tx(r.error), !r.ok); await a.loadAdp(); }} />
      </div>))}</div></> : null}
  </>;
}

const hasDetails = (d: AdpDevice) => !d.revoked && (Object.keys(d.settings?.schema?.properties || {}).length > 0 || d.tools.length > 0 || (d.scopes || []).includes("ticket:elevate"));

function AdpCard({ d, onDetails }: { d: AdpDevice; onDetails: () => void }) {
  const t = useT();
  const a = useApp();
  const toast = useToast();
  const au = d.audio || {}, off = !d.online;
  const st = d.revoked ? <Pill>{t("unpaired")}</Pill> : d.online ? <Pill tone="ok">{t("connected")}</Pill>
    : <Pill>{d.last_seen_s == null ? t("never connected") : `${t("offline")} · ${ago(Date.now() / 1000 - d.last_seen_s, t)}`}</Pill>;
  const sw = (d.sw || "").replace(/^aurora-[a-z]+ /, "v");
  const meta = [t(KIND[d.kind] || d.kind), d.place, sw].filter(Boolean).join(" · ");
  const later = d.revoked ? [] : (d.wants || []).filter((w) => w !== "listen" && !(d.scopes || []).includes(w));
  const n = Object.keys(d.settings?.schema?.properties || {}).length + d.tools.length;
  const pref = async (key: "listen" | "speak", on: boolean) => {
    const r = await call("/api/hub/adp/prefs", { device_id: d.device_id, [key]: on });
    toast(r.ok ? t(`${key === "listen" ? "Listening" : "Speaking"} ${on ? "turned on" : "turned off"}`) : tx(r.error), !r.ok); await a.loadAdp();
  };
  return (
    <div className={`card ${d.online ? "" : "off"}`}>
      <div className="top"><Ico kind={d.kind} />
        <div className="grow"><div className="t">{d.name}</div><div className="meta">{meta}</div></div>{st}</div>
      {later.length ? <Banner><span className="grow">{t("Asks for new permissions: {p}", { p: later.map((w) => t(SCOPE_NAMES[w] || w)).join(", ") })}</span>
        <button className="btn sm" disabled={off} onClick={async () => {
          const r = await call("/api/hub/adp/grant", { device_id: d.device_id, scopes: later });
          toast(r.ok ? t("Permission given") : tx(r.error), !r.ok); await a.loadAdp();
        }}>{t("Allow")}</button></Banner> : null}
      {/* Aurora's own switches (whether it listens to and speaks on this device); always in view */}
      {d.revoked || !(au.mic || au.speaker) ? null : <div className="list">
        {au.mic ? <div className="row"><div className="grow"><div className="t">{t("Listen here")}</div>{au.mic_on ? null : <div className="s">{t("The device's own microphone is off")}</div>}</div>
          <Switch checked={!!au.listen} disabled={!(d.wants || []).includes("listen")} onChange={(v) => void pref("listen", v)} /></div> : null}
        {au.speaker ? <div className="row"><div className="grow"><div className="t">{t("Speak here")}</div>{au.speaker_on ? null : <div className="s">{t("The device's own speaker is off")}</div>}</div>
          <Switch checked={!!au.speak} onChange={(v) => void pref("speak", v)} /></div> : null}
      </div>}
      <div className="foot">
        {d.revoked ? <><span className="grow" /><button className="btn ghost sm" onClick={async () => { await call("/api/hub/adp/forget", { device_id: d.device_id }); await a.loadAdp(); }}>{t("Remove from list")}</button></>
          : <>
            {d.ui ? <a className="btn ghost sm" href={d.ui} target="_blank" rel="noopener">{t("Own page")}</a> : null}
            {hasDetails(d) ? <button className="btn ghost sm" onClick={onDetails}>{n ? t("Details ({n})", { n }) : t("Details")}</button> : null}
            <span className="grow" />
            <Confirm ask={t("Unpair")} yes={t("Unpair")} danger text={t("Unpair it?")} onYes={async () => {
              const r = await call("/api/hub/adp/revoke", { device_id: d.device_id }); toast(r.ok ? t("Unpaired") : tx(r.error), !r.ok); await a.loadAdp();
            }} />
          </>}
      </div>
    </div>
  );
}

function Preview({ a }: { a: Arm }) {
  const t = useT();
  const [src, setSrc] = useState<string | null>(null);
  const [none, setNone] = useState(false);
  useEffect(() => {
    if (!a.online) return;
    let live = true;
    fetch(`/api/hub/arms/${a.id}/preview`, { headers: { Authorization: "Bearer " + getKey() }, cache: "reload" }).then(async (r) => {
      if (!live) return;
      if (!r.ok) return setNone(true);
      setSrc(URL.createObjectURL(await r.blob()));
    }).catch(() => {});
    return () => { live = false; };
  }, [a.id, a.online]);
  return <div className="preview">{src ? <img alt="" src={src} /> : !a.online ? t("Off") : none ? t("No image") : t("Loading image")}</div>;
}

function ArmCard({ a: arm }: { a: Arm }) {
  const t = useT();
  const app = useApp();
  const toast = useToast();
  const au = arm.audio || {};
  const w = arm.wake;
  const [waking, setWaking] = useState(false);
  const [capBusy, setCapBusy] = useState(false);
  const cap = async (c: "mic" | "speaker", on: boolean) => {
    setCapBusy(true);
    const r = await call(`/api/hub/arms/${arm.id}/capability`, { id: c, on });
    toast(r.ok ? t(`${c === "mic" ? "Microphone" : "Speaker"} ${on ? "turned on" : "turned off"}`) : tx(r.error), !r.ok);
    await app.loadDevices(); setCapBusy(false);
  };
  return (
    <div className={`card ${arm.online ? "" : "off"}`}>
      <div className="top"><Ico kind={arm.kind} />
        <div className="grow"><div className="t">{arm.name} {arm.primary ? <Pill>{t("main")}</Pill> : null}</div><div className="s">{t(KIND[arm.kind] || arm.kind)} · {arm.addr || ""}</div></div>
        {arm.online ? <Pill tone="ok">{t("On")}</Pill> : <Pill>{t("Off")}</Pill>}</div>
      {arm.kind === "camera" ? <Preview a={arm} /> : null}
      {arm.plugins.length ? <div className="chips">{arm.plugins.map((p) => <span className="chip" key={p}>{p}</span>)}</div> : null}
      {(arm.kind === "pc" || arm.kind === "satellite") && au.voice ? <div className="list" style={{ background: "transparent" }}>
        <div className="row" style={{ padding: "8px 0", border: 0 }}><span className="grow">{t("Microphone")}</span>
          <Switch checked={au.mic !== false} disabled={!arm.online || capBusy} onChange={(v) => void cap("mic", v)} /></div>
        <div className="row" style={{ padding: "8px 0", border: 0 }}><span className="grow">{t("Speaker")}</span>
          <Switch checked={au.speaker !== false} disabled={!arm.online || capBusy} onChange={(v) => void cap("speaker", v)} /></div>
      </div> : null}
      {w ? <div className="s" style={{ marginTop: 8 }}>{t("Remote wake: {s}", { s: t(!w.allowed ? "off" : w.ready === false ? "settings missing (Aurora PC > Connection)" : "ready") })}</div> : null}
      <div className="foot">
        {arm.page ? <a className="btn ghost sm" href={arm.page} target="_blank">{t("Own page")}</a> : null}
        {w && w.allowed && !arm.online ? <button className="btn sm" disabled={waking} onClick={async () => {
          setWaking(true); const r = await call(`/api/hub/arms/${arm.id}/wake`, {}); toast(r.ok ? t("Wake packet sent") : tx(r.error), !r.ok);
        }}>{t("Wake")}</button> : null}
        <span className="grow" />
        <Confirm ask={t("Remove")} yes={t("Remove")} danger text={t("Remove it?")} onYes={async () => {
          const r = await call("/api/hub/arms/remove", { id: arm.id }); toast(r.ok ? t("Removed") : tx(r.error), !r.ok); await app.loadDevices();
        }} />
      </div>
    </div>
  );
}

function Screens() {
  const t = useT();
  const a = useApp();
  const toast = useToast();
  const [showClosed, setShowClosed] = useState(false);
  const S = a.screens;
  const now = Date.now() / 1000;
  const open = S.screens.filter((s) => s.id === S.me || now - (s.last_seen || 0) < SCREEN_OPEN_S);
  const closed = S.screens.filter((s) => !open.includes(s));
  const row = (s: Screen, on: boolean) => (
    <div className="row" key={s.id}><span className={`dot ${on ? "ok" : ""}`} />
      <div className="grow"><div className="t">{s.name}</div><div className="s">{s.source} · {on ? t("open now") : t("last seen {t}", { t: ago(s.last_seen, t) })}</div></div>
      {s.id === S.me ? <Pill tone="ok">{t("this screen")}</Pill>
        : <Confirm ask={t("Remove")} yes={t("Remove")} text={t("Remove it?")} onYes={async () => {
          const r = await call("/api/hub/screens/remove", { id: s.id }); toast(r.ok ? t("Screen removed") : tx(r.error), !r.ok); await a.loadScreens();
        }} />}
    </div>);
  return (
    <div className="list">
      {open.map((s) => row(s, true))}
      {!open.length ? <div className="row"><div className="grow s">{t(closed.length ? "No screen is open now." : "No screens added yet; this browser is in with the hub key.")}</div></div> : null}
      {closed.length ? <div className="row"><div className="grow">
        <button className="linkbtn" onClick={() => setShowClosed(!showClosed)}>{t(showClosed ? "Hide closed screens ({n})" : "Closed screens ({n})", { n: closed.length })} {showClosed ? "▴" : "▾"}</button></div>
        <Confirm ask={t("Remove the closed ones")} yes={t("Remove")} text={t("Remove all {n}? They must be added again to open Aurora.", { n: closed.length })} onYes={async () => {
          const r = await call("/api/hub/screens/prune", { idle_s: SCREEN_OPEN_S }); toast(r.ok ? t("{n} screens removed", { n: r.removed }) : tx(r.error), !r.ok); await a.loadScreens();
        }} />
      </div> : null}
      {closed.length && showClosed ? closed.map((s) => row(s, false)) : null}
    </div>
  );
}

export default function Devices() {
  const t = useT();
  const a = useApp();
  const toast = useToast();
  const [devOpen, setDevOpen] = useState<string | null>(null);
  const { adp, arms, screens } = a;

  // while this page is open: pairing requests every 2 s, else every 8 s; the screens every 30 s
  const pending = (adp.pending || []).length + (screens.requests || []).length;
  useEffect(() => {
    const id = window.setTimeout(() => void a.loadAdp(), pending ? 2000 : 8000);
    return () => window.clearTimeout(id);
  }, [adp, screens, pending]);   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    const id = window.setInterval(() => { if (!document.hidden) void a.loadScreens(); }, 30000);
    return () => window.clearInterval(id);
  }, []);   // eslint-disable-line react-hooks/exhaustive-deps

  const rank = (d: AdpDevice) => (d.revoked ? 2 : d.online ? 0 : 1) * 10 + (KIND_ORDER.indexOf(d.kind) + 10) % 10;
  const open = devOpen ? adp.devices.find((d) => d.device_id === devOpen && hasDetails(d)) : null;
  const sw = (d: AdpDevice) => (d.sw || "").replace(/^aurora-[a-z]+ /, "v");

  return (
    <Page title={t("Devices")} desc={t("Computers, satellites, cameras and phones that are paired with Aurora.")}>
      {(adp.pending || []).filter((r) => r.state === "pending").map((r) => (
        <Banner key={r.pair_id}><Ico kind={r.kind} />
          <span className="grow">{rich("{name} wants to pair", { name: <b>{r.name}</b> })} · {t(KIND[r.kind] || r.kind)} · {r.source}<br />
            <span className="s">{t("Approve if the code on the device's own page is the same:")} </span><Code c={r.code} />
            {r.wants.length ? <><br /><span className="s">{t("Permissions it asks for: {p}", { p: r.wants.join(", ") })}</span></> : null}</span>
          <button className="btn ghost sm" onClick={async () => { await call("/api/hub/adp/reject", { pair_id: r.pair_id }); await a.loadAdp(); }}>{t("Reject")}</button>
          <ApproveBtn onClick={async () => { const x = await call("/api/hub/adp/approve", { pair_id: r.pair_id }); toast(x.error ? tx(x.error) : t("Paired: {x}", { x: x.device_id }), !!x.error); await a.loadAdp(); }} />
        </Banner>))}
      {(screens.requests || []).map((q) => (
        <Banner key={q.pair_id}><Ico kind="devices" />
          <span className="grow">{rich("{name} wants to be added as a screen", { name: <b>{q.name}</b> })} · {q.source}<br />
            <span className="s">{t("Approve if the code on that screen is the same:")} </span><Code c={q.code} /></span>
          <button className="btn ghost sm" onClick={async () => { await call("/api/hub/screens/reject", { pair_id: q.pair_id }); await a.loadScreens(); }}>{t("Reject")}</button>
          <ApproveBtn onClick={async () => { const x = await call("/api/hub/screens/approve", { pair_id: q.pair_id }); toast(x.error ? tx(x.error) : t("Screen added: {x}", { x: x.name }), !!x.error); await a.loadScreens(); }} />
        </Banner>))}
      {adp.devices.length ? <div className="cards adp-cards">
        {[...adp.devices].sort((x, y) => rank(x) - rank(y)).map((d) => <AdpCard key={d.device_id} d={d} onDetails={() => setDevOpen(d.device_id)} />)}
      </div> : null}
      <div className="cards">
        {arms.arms.length ? arms.arms.map((x) => <ArmCard key={x.id} a={x} />)
          : adp.devices.length ? null
          : <div className="panel empty" style={{ gridColumn: "1/-1" }}>{t("No devices yet. Start the pairing on the device's own page: its request shows up here.")}</div>}
      </div>
      <h2>{t("Screens")}<Info>{t('Browsers that open Aurora. In a new browser choose "I have no key · add this screen", then approve the code it shows here.')}</Info></h2>
      <Screens />
      {open ? (
        <Modal onClose={() => setDevOpen(null)}
          head={<div style={{ display: "flex", alignItems: "center", gap: 12 }}><Ico kind={open.kind} />
            <div className="grow" style={{ minWidth: 0 }}><div className="t">{open.name}</div>
              <div className="meta">{[t(KIND[open.kind] || open.kind), open.place, sw(open)].filter(Boolean).join(" · ")}</div></div>
            {open.online ? <Pill tone="ok">{t("connected")}</Pill> : <Pill>{open.last_seen_s == null ? t("never connected") : `${t("offline")} · ${ago(Date.now() / 1000 - open.last_seen_s, t)}`}</Pill>}</div>}>
          <DeviceDetails d={open} />
        </Modal>) : null}
    </Page>
  );
}

function ApproveBtn({ onClick }: { onClick: () => Promise<void> }) {
  const [busy, setBusy] = useState(false);
  return <button className="btn sm" disabled={busy} onClick={async () => { setBusy(true); try { await onClick(); } finally { setBusy(false); } }}>{tr("Codes match, approve")}</button>;
}
