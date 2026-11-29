// The first-run wizard: Aurora (find, pair) -> this PC -> sound -> speech recognition -> voice -> capabilities.
import { useCallback, useEffect, useState, type ReactNode } from "react";

import { Button, Dot, Field, Modal, Select, Tile, useToast } from "@ui/components";
import { useT } from "@ui/i18n";

import { useApp } from "../App";
import { api, type Stt } from "../api";
import { code6, gpuText, linkError, repairHub } from "../util";

const STEPS = ["Aurora", "This PC", "Sound", "Speech recognition", "Voice", "Capabilities"];
type Setup = { open?: boolean; voice?: boolean; mic?: string; level?: number;
  audio: { inputs: string[]; default_in?: string; default_out?: string } };
type Hub = { name: string; addr: string };
// faster-whisper sizes (packages/stt SIZES): bigger hears better and needs more; a model of one's own stays as typed
const STT_MODELS: [string, string][] = [
  ["auto", "Automatic (the best this PC can run)"], ["large-v3-turbo", "large-v3-turbo · best, needs a graphics card"],
  ["large-v3", "large-v3 · very good, slow"], ["medium", "medium · good"], ["small", "small · fast, for the processor"],
  ["base", "base · faster, less accurate"], ["tiny", "tiny · fastest, least accurate"],
];

function StepAurora() {
  const t = useT();
  const toast = useToast();
  const { S, reload } = useApp();
  const a = S.adp;
  const [hubs, setHubs] = useState<Hub[] | null>(null);
  const [searching, setSearching] = useState(false);
  const [addr, setAddr] = useState("");
  const search = useCallback(async () => {
    setSearching(true);
    try { setHubs((await api<{ hubs?: Hub[] }>("/api/setup/find", {})).hubs || []); } catch { setHubs([]); }
    setSearching(false);
  }, []);
  useEffect(() => { if (hubs === null) void search(); }, [hubs, search]);
  const pair = async (where: string) => {
    const r = await api<{ error?: string }>("/api/adp/pair", { hub: where });
    if (r.error) toast(r.error, true);
    setTimeout(() => void reload(), 600);
  };

  if (a.state === "hub_changed")
    return <>
      <h2 className="wiz-h">{t("Aurora was set up again")}</h2>
      <div className="lead">{t("Aurora at {addr} no longer knows this PC: it was installed again, or it is another Aurora. Pair again: a code appears, approve it on Aurora's Devices page.", { addr: a.hub_addr || "" })}</div>
      <div className="actions" style={{ justifyContent: "flex-start" }}>
        <Button onClick={async () => { const e = await repairHub(); if (e) toast(e, true); setTimeout(() => void reload(), 600); }}>{t("Pair again")}</Button>
      </div>
    </>;
  if (a.state === "connected" || (a.state !== "unpaired" && a.state !== "pairing" && a.device_id))
    return <><h2 className="wiz-h">{t("Connected to Aurora")}</h2>
      <div className="lead">{a.hub || "Aurora"} · {a.hub_addr} · {t("this PC: {id}", { id: a.device_id || "" })}</div></>;
  if (a.state === "pairing" && a.code)
    return <>
      <h2 className="wiz-h">{t("Compare the code")}</h2>
      <div className="lead">{t("Approve the request with this code on Aurora's Settings › Devices page. If the code is different, do not approve.")}</div>
      <div className="bigcode">{code6(a.code)}</div>
      <div className="s">{t("Once approved, this step moves on by itself.")}</div>
      <div className="actions" style={{ justifyContent: "flex-start" }}>
        <Button kind="ghost" small onClick={async () => { await api("/api/adp/cancel", {}); setTimeout(() => void reload(), 400); }}>{t("Cancel")}</Button>
      </div>
    </>;
  return <>
    <h2 className="wiz-h">{t("Find Aurora")}</h2>
    <div className="lead">{t("This PC connects to the Aurora in your home; Aurora can use its screen, apps and sound.")}</div>
    {searching ? <div className="s">{t("Looking for Aurora on the network…")}</div>
      : hubs && hubs.length ? hubs.map((h) => (
        <button key={h.addr} className="btn ghost" style={{ display: "flex", alignItems: "center", gap: 12, width: "100%", textAlign: "left", marginBottom: 8 }}
          onClick={() => pair(h.addr)}>
          <Dot tone="ok" /><b>{h.name}</b><span className="path">{h.addr}</span><span style={{ marginLeft: "auto" }}>{t("Connect")}</span>
        </button>))
      : <div className="s">{t("Aurora was not found on the network. You can type its address.")}</div>}
    {a.error ? <div className="result err">{linkError(a.error)}</div> : null}
    <div className="actions" style={{ justifyContent: "flex-start" }}>
      <input type="text" style={{ flex: 1 }} placeholder={t("Address (e.g. 192.168.1.10)")} value={addr} onChange={(e) => setAddr(e.target.value)} />
      <Button kind="ghost" onClick={() => (addr.trim() ? pair(addr.trim()) : undefined)}>{t("Connect")}</Button>
      <Button kind="ghost" disabled={searching} onClick={search}>{t("Search again")}</Button>
    </div>
  </>;
}

