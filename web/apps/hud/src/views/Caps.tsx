// CAPABILITIES: what Aurora can do (each feature switched on or off here) and the home screen's settings.
import { useCallback, useEffect, useRef, useState } from "react";

import { Select, Switch, useToast } from "@ui/components";

import { api, auth } from "../api";
import { flashSaved, Frame, Saved, Sure, useLiveWhen } from "../common";
import { ICON, okState, Svg } from "../labels";
import { scale, setFactor } from "../scale";
import { devices, live } from "../store";
import { L, useTx } from "../tx";

type Feature = { key: string; title: string; chips?: string[]; on: boolean; available: boolean; note?: string };
type CapCard = { id: string; server: string; title: string; icon?: string; features: Feature[]; state: string; on: boolean };

export default function Caps({ active }: { active: boolean }) {
  useLiveWhen(active);
  return (
    <div className={`view v-caps${active ? " on" : ""}`}>
      <Cards active={active} />
      <Settings active={active} />
    </div>
  );
}

// Example requests as chips: at most three; a tool's raw name (agents_logins_status) is not an example to show.
const RAW = /^[a-z0-9]+(_[a-z0-9]+)+$/;
function Chips({ chips }: { chips?: string[] }) {
  const said = (chips || []).filter((x) => !RAW.test(x)), raw = (chips || []).length - said.length;
  const more = said.length - 3 + raw;
  return (
    <div className="chips">
      {said.slice(0, 3).map((x, i) => <span className="chip" key={i}>{L(x)}</span>)}
      {more > 0 ? <span className="cmore">+{more}</span> : null}
    </div>
  );
}

function Cards({ active }: { active: boolean }) {
  const { t } = useTx();
  const [cards, setCards] = useState<CapCard[]>([]);
  const [mine, setMine] = useState<Record<string, boolean>>({});     // switched here, until the hub's list has it
  const editing = useRef(0), busy = useRef(false);
  const load = useCallback(async () => {
    if (busy.current || Date.now() < editing.current) return;
    busy.current = true;
    try { const r = await api<{ cards: CapCard[] }>("features"); setCards(r.cards || []); setMine({}); } catch { /* next time */ }
    busy.current = false;
  }, []);
  // reloaded every 3 s while the page is on screen
  useEffect(() => {
    if (!active) return;
    void load();
    const id = setInterval(load, 3000);
    return () => clearInterval(id);
  }, [active, load]);
  const on = (k: string, v: boolean) => (k in mine ? mine[k] : v);
  const flip = async (k: string, v: boolean) => {
    editing.current = Date.now() + 1500;
    setMine((m) => ({ ...m, [k]: v }));
    try { await api("settings", { features: { [k]: v } }); flashSaved(); } catch { /* the next list shows it */ }
    editing.current = 0;
    setTimeout(load, 1500);
  };
  const feats = cards.flatMap((c) => c.features);
  const order = [...cards].sort((a, b) => Number(b.on && okState(b.state)) - Number(a.on && okState(a.state)));
  return (
    <Frame title={<>{t("CAPABILITIES")} <small>{cards.length ? t("{n}/{m} ON", { n: feats.filter((f) => f.on).length, m: feats.length }) : ""}</small></>}>
      <div className="capgrid scroll">
        {order.map((c) => {
          const whole = c.id === `${c.server}/${c.server}` && c.features.length > 1;
          const cOn = on(c.server, c.on);
          return (
            <div key={c.id} className={`capcard${cOn ? "" : " disabled"}`}>
              <div className="top"><div className="dico"><Svg html={ICON[c.icon || ""] || ICON.plug} /></div><div className="n">{L(c.title)}</div>
                {whole ? <Switch checked={cOn} onChange={(v) => void flip(c.server, v)} /> : null}</div>
              <div className={`stline ${okState(c.state) ? "ok" : "bad"}`}>{L(c.state)}</div>
              {c.features.map((f) => {
                const fOn = on(f.key, f.on);
                return (
                  <div key={f.key} className={`feat${fOn && f.available ? "" : " disabled"}`}>
                    <div className="fh"><span className="ft">{L(f.title)}{f.note ? <> <small>{L(f.note)}</small></> : null}</span>
                      <Switch checked={fOn} disabled={!f.available} onChange={(v) => void flip(f.key, v)} /></div>
                    <Chips chips={f.chips} />
                  </div>
                );
              })}
            </div>
          );
        })}
      </div>
    </Frame>
  );
}

// ------------------------------------------------------------------------------------------- settings

