import { useCallback, useEffect, useState } from "react";

import { Button, Dot, Hero, Field, H2, List, Page, Pill, Row, Select, Switch, useToast } from "@ui/components";
import { useT } from "@ui/i18n";

import { useApp } from "../App";
import { api } from "../api";
import { ADP_STATE, code6, linkError, repairHub } from "../util";

// ---------------------------------------------------------------------------------------------- pairing (ADP)

function AdpBlock() {
  const t = useT();
  const toast = useToast();
  const { S, reload } = useApp();
  const a = S.adp;
  const [hub, setHub] = useState(S.config.adp_hub || "");
  const [ask, setAsk] = useState(false);

  // while pairing, the code and the approval show within a second or two
  const follow = useCallback(async () => {
    for (let i = 0; i < 400; i++) {
      const s = await reload();
      if (s.adp.state !== "pairing" && s.adp.state !== "connecting") return;
      await new Promise((ok) => setTimeout(ok, 1500));
    }
  }, [reload]);

  if (a.state === "unpaired" || (a.state === "pairing" && !a.code)) {
    const pair = async () => {
      if (!hub.trim()) return toast(t("Type the hub's address"), true);
      const r = await api<{ error?: string }>("/api/adp/pair", { hub: hub.trim() });
      if (r.error) toast(r.error, true);
      await follow();
    };
    return (
      <div className="tile">
        <div className="t" style={{ fontWeight: 600 }}>{t("Connect to Aurora")}</div>
        <div className="s" style={{ margin: "6px 0 12px" }}>
          {t("Type the hub's address (e.g. 192.168.1.4 or aurora.local). A code appears; approve it when you see the same code on Aurora's Devices page.")}
        </div>
        {a.error ? <div className="result err">{a.error}</div> : null}
        <div className="actions" style={{ marginTop: 0 }}>
          <input type="text" style={{ flex: 1 }} placeholder={t("Aurora's address (example: 192.168.1.10)")} value={hub}
            onChange={(e) => setHub(e.target.value)} onKeyDown={(e) => e.key === "Enter" && void pair()} />
          <Button onClick={pair} disabled={a.state === "pairing"}>{t(a.state === "pairing" ? "Connecting…" : "Pair")}</Button>
        </div>
      </div>
    );
  }
  if (a.state === "hub_changed") {
    const again = async () => { const e = await repairHub(); if (e) toast(e, true); await follow(); };
    return (
      <div className="tile">
        <div className="t" style={{ fontWeight: 600 }}>{t("Aurora was set up again")}</div>
        <div className="s" style={{ margin: "6px 0 12px" }}>
          {t("Aurora at {addr} no longer knows this PC: it was installed again, or it is another Aurora. Pair again: a code appears, approve it on Aurora's Devices page.", { addr: a.hub_addr || "" })}
        </div>
        <div className="actions" style={{ marginTop: 0 }}><Button onClick={again}>{t("Pair again")}</Button></div>
      </div>
    );
  }
  if (a.state === "pairing") {
    return (
      <div className="tile">
        <div className="t" style={{ fontWeight: 600 }}>{t("Pairing code")}</div>
        <div className="bigcode">{code6(a.code)}</div>
        <div className="s">{t("If you see the same code on Aurora's Devices page, press \"Codes match, approve\". If the code is different, do not approve.")}</div>
        <div className="actions"><Button kind="ghost" onClick={async () => { await api("/api/adp/cancel", {}); await reload(); }}>{t("Cancel")}</Button></div>
      </div>
    );
  }
  const au = a.aurora || {};
  const prefs = Object.keys(au).length ? [
    [au.listen !== false, t(au.listen === false ? "listening off" : "listening on")],
    [au.speak !== false, t(au.speak === false ? "speaking here off" : "speaking here on")],
    ...(au.language ? [[true, `${t("language")} ${au.language}`]] : []),
    ...(au.wake_word ? [[true, `${t("wake word")} ${au.wake_word}`]] : []),
  ] as [boolean, string][] : [];
  const unpair = async () => {
    setAsk(false);
    const r = await api<{ ok?: boolean; error?: string }>("/api/adp/unpair", {});
    toast(r.ok ? t("Pairing removed") : r.error || "", !r.ok);
    await reload();
  };
  return (
    <Hero
      hi={<>{t(ADP_STATE[a.state] || a.state)}: <span className="g">{a.hub}</span></>}
      say={<>{a.hub_addr ? <span className="path">{a.hub_addr}</span> : null} · {t("Device id {id}", { id: a.device_id || "" })}
        {a.error && a.state !== "connected" ? ` · ${linkError(a.error)}` : ""}</>}
      chips={prefs.length ? <>
        {prefs.map(([ok, x]) => <span key={x} className="chip"><Dot tone={ok ? "ok" : ""} />{x}</span>)}
        <span className="chip" style={{ color: "var(--faint)" }}>{t("changed in Aurora")}</span>
      </> : null}
      actions={ask ? <><span className="confirm">{t("Remove the pairing on both sides?")}</span>
        <Button kind="ghost" onClick={() => setAsk(false)}>{t("Cancel")}</Button><Button kind="danger" onClick={unpair}>{t("Remove")}</Button></>
        : <Button kind="ghost" onClick={() => setAsk(true)}>{t("Remove pairing")}</Button>}
    />
  );
}

