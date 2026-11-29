// Voice (Settings > Voice): how Aurora hears and speaks: the wake word, speech recognition and the voice of its
// replies, and which device does each.
import { useEffect, useRef, useState } from "react";

import { Info, Page, Select, Switch, useToast } from "@ui/components";
import { Icon } from "@ui/icons";
import { tr, useT } from "@ui/i18n";

import { useApp } from "../App";
import { call, tx } from "../api";
import { KSelect, LSelect } from "../fields";
import { TtsBox, usePcApply } from "./Tts";

// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Any = any;

const WAKE_FMT: Record<string, string> = { openwakeword: "Aurora PC", openwakeword_tflite: "Cameras", micro: "ESP32 satellites" };
const wkChip = (dot: string, text: string) => <span className="chip" key={text}><span className={`dot ${dot}`} /><span>{text}</span></span>;

function WakeDevices() {
  const t = useT();
  const a = useApp();
  const [busy, setBusy] = useState<Set<string>>(new Set());
  if (!a.voice) return <div className="list" style={{ marginTop: 16 }}><div className="row"><div className="grow s">{a.voiceErr || t("Loading")}</div></div></div>;
  const devs: Any[] = a.voice.wake.devices || [];
  return (
    <div className="list" style={{ marginTop: 16 }}>
      {devs.length ? devs.map((d) => (
        <div className="row" key={d.id}><span className="ico"><Icon name={["pc", "camera", "satellite", "phone"].includes(d.kind) ? d.kind : "devices"} /></span>
          <div className="grow"><div className="t">{d.name}{d.place ? <> <span className="s">· {d.place}</span></> : null}</div>
            <div className="s">{t(!d.online ? "Off now" : d.mic ? "Listening for the wake word" : "Not listening")}</div>
            {d.support === "missing" ? <div className="s" style={{ color: "var(--bad)" }}>{t("No model of this wake word for this device: it keeps its old word.")}</div> : null}</div>
          <Switch checked={!!d.mic} disabled={!d.online || busy.has(d.id)} onChange={async (on) => {
            setBusy((b) => new Set(b).add(d.id));
            await call("/api/hub/mic", { id: d.id, on }).catch(() => {});
            setTimeout(() => { a.loadVoice().catch(() => {}).finally(() => setBusy((b) => { const n = new Set(b); n.delete(d.id); return n; })); }, 1500);
          }} />
        </div>))
        : <div className="row"><div className="grow s">{t("No device with a microphone yet.")}</div></div>}
    </div>
  );
}

function WakeForm() {
  const t = useT();
  const a = useApp();
  const toast = useToast();
  const [name, setName] = useState("");
  const [label, setLabel] = useState("");
  const [busy, setBusy] = useState(false);
  const files = useRef<Record<string, HTMLInputElement | null>>({});
  const slot = (id: string, text: string, accept: string) =>
    <label className="f" key={id}>{t(text)}<input type="file" accept={accept} ref={(el) => { files.current[id] = el; }} /></label>;
  const save = async () => {
    const nm = name.trim().toLowerCase();
    const read = (id: string) => new Promise<string | null>((ok, bad) => {
      const f = files.current[id]?.files?.[0]; if (!f) return ok(null);
      const r = new FileReader(); r.onload = () => ok(r.result as string); r.onerror = bad; r.readAsDataURL(f);
    });
    const want: Record<string, string> = { wwOnnx: `${nm}.onnx`, wwTflite: `${nm}.tflite`, wwMicro: `${nm}_micro.tflite`, wwMicroJson: `${nm}_micro.json` };
    const out: Record<string, string> = {};
    for (const [id, fname] of Object.entries(want)) { const d = await read(id); if (d) out[fname] = d; }
    if (!Object.keys(out).length) return toast(t("Choose at least one model file"), true);
    const kinds: Record<string, unknown> = { openwakeword: out[want.wwOnnx], openwakeword_tflite: out[want.wwTflite], micro: out[want.wwMicro] && out[want.wwMicroJson] };
    const lack = Object.keys(kinds).filter((k) => !kinds[k]).map((k) => t(WAKE_FMT[k]));
    if (lack.length && !confirm(t("This word will not work on: {list}. Those devices keep their old word. Add it anyway?", { list: lack.join(", ") }))) return;
    setBusy(true);
    const r = await call("/api/hub/wakewords", { name: nm, label: label.trim(), files: out }).catch((e) => ({ error: String(e) }));
    setBusy(false);
    if (r.error) return toast(tx(r.error), true);
    a.overlay(null); toast(t("Wake word added"));
    await a.refreshWakes();
  };
  return (
    <>
      <p style={{ fontSize: 18, fontWeight: 600, margin: "0 0 6px" }}>{t("Add a wake word")}</p>
      <p className="hint" style={{ margin: "0 0 14px" }}>{t("The files your training made (tutorials/wake-word). None is required, but a device whose kind is missing will not hear the word.")}</p>
      <div className="grid" style={{ textAlign: "left", gridTemplateColumns: "1fr" }}>
        <label className="f">{t("Name")}<input type="text" value={name} placeholder="hey_nova" onChange={(e) => setName(e.target.value)} /><span className="s">{t("lowercase letters, digits and _")}</span></label>
        <label className="f">{t("Shown as")}<input type="text" value={label} placeholder="Hey Nova" onChange={(e) => setLabel(e.target.value)} /></label>
        {slot("wwOnnx", "Aurora PC: openWakeWord model (.onnx)", ".onnx")}
        {slot("wwTflite", "Cameras: openWakeWord model (.tflite)", ".tflite")}
        {slot("wwMicro", "ESP32 satellites: microWakeWord model (.tflite)", ".tflite")}
        {slot("wwMicroJson", "ESP32 satellites: its manifest (.json)", ".json")}
      </div>
      <div className="actions"><button className="btn ghost" onClick={() => a.overlay(null)}>{t("Cancel")}</button>
        <button className="btn" disabled={busy} onClick={() => void save()}>{t("Add")}</button></div>
    </>
  );
}