type SttInfo = {
  settings: Record<string, string>; hub: { label?: string; state?: string; error?: string };
  devices: { id: string; name: string; label: string; online: boolean }[]; order: string[];
};
type Vault = { secrets?: { name: string; kind: string; pc?: string }[]; zones?: string[] };

const VKIND: Record<string, string> = { password: "PASSWORD", code: "CODE", card: "CARD", iban: "IBAN", id_number: "ID NUMBER", key: "KEY" };
// Whether a desktop task on the PC may type this secret when it asks (docs/adp-v1-level2.md §4).
const VPC: [string, string][] = [["allow", "PC: ALLOWED"], ["ask", "PC: ASK FIRST"], ["never", "PC: NEVER"]];

// settings groups: closed until opened, and remembered on this screen
function useGroups() {
  const [open, setOpen] = useState<Set<string>>(() => {
    try { return new Set(JSON.parse(localStorage.getItem("aurora_sg") || '["devices"]')); } catch { return new Set(["devices"]); }
  });
  const toggle = (g: string, on: boolean) => setOpen((o) => {
    const n = new Set(o); if (on) n.add(g); else n.delete(g);
    localStorage.setItem("aurora_sg", JSON.stringify([...n]));
    return n;
  });
  return { open, toggle };
}

function Group({ g, title, n, groups, children }: {
  g: string; title: string; n?: React.ReactNode; groups: ReturnType<typeof useGroups>; children: React.ReactNode;
}) {
  return (
    <details className="sg" open={groups.open.has(g)} onToggle={(e) => {
      const on = (e.currentTarget as HTMLDetailsElement).open;
      if (on !== groups.open.has(g)) groups.toggle(g, on);
    }}>
      <summary>{title}{n ? <> <small>{n}</small></> : null}</summary>
      {children}
    </details>
  );
}