export default function Wizard({ start, onClose }: { start: number; onClose: () => void }) {
  const t = useT();
  const toast = useToast();
  const { S, reload } = useApp();
  const [step, setStep] = useState(start);
  const [setup, setSetup] = useState<Setup | null>(null);
  const [pc, setPc] = useState({ name: S.config.name || "", place: S.config.place || "", primary: !!S.config.primary });
  const [stt, setStt] = useState(S.stt ? { ...S.stt.cfg } : null);
  const [voiceOn, setVoiceOn] = useState(!!S.tts?.cuda && !S.tts?.engines.some((e) => e.installed));
  const [voiceAccept, setVoiceAccept] = useState(false);
  const a = S.adp;
  const paired = a.state === "connected" || (!!a.device_id && a.state !== "unpaired" && a.state !== "pairing" && a.state !== "hub_changed");

  // step 1 follows the pairing (the code appears, then the hub approves); step 3 shows the microphone level
  useEffect(() => {
    if (step === 0) { const id = window.setInterval(() => void reload(), 1500); return () => window.clearInterval(id); }
    if (step === 2) {
      const tick = () => api<Setup>("/api/setup").then(setSetup).catch(() => {});
      void tick();
      const id = window.setInterval(tick, 300);
      return () => window.clearInterval(id);
    }
    return undefined;
  }, [step, reload]);

  const close = (done: boolean) => {
    if (done) void api("/api/setup/done", { done: true }).then(() => toast(t("Setup done")));
    onClose();
  };
  const next = async () => {
    if (step === 1) {
      const r = await api<{ error?: string }>("/api/config", pc);
      if (r.error) return toast(r.error, true);
    }
    if (step === 3 && stt) await api<{ stt?: Stt }>("/api/stt", { ...stt, model: stt.model.trim() || "auto" });
    if (step === 4 && voiceOn && S.tts && !S.tts.engines.some((e) => e.installed)) {
      const e = S.tts.engines.find((x) => x.default) || S.tts.engines[0];
      if (e.accept && !voiceAccept) return toast(t("Accept the licence first, or turn the voice off"), true);
      const r = await api<{ error?: string }>("/api/tts", { install: e.id, accept: voiceAccept });
      if (r.error) return toast(r.error, true);
      toast(t("{e} is installing in the background; see the Voice page", { e: e.name }));
    }
    if (step === STEPS.length - 1) return close(true);
    await reload();
    setStep(step + 1);
  };

  let body: ReactNode;
  if (step === 0) body = <StepAurora />;
  else if (step === 1) body = <>
    <h2 className="wiz-h">{t("This PC")}</h2>
    <div className="lead">{t("Aurora calls this PC by this name (\"open it on the desktop\", \"the PC in the study\").")}</div>
    <div className="grid">
      <Field label={t("Display name")}><input type="text" value={pc.name} onChange={(e) => setPc({ ...pc, name: e.target.value })} /></Field>
      <Field label={t("Location")}><input type="text" value={pc.place} placeholder={t("e.g. Study")} onChange={(e) => setPc({ ...pc, place: e.target.value })} /></Field>
    </div>
    <label className="c" style={{ marginTop: 14 }}><input type="checkbox" checked={pc.primary} onChange={(e) => setPc({ ...pc, primary: e.target.checked })} />
      {" "}{t("Main PC (with several PCs, jobs come to this one first)")}</label>
  </>;
  else if (step === 2) body = !setup ? <><h2 className="wiz-h">{t("Sound")}</h2><div className="s">{t("Reading the devices…")}</div></>
    : !setup.voice ? <><h2 className="wiz-h">{t("Sound")}</h2><div className="lead">{t("The voice assistant is off on this PC; Aurora does not listen or speak here.")}</div></>
    : <>
      <h2 className="wiz-h">{t("Sound")}</h2>
      <div className="lead">{t("The wake word and commands are heard through this microphone. The bar should move when you speak.")}</div>
      <Field label={t("Microphone")}>
        <Select value={setup.mic || ""} onChange={(v) => api("/api/setup/mic", { mic: v }).then(() => toast(t("Microphone changed")))}
          options={[["", `${t("Windows default")}${setup.audio.default_in ? ` (${setup.audio.default_in})` : ""}`],
            ...setup.audio.inputs.map((n): [string, string] => [n, n])]} />
      </Field>
      <div className="meter"><i style={{ width: `${setup.level != null ? Math.max(0, Math.min(100, (setup.level + 70) * 1.6)) : 0}%` }} /></div>
      <div className="s" style={{ marginTop: 18 }}>{t("Speaker: {x} (changed in the Windows sound settings)", { x: setup.audio.default_out || t("Windows default") })}</div>
      <div className="actions" style={{ justifyContent: "flex-start" }}><Button kind="ghost" onClick={() => api("/api/setup/test_sound", {})}>{t("Test the sound")}</Button></div>
    </>;
  else if (step === 3) body = !S.stt || !stt
    ? <><h2 className="wiz-h">{t("Speech recognition")}</h2><div className="lead">{t("Speech recognition is not installed on this PC; your speech is turned into text on Aurora.")}</div></>
    : <>
      <h2 className="wiz-h">{t("Speech recognition")}</h2>
      <div className="lead">{t("Speech is turned into text on this PC. With a graphics card a sentence takes under half a second.")}</div>
      <div style={{ marginBottom: 14 }}><Tile k={t("Graphics card")} v={<span style={{ fontSize: 16 }}>{gpuText(S.stt, "No graphics card found")}</span>}
        s={S.stt.state === "ready" ? t("Ready: {x}", { x: S.stt.label }) : S.stt.state === "loading" ? t("Loading: {m} (downloaded the first time)", { m: S.stt.model || "" })
          : S.stt.state === "error" ? t("Could not load: {e}", { e: S.stt.error || "" }) : t("Off")} /></div>
      <div className="grid">
        <div className="f"><span>{t("Hardware")}</span><Select value={stt.device} onChange={(v) => setStt({ ...stt, device: v })}
          options={[["auto", t("Automatic (use the graphics card if there is one)")], ["cuda", t("Use the graphics card")], ["cpu", t("Use the processor")]]} /></div>
        <div className="f"><span>{t("Model")}</span><Select value={stt.model || "auto"} onChange={(v) => setStt({ ...stt, model: v })}
          options={[...STT_MODELS.map(([v, l]) => [v, t(l)] as [string, string]),
            ...(STT_MODELS.some(([v]) => v === (stt.model || "auto")) ? [] : [[stt.model, stt.model] as [string, string]])]} /></div>
      </div>
      <label className="c" style={{ marginTop: 14 }}><input type="checkbox" checked={stt.offer} onChange={(e) => setStt({ ...stt, offer: e.target.checked })} />
        {" "}{t("Do speech recognition for Aurora's other devices too (camera, phone)")}</label>
    </>;
  else if (step === 4) {
    const e = S.tts?.engines.find((x) => x.default) || S.tts?.engines[0];
    const has = S.tts?.engines.find((x) => x.installed);
    body = <>
      <h2 className="wiz-h">{t("Voice")}</h2>
      {!S.tts || !e ? <div className="lead">{t("The voice is not available in this version.")}</div>
        : has ? <div className="lead">{t("{e} is installed. Voices are chosen on the Voice page.", { e: has.name })}</div>
        : <>
          <div className="lead">{t("Aurora can speak with a more natural voice made on this PC's graphics card. When the PC is off, Piper on the hub speaks.")}</div>
          <div style={{ marginBottom: 14 }}><Tile k={t("Graphics card")} v={<span style={{ fontSize: 16 }}>{S.tts.gpu || t("No graphics card found")}</span>}
            s={S.tts.cuda ? t("{e} needs {n} GB; download {d}", { e: e.name, n: (e.vram_mb / 1024).toFixed(1), d: e.download }) : t("Without a graphics card it is too slow: Piper on the hub speaks")} /></div>
          <label className="c"><input type="checkbox" checked={voiceOn} disabled={!S.tts.cuda} onChange={(x) => setVoiceOn(x.target.checked)} />
            {" "}{t("Install {e} now (in the background)", { e: e.name })}</label>
          {voiceOn && e.accept ? <label className="c" style={{ marginTop: 10 }}><input type="checkbox" checked={voiceAccept} onChange={(x) => setVoiceAccept(x.target.checked)} />
            {" "}{t("I accept its licence:")} <a href={e.license_url} target="_blank" rel="noreferrer">{t(e.license)}</a></label> : null}
          <div className="s" style={{ marginTop: 14 }}>{t("You can listen to the voices and pick one on the Voice page, even before it is installed.")}</div>
        </>}
    </>;
  } else {
    const on = S.capabilities.filter((c) => c.on).length, run = S.plugins.filter((p) => p.enabled && p.state === "running").length;
    body = <>
      <h2 className="wiz-h">{t("Capabilities")}</h2>
      <div className="lead">{t("What Aurora can do on this PC: see the screen, click, open apps, shut down or sleep…")}</div>
      <div className="tiles">
        <Tile k={t("Capabilities on")} v={`${on} / ${S.capabilities.length}`} />
        <Tile k={t("Plugins running")} v={`${run} / ${S.plugins.length}`} />
      </div>
      <div className="s" style={{ marginTop: 14 }}>{t("You can turn each on or off on the Capabilities and Plugins pages; they also show on the device card in Aurora.")}</div>
    </>;
  }

  return (
    <Modal width={640} onClose={() => close(false)}
      head={<div className="steps" style={{ margin: 0 }}>{STEPS.map((s, i) => <span key={s} className={i <= step ? "on" : ""} />)}</div>}
      foot={<>
        <Button kind="ghost" onClick={() => setStep(Math.max(0, step - 1))} style={{ visibility: step ? "visible" : "hidden" }}>{t("Back")}</Button>
        <span style={{ flex: 1 }} />
        <Button kind="ghost" onClick={() => close(false)}>{t("Later")}</Button>
        <Button onClick={next} disabled={step === 0 && !paired}>{t(step === STEPS.length - 1 ? "Finish" : "Next")}</Button>
      </>}>
      <div style={{ paddingTop: 16 }}>{body}</div>
    </Modal>
  );
}