function WakeWords() {
  const t = useT();
  const a = useApp();
  const toast = useToast();
  if (!a.voice) return <div className="list" />;
  const cat: Any[] = a.voice.wake.catalog || [];
  const remove = async (name: string) => {
    if (!confirm(t("Remove this wake word from the hub?"))) return;
    const r = await call("/api/hub/wakewords/remove", { name }).catch((err) => ({ error: String(err) }));
    if (r.error) return toast(tx(r.error), true);
    await a.refreshWakes();
  };
  return (
    <div className="list">
      {cat.map((w) => (
        <div className="row" key={w.name}>
          <div className="grow"><div className="t">{w.label}{w.source === "own" ? <> <span className="s">· {t("in development")}</span></> : null}{w.name === a.voice.wake.word ? <> <span className="s">· {t("in use")}</span></> : null}</div>
            <div className="chips">{w.source === "ready" ? <span className="s">{t("Ready model: built into the devices that have it")}</span>
              : Object.keys(WAKE_FMT).map((f) => wkChip(w.formats.includes(f) ? "ok" : "bad", t(WAKE_FMT[f])))}</div></div>
          {w.source === "added" && w.name !== a.voice.wake.word ? <button className="btn ghost sm" onClick={() => void remove(w.name)}>{t("Remove")}</button> : null}
        </div>))}
    </div>
  );
}

/** The hub's model: the sizes in a list; "another model" opens a field for a Hugging Face repository or a folder. */
function SttModel({ models }: { models: string[] }) {
  const t = useT();
  const a = useApp();
  const cur = a.lval("stt_model");
  const [own, setOwn] = useState(!models.includes(a.lbase("stt_model")));
  const [text, setText] = useState(own ? a.lbase("stt_model") : "");
  const ref = useRef<HTMLInputElement>(null);
  useEffect(() => { if (own && document.activeElement?.closest(".dd-menu, .dd-btn")) ref.current?.focus(); }, [own]);
  return (
    <div className="f"><span>{t("The hub's model")}</span>
      <Select value={own ? "__own" : cur} onChange={(v) => {
        const o = v === "__own";
        setOwn(o);
        a.lset("stt_model", o ? text.trim() || "auto" : v);
        if (o) setTimeout(() => ref.current?.focus(), 0);
      }} options={[...models.map((m) => [m, m === "auto" ? t("Automatic (by the hardware)") : m] as [string, string]), ["__own", t("Another model…")]]} />
      {own ? <input ref={ref} type="text" value={text} placeholder="Systran/faster-whisper-medium · /state/models/my-model"
        onChange={(e) => { setText(e.target.value); a.lset("stt_model", e.target.value.trim() || "auto"); }} /> : null}
      <span className="s">{t(own ? "A Hugging Face repository or a folder with a model" : "Larger is more accurate and slower")}</span>
    </div>
  );
}