// ---------------------------------------------------------------------------------------------- this PC

function ThisPc() {
  const t = useT();
  const toast = useToast();
  const { S, reload } = useApp();
  const fresh = () => ({ name: S.config.name || "", place: S.config.place || "", primary: !!S.config.primary });
  const [f, setF] = useState(fresh);
  const [dirty, setDirty] = useState(false);
  useEffect(() => { if (!dirty) setF(fresh()); }, [S.config]);   // eslint-disable-line react-hooks/exhaustive-deps
  const edit = (patch: Partial<typeof f>) => { setF({ ...f, ...patch }); setDirty(true); };
  const save = async () => {
    const r = await api<{ ok?: boolean; error?: string }>("/api/config", { name: f.name.trim(), place: f.place.trim(), primary: f.primary });
    setDirty(false);
    toast(r.ok ? t("Saved") : r.error || "", !r.ok);
    await reload();
  };
  return (
    <div className="tile">
      <div className="grid">
        <Field label={t("Display name")}><input type="text" value={f.name} onChange={(e) => edit({ name: e.target.value })} /></Field>
        <Field label={t("Location")}><input type="text" value={f.place} placeholder={t("e.g. Study")} onChange={(e) => edit({ place: e.target.value })} /></Field>
      </div>
      <label className="c" style={{ marginTop: 14 }}>
        <input type="checkbox" checked={f.primary} onChange={(e) => edit({ primary: e.target.checked })} /> {t("Main PC")}
      </label>
      <div className="actions">
        {dirty ? <span className="note">{t("Not saved")}</span> : null}
        <Button kind="ghost" disabled={!dirty} onClick={() => { setF(fresh()); setDirty(false); }}>{t("Cancel")}</Button>
        <Button disabled={!dirty} onClick={save}>{t("Save")}</Button>
      </div>
    </div>
  );
}

/** This page's own language; Aurora's language and model stay in Aurora's settings. */
function Interface() {
  const t = useT();
  const toast = useToast();
  const { S, reload } = useApp();
  const ui = S.ui;
  if (!ui) return null;
  const set = async (v: string) => {
    const r = await api<{ ok?: boolean; error?: string }>("/api/config", { ui_language: v });
    if (!r.ok) return toast(r.error || "", true);
    await reload();               // the new pack comes with the state: the page changes language at once
  };
  return (
    <List>
      <Row title={t("Interface language")} sub={t("Only this page's own language. Aurora's language, its model and its voice are set in Aurora's settings.")}>
        <Select value={ui.choice || ""} onChange={set} options={[["", t("Same as Aurora")], ...Object.entries(ui.languages || {})]} />
      </Row>
    </List>
  );
}