function Settings({ active }: { active: boolean }) {
  const { t } = useTx();
  const toast = useToast();
  const groups = useGroups();
  const S = live.S;
  // what is being changed here wins over the hub's state for 2 s (the poll would reset the slider under the finger)
  const [draft, setDraft] = useState<Record<string, any>>({});
  const editing = useRef(0), patch = useRef<Record<string, unknown>>({}), saveTimer = useRef(0);
  const v: Record<string, any> = { ...(S?.settings || {}), ...(S?.camera || {}) };
  const val = (k: string) => (Date.now() < editing.current && k in draft ? draft[k] : v[k]);
  const save = (p: Record<string, unknown>) => {
    setDraft((d) => ({ ...d, ...p }));
    editing.current = Date.now() + 2000;
    patch.current = { ...patch.current, ...p };
    clearTimeout(saveTimer.current);
    saveTimer.current = window.setTimeout(async () => {
      const body = patch.current; patch.current = {};
      try { await api("settings", body); flashSaved(); } catch { /* shown by the next state */ }
    }, 250);
  };
  const FMT: Record<string, (x: number) => string> = {
    history_min: (x) => t("{n} min", { n: x }), confirm_s: (x) => t("{n} s", { n: x }),
    desk_idle_s: (x) => (+x < 60 ? t("{n} s", { n: x }) : t("{n} min", { n: (+x / 60).toFixed(1).replace(".0", "") })),
  };
  const slider = (k: string, min: number, max: number, step: number) => (
    <div className="sl"><input type="range" id={k} min={min} max={max} step={step} value={val(k) ?? min}
      onChange={(e) => save({ [k]: +e.target.value })} /><output>{val(k) != null ? FMT[k](val(k)) : ""}</output></div>
  );
  const toggle = (k: string) => (
    <Switch checked={k === "stt_keep" ? val(k) !== false : !!val(k)} onChange={(x) => save({ [k]: x })} />
  );

  // Speech recognition: where (a device that offers it, or Aurora itself) and Aurora's own hardware and model.
  const [stt, setStt] = useState<SttInfo | null>(null);
  const [model, setModel] = useState("");
  const modelFocus = useRef(false), sttAt = useRef(0);
  const fillStt = useCallback(async (force?: boolean) => {
    if (!auth.token || (!force && Date.now() - sttAt.current < 10000)) return;
    sttAt.current = Date.now();
    try {
      const r = await api<SttInfo>("stt", {});
      setStt(r);
      if (!modelFocus.current) setModel(r.settings.stt_model || "auto");
    } catch { /* next time */ }
  }, []);
  useEffect(() => {
    if (!active) return;
    void fillStt(true);
    const id = setInterval(() => void fillStt(), 2500);
    return () => clearInterval(id);
  }, [active, fillStt]);
  const sttSave = (p: Record<string, unknown>, wait: number) => { save(p); setTimeout(() => void fillStt(true), wait); };
  let whereOpts: [string, string][] = [], whereCur = "auto", sttState = "";
  if (stt) {
    whereCur = stt.settings.stt_where || "auto";
    whereOpts = [["auto", t("Automatic (on the graphics card if there is one)")], ["hub", `${t("On Aurora")} · ${stt.hub.label ? L(stt.hub.label) : t("preparing")}`],
      ...stt.devices.map((d) => [d.id, d.online ? `${d.name} · ${L(d.label)}` : t("{x} (off)", { x: `${d.name} · ${L(d.label)}` })] as [string, string])];
    if (!whereOpts.some((o) => o[0] === whereCur)) whereOpts.push([whereCur, t("{x} (missing)", { x: whereCur })]);
    const now = stt.order[0] === "hub" ? "Aurora" : (stt.devices.find((d) => d.id === stt.order[0]) || { name: stt.order[0] }).name;
    const hs = stt.hub.state === "loading" ? t("Aurora's model is loading")
      : stt.hub.state === "error" ? t("Aurora's model failed to load: {e}", { e: stt.hub.error || "" }) : "";
    sttState = (stt.order.length > 1 ? t("Now: {x} (Aurora if that fails)", { x: now }) : t("Now: {x}", { x: now })) + (hs ? " · " + hs : "");
  }

  // the room's speaker: any device with a speaker; "" = Aurora picks one that is not somebody's desk
  const rsCur = val("room_speaker") || "";
  const rsOpts: [string, string][] = [["", t("Automatic")], ...devices().filter((d) => d.speaks || d.id === rsCur)
    .map((d) => [d.id, d.name + (d.place ? ` (${d.place})` : "")] as [string, string])];

  // the vault: names only
  const [vault, setVault] = useState<Vault>({});
  const loadVault = useCallback(async () => { try { setVault(await api<Vault>("vault")); } catch { /* offline */ } }, []);
  useEffect(() => { if (active) void loadVault(); }, [active, loadVault]);
  const [zone, setZone] = useState("");
  const secrets = vault.secrets || [], zones = vault.zones || [];

  const [factor, setF] = useState(scale.factor);
  const [z, setZ] = useState(scale.z);
  useEffect(() => {
    const f = () => setZ(scale.z);
    addEventListener("aurora-scale", f);
    return () => removeEventListener("aurora-scale", f);
  }, []);

  return (
    <Frame title={<>{t("SETTINGS")} <Saved /></>}>
      <div className="scroll grp">
        <Group g="devices" title={t("DEVICES")} groups={groups}>
          <div className="setrow"><label>{t("Desk priority")}</label>{toggle("desk_priority")}</div>
          <div className="setrow"><label htmlFor="desk_idle_s">{t("Counts as at the desk")}</label>{slider("desk_idle_s", 30, 900, 30)}</div>
          <div className="setrow"><span>{t("Room speaker")}</span><Select value={rsCur} options={rsOpts} onChange={(x) => save({ room_speaker: x })} /></div>
          <div className="hint">{t("Each device's own audio settings are in Settings > Devices.")}</div>
        </Group>
        <Group g="stt" title={t("SPEECH RECOGNITION")} groups={groups}>
          <div className="setrow"><span>{t("Where")}</span>
            <Select value={whereCur} options={whereOpts.length ? whereOpts : [["auto", t("Automatic (on the graphics card if there is one)")]]}
              onChange={(x) => sttSave({ stt_where: x }, 800)} /></div>
          <div className="setrow"><span>{t("Aurora's hardware")}</span>
            <Select value={stt?.settings.stt_device || "auto"} options={[["auto", t("Automatic")], ["cuda", t("Graphics card")], ["cpu", t("Processor")]]}
              onChange={(x) => sttSave({ stt_device: x }, 1500)} /></div>
          <div className="setrow"><label htmlFor="stt_model">{t("Aurora's model")}</label>
            <input type="text" id="stt_model" list="stt_models" placeholder="auto" value={model}
              onFocus={() => { modelFocus.current = true; }}
              onChange={(e) => setModel(e.target.value)}
              onKeyDown={(e) => { if (e.key === "Enter") (e.target as HTMLInputElement).blur(); }}
              onBlur={() => {
                modelFocus.current = false;
                const m = model.trim() || "auto";
                if (m !== (stt?.settings.stt_model || "auto")) sttSave({ stt_model: m }, 1500);
              }} />
            <datalist id="stt_models">{["auto", "tiny", "base", "small", "medium", "large-v3-turbo"].map((m) => <option key={m} value={m} />)}</datalist></div>
          <div className="setrow"><label>{t("Keep commands (VOICE page)")}</label>{toggle("stt_keep")}</div>
          <div className="setrow"><label>{t("Hint names")}</label>{toggle("stt_hotwords")}</div>
          <div className="hint">{sttState}</div>
        </Group>
        {S?.camera ? (
          <Group g="camera" title={t("CAMERA")} groups={groups}>
            <div className="setrow"><label>{t("Voice assistant")}</label>{toggle("voice")}</div>
            <div className="setrow"><label>{t("Tracking")}</label>{toggle("tracking")}</div>
          </Group>
        ) : null}
        <Group g="chat" title={t("CHAT")} groups={groups}>
          <div className="setrow"><label htmlFor="history_min">{t("Memory")}</label>{slider("history_min", 5, 240, 5)}</div>
          <div className="setrow"><label htmlFor="confirm_s">{t("Confirmation wait")}</label>{slider("confirm_s", 10, 180, 10)}</div>
          <div className="setrow"><label htmlFor="nightly_at">{t("Nightly memory summary")}</label>
            <input type="time" id="nightly_at" value={val("nightly_at") || ""} onChange={(e) => save({ nightly_at: e.target.value })} /></div>
        </Group>
        <Group g="secrets" title={t("SECRETS")} n={secrets.length || ""} groups={groups}>
          {secrets.length ? secrets.map((s) => (
            <div className="vrow" key={s.name}><span className="n">{s.name}</span>
              <span className="k">{VKIND[s.kind] ? t(VKIND[s.kind]) : s.kind}</span>
              <span title={t("When tasks on the computer want to type this secret")}>
                <Select value={s.pc || "allow"} options={VPC.map(([k, n]) => [k, t(n)])} onChange={async (x) => {
                  try { const r = await api("adp/secret_policy", { name: s.name, policy: x }); if (r.ok) flashSaved(); } catch { /* offline */ }
                  void loadVault();
                }} /></span>
              <Sure label="DELETE" onYes={async () => {
                try { await api("vault", { op: "delete", name: s.name }); flashSaved(); } catch { /* offline */ }
                await loadVault();
              }} />
            </div>
          )) : <div className="empty">{t("NONE")}</div>}
        </Group>
        <Group g="zones" title={t("PRIVATE ZONES")} n={zones.length || ""} groups={groups}>
          {zones.length ? zones.map((zn) => (
            <div className="vrow" key={zn}><span className="n">{zn}</span>
              <button className="mini muted" onClick={async () => {
                try { await api("vault", { op: "zone_remove", name: zn }); flashSaved(); } catch { /* offline */ }
                void loadVault();
              }}>{t("REMOVE")}</button></div>
          )) : <div className="empty">{t("NONE")}</div>}
          <form className="zadd" autoComplete="off" onSubmit={async (e) => {
            e.preventDefault();
            const name = zone.trim(); if (!name) return;
            try { await api("vault", { op: "zone_add", name }); setZone(""); flashSaved(); } catch { toast(t("Could not reach Aurora."), true); }
            void loadVault();
          }}>
            <input type="text" placeholder={t("Person, chat or window name")} maxLength={60} value={zone} onChange={(e) => setZone(e.target.value)} />
            <button className="mini" type="submit">{t("ADD")}</button></form>
        </Group>
        <Group g="screen" title={t("THIS SCREEN")} groups={groups}>
          <div className="setrow"><label htmlFor="ui_scale">{t("Text size")}</label><div className="sl">
            <input type="range" id="ui_scale" min={0.6} max={1.6} step={0.1} value={factor}
              onChange={(e) => { const f = +e.target.value || 1; setF(f); setFactor(f); }} />
            <output>{`${factor.toFixed(1)}x · ${z.toFixed(1)}`}</output></div></div>
        </Group>
        <Group g="status" title={t("STATUS")} groups={groups}>
          <div className="setrow"><span>{t("Speech recognition")}</span><b>{S?.capabilities?.stt ? L(S.capabilities.stt) : "-"}</b></div>
          <div className="setrow"><span>{t("Wake word")}</span><b>{S?.wake_word || "-"}</b></div>
        </Group>
      </div>
    </Frame>
  );
}