function SttBox() {
  const t = useT();
  const a = useApp();
  const apply = usePcApply();
  if (!a.voice) return <div className="panel"><div className="note">{a.voiceErr || t("Loading")}</div></div>;
  const s = a.voice.stt;
  const eng = a.lval("stt_engine");
  const wheres: [string, string][] = [["auto", t("Automatic: a PC's graphics card while it is on, else the hub")],
    ...s.devices.map((d: Any) => [d.id, `${d.name} · ${d.label || ""}${d.online ? "" : " · " + tr("off now")}`] as [string, string]),
    ["hub", t("Only the hub")]];
  const engines: [string, string][] = [["auto", t("Automatic")], ...s.engines.map((e: Any) =>
    [e.id, `${e.name}${e.available ? "" : " · " + tr("not available")}${e.own ? " · " + tr("yours") : ""}`] as [string, string])];
  const cur = s.engines.find((e: Any) => e.id === (eng === "auto" ? s.hub.engine : eng)) || {};
  const models: string[] = cur.models || [];
  const pcs = (a.voice.pcs || []).filter((p: Any) => p.status && p.status.stt);
  return (
    <div className="panel">
      <div className="grid">
        <LSelect k="stt_where" label={t("Where")} options={wheres} sub={<span className="s">{t("Now: {x}", { x: tx(s.label || "") })}</span>} />
        <LSelect k="stt_engine" label={t("The hub's engine")} options={engines}
          sub={<span className="s">{cur.note ? tx(cur.note) : ""}{s.hub.state ? " · " + tx(s.hub.state) : ""}</span>} />
        {models.length ? <SttModel key={cur.id} models={models} /> : null}
        {models.length ? <LSelect k="stt_device" label={t("The hub's hardware")}
          options={[["auto", t("Automatic")], ["cpu", t("Processor")], ["cuda", t("Graphics card")]]} /> : null}
      </div>
      {pcs.length ? <>
        <div className="eng-h" style={{ marginTop: 18 }}>{t("On the PCs")}</div>
        <div className="list">{pcs.map((p: Any) => {
          const x = p.status.stt, m = (x.cfg || {}).model || "auto";
          return (
            <div className="row" key={p.id}><span className="ico"><Icon name="pc" /></span>
              <div className="grow"><div className="t">{p.name}</div>
                <div className="s">{x.label || tx(x.state || "")}{x.cfg && x.cfg.offer === false ? " · " + t("not offered to Aurora") : ""}</div></div>
              <Select value={m} onChange={(v) => void apply(p.id, {}, { model: v })}
                options={["auto", "small", "medium", "large-v3-turbo"].map((v) => [v, v === "auto" ? t("Model: automatic") : v] as [string, string])} />
            </div>);
        })}</div>
      </> : null}
    </div>
  );
}

export default function VoicePage() {
  const t = useT();
  const a = useApp();
  // Aurora's own word is still in development (packages/wakewords): said so where it is picked
  const own = new Set((a.voice?.wake?.catalog || []).filter((w: Any) => w.source === "own").map((w: Any) => w.name as string));
  return (
    <Page title={t("Voice")} desc={t("How Aurora hears and speaks: the wake word, speech recognition and the voice of its replies, and which device does each. Every engine is its own file in the code (docs/VOICE-ENGINES.md), so another model can take its place.")}>
      <div className="cols">
        <div className="wide">
          <h2>{t("Wake word")}<Info>{t("The word that wakes Aurora. Each device listens for it itself, with openWakeWord; a device's listening can be switched off here.")}</Info></h2>
          <div className="panel">
            <div className="grid">
              <KSelect k="wake_word" label={t("Wake word")} options={Object.entries(a.wakes).map(([n, l]) =>
                [n, own.has(n) ? `${l} (${t("in development")})` : l]) as [string, string][]}
                sub={<span className="s">{t("openWakeWord · on each device")}</span>} />
            </div>
            <WakeDevices />
            <h3 style={{ margin: "20px 0 8px", fontSize: 14 }}>{t("Wake words")}<Info>{t("Each device runs its own kind of model: Aurora PC openWakeWord (.onnx), cameras wyoming-openwakeword (.tflite), ESP32 satellites microWakeWord (_micro.tflite with its .json). A word you trained yourself is added here with the files you have; every device fetches the kind it runs from the hub. A device whose kind is missing keeps its old word. How to train one: tutorials/wake-word in the code.")}</Info></h3>
            <WakeWords />
            <div className="actions" style={{ marginTop: 10 }}><button className="btn ghost sm" onClick={() => a.overlay(<WakeForm />)}>{t("Add a wake word")}</button></div>
          </div>
        </div>
        <div className="wide">
          <h2>{t("Speech recognition")}<Info>{t("What turns speech into text. A PC's graphics card is the fastest and the most accurate; the hub does it when no PC is on.")}</Info></h2>
          <SttBox />
        </div>
        <div className="wide">
          <h2>{t("Spoken replies")}<Info>{t("Which engine speaks Aurora's replies. Piper on the hub is always there and speaks whenever another engine fails, so a reply is never silent. A PC with a graphics card can speak with a more natural voice while it is on. The cloud voices need your own key, and the text of every reply goes to that company.")}</Info></h2>
          <TtsBox />
        </div>
      </div>
    </Page>
  );
}