// ---------------------------------------------------------------------------------------------- remote wake

type Wol = { on?: boolean; ready?: boolean; checking?: boolean; error?: string; adapter?: { description?: string; name?: string; mac?: string };
  checks?: { title: string; ok: boolean; fix?: boolean }[]; manual?: string[] };

function RemoteWake() {
  const t = useT();
  const toast = useToast();
  const { S, reload } = useApp();
  const [w, setW] = useState<Wol | null>(null);
  const load = useCallback(async (fresh = false) => {
    const r = await api<Wol>(`/api/wol${fresh ? "?fresh=1" : ""}`);
    setW(r);
    if (r.checking) setTimeout(() => void load(false), 1500);
  }, []);
  const wakeOn = !!(S.capabilities.find((x) => x.id === "wake") || { on: false }).on;
  useEffect(() => { void load(false); }, [load, wakeOn]);
  if (!w) return <div className="tile"><div className="result">{t("Checking")}</div></div>;
  const checks = w.checks || [];
  const fixable = checks.some((c) => !c.ok && c.fix);
  const state = w.checking ? t("Checking") : w.error ? w.error : w.ready ? t("Ready") : t("Some settings are missing");
  const toggle = async (on: boolean) => {
    const r = await api<{ ok?: boolean; error?: string }>("/api/capability", { id: "wake", on });
    if (!r.ok) toast(r.error || "", true);
    await reload();
  };
  const fix = async () => {
    toast(t("Windows will ask for permission"));
    const r = await api<Wol>("/api/wol/fix", {});
    setW(r);
    toast(t(r.ready ? "Remote wake is set up" : "Some settings could not be made"), !r.ready);
  };
  return (
    <List>
      <Row title={t("Let the hub turn this PC on when it is off")}
        sub={`${state}${w.adapter ? ` · ${w.adapter.description || w.adapter.name} · ${w.adapter.mac || ""}` : ""}`}>
        <Switch checked={!!w.on} onChange={toggle} />
      </Row>
      {checks.map((c) => (
        <Row key={c.title} icon={<Dot tone={c.ok ? "ok" : "bad"} />} title={t(c.title)}>
          <Pill tone={c.ok ? "ok" : ""}>{t(c.ok ? "OK" : c.fix ? "Can be set automatically" : "Manual")}</Pill>
        </Row>
      ))}
      {(w.manual || []).map((m) => <Row key={m} icon={<Dot />} title={t(m)}><Pill>{t("Manual")}</Pill></Row>)}
      <div className="row" style={{ justifyContent: "flex-end" }}>
        <Button kind="ghost" disabled={w.checking} onClick={() => load(true)}>{t("Check again")}</Button>
        {fixable ? <Button onClick={fix}>{t("Set automatically")}</Button> : null}
      </div>
    </List>
  );
}

// ---------------------------------------------------------------------------------------------- elevated rights

type Elev = { helper?: boolean; granted?: Record<string, boolean>; autologon?: boolean; autologon_user?: string; unlock?: boolean;
  chrome?: boolean; chrome_wanted?: boolean; chrome_found?: boolean; approve?: boolean; elevate_policy?: string; secret?: string;
  secrets?: string[]; error?: string };

function Elevated() {
  const t = useT();
  const toast = useToast();
  const [e, setE] = useState<Elev | null>(null);
  const [busy, setBusy] = useState(false);
  const [secret, setSecret] = useState("");
  useEffect(() => { void api<Elev>("/api/elevated").then((r) => { setE(r); setSecret(r.secret || (r.secrets || [])[0] || ""); }); }, []);
  if (!e) return <div className="tile"><div className="result">{t("Checking")}</div></div>;

  // the two the elevated helper does: installed with the app, linked to this hub, allowed on Aurora's card
  const helperSub = (key: "unlock" | "approve", text: string) =>
    !e.helper ? t("The administrator helper is not installed (the installer installs it)")
      : e[key] && !(e.granted || {})[key] ? t("Allow it on this PC's card on Aurora's Devices page") : t(text);
  const set = async (key: string, on: boolean, value = "") => {
    setBusy(true);
    if (key === "autologon" && on) toast(t("The Windows password will be checked once"));
    else if (key === "elevate_policy") { if (value !== "never") toast(t("If this loosens it, Aurora will ask for spoken approval")); }
    else if (key !== "chrome") toast(t("Windows will ask for permission"));
    const r = await api<Elev>("/api/elevated", { key, on, secret: key === "autologon" ? secret : value });
    setE(r); setBusy(false);
    toast(r.error ? r.error : key === "chrome" && on && !r.chrome ? t("Applied when Chrome closes") : t("Setting saved"), !!r.error);
  };
  const secrets = e.secrets || [];
  return (
    <List>
      <Row title={t("Sign in by itself when Aurora turns the PC on")} sub={e.autologon
        ? t("Turned on by hand, it waits at the lock screen · {u}", { u: e.autologon_user || "" })
        : t("Uses the Windows password from the vault; a PIN is not enough")}>
        {e.autologon ? null : secrets.length
          ? <Select value={secret} disabled={busy} onChange={setSecret} options={secrets.map((s) => [s, s])} />
          : <Pill tone="warn">{t("Nothing in the vault")}</Pill>}
        <Switch checked={!!e.autologon} disabled={busy} onChange={(v) => set("autologon", v)} />
      </Row>
      <Row title={t("Let Aurora unlock the lock screen")}
        sub={helperSub("unlock", "Unlocks on a hub command without asking for the password; while on, the lock protects less")}>
        <Switch checked={!!e.unlock} disabled={busy} onChange={(v) => set("unlock", v)} />
      </Row>
      <Row title={t("Let Chrome fill saved passwords without asking for the PIN")}
        sub={!e.chrome_found ? t("Chrome not found") : e.chrome_wanted && !e.chrome ? t("Applied when Chrome closes") : ""}>
        <Switch checked={!!e.chrome_wanted} disabled={busy} onChange={(v) => set("chrome", v)} />
      </Row>
      <Row title={t("Press Yes on the administrator prompt")} sub={helperSub("approve", "When a task wants Yes on the Windows administrator prompt")}>
        <Switch checked={!!e.approve} disabled={busy} onChange={(v) => set("approve", v)} />
      </Row>
      {e.approve && e.elevate_policy ? (
        <Row title={t("Before administrator approval")} sub={t("To loosen it Aurora asks for spoken approval; tightening happens at once")}>
          <Select value={e.elevate_policy} disabled={busy} onChange={(v) => set("elevate_policy", true, v)}
            options={[["ask", t("Ask me first")], ["allow", t("Approve without asking")], ["never", t("Never")]]} />
        </Row>
      ) : null}
      {e.error ? <div className="row"><span className="err">{e.error}</span></div> : null}
    </List>
  );
}

export default function Connection() {
  const t = useT();
  const { openWizard } = useApp();
  return (
    <Page title={t("Connection")} desc={t("The link to Aurora and what this PC allows.")} actions={<Button kind="ghost" small onClick={() => openWizard(0)}>{t("Setup wizard")}</Button>}>
      <AdpBlock />
      <div className="cols" style={{ marginTop: 26 }}>
        <div><H2>{t("This PC")}</H2><ThisPc /></div>
        <div><H2>{t("Interface")}</H2><Interface /></div>
        <div><H2>{t("Remote wake")}</H2><RemoteWake /></div>
        <div><H2>{t("Elevated rights")}</H2><Elevated /></div>
      </div>
    </Page>
  );
}
