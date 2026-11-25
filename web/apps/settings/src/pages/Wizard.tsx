// First start (/setup): the name, the language model, Home Assistant, and off. It needs the setup code (in the
// hub's log); the answer carries the hub key, which this browser keeps.
import { useState } from "react";

import { Select, Tile } from "@ui/components";
import { useT } from "@ui/i18n";

import { useApp } from "../App";
import { call, setKey, tx, waitHello, type Cfg } from "../api";
import { LlmPanel, llmInitial, PROVIDERS } from "../llm";

export default function Wizard({ cfg }: { cfg: Cfg }) {
  const t = useT();
  const a = useApp();
  const [step, setStep] = useState(0);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [v, setV] = useState<Record<string, string>>(() => ({
    assistant_name: cfg.assistant_name || "Aurora", user_name: cfg.user_name || "", language: cfg.language || "",
    ...llmInitial(cfg), llm_key: "", ha_url: cfg.ha_url || "", ha_token: "",
  }));
  const set = (k: string, x: string) => setV((o) => ({ ...o, [k]: x }));
  // what is sent: every field trimmed; a secret left empty is not sent
  const collect = () => Object.fromEntries(Object.entries(v).map(([k, x]) => [k, x.trim()]).filter(([k, x]) => !(k.endsWith("_key") || k.endsWith("_token")) || x));
  const show = (n: number) => { setStep(n); setErr(""); };
  const next = async () => {
    const c = collect();
    const prov = PROVIDERS.find((p) => p.id === c.llm_provider) || { nokey: false };
    if (step === 1 && !(c.llm_url && c.llm_model && (c.llm_key || cfg.llm_key_set || prov.nokey))) return setErr(t("Address, model and key are required"));
    if (step < 3) return show(step + 1);
    setBusy(true);
    const r = await call("/api/setup", c, { auth: false });
    if (!r.ok) { setErr(tx(r.error || "Could not save")); setBusy(false); return; }
    setKey(r.key);
    a.overlay(<><div className="spinner" /><p style={{ fontWeight: 600, margin: 0 }}>{t("Starting")}</p></>);
    await waitHello(3000);
    location.href = "/aurora?k=" + encodeURIComponent(r.key);
  };
  const langOpts = Object.entries(a.langs) as [string, string][];
  return (
    <section className="wizard">
      <div className="steps">{[0, 1, 2, 3].map((i) => <span key={i} className={i <= step ? "on" : ""} />)}</div>
      {step === 0 ? <div>
        <p className="big">{t("Hi, I am")} <span className="g">{v.assistant_name || "Aurora"}</span></p>
        <p className="lead">{t("Let's set things up in a few steps.")}</p>
        <div className="panel"><div className="grid">
          <label className="f">{t("Assistant's name")}<input type="text" value={v.assistant_name} onChange={(e) => set("assistant_name", e.target.value)} /></label>
          <label className="f">{t("Your name")}<input type="text" value={v.user_name} onChange={(e) => set("user_name", e.target.value)} /></label>
          <div className="f"><span>{t("Language")}</span><Select value={v.language} options={langOpts} onChange={(x) => set("language", x)} /></div>
        </div></div>
      </div> : step === 1 ? <div>
        <p className="big">{t("Language model")}</p>
        <p className="lead">{t("The model the assistant thinks with.")}</p>
        <LlmPanel id="wizard" setup cfg={cfg} v={{ llm_provider: v.llm_provider, llm_url: v.llm_url, llm_key: v.llm_key, llm_model: v.llm_model }} set={set} />
      </div> : step === 2 ? <div>
        <p className="big">{t("Home")}</p>
        <p className="lead">{t("You can also add this later.")}</p>
        <div className="panel"><div className="grid">
          <label className="f">{t("Home Assistant address")}<input type="text" value={v.ha_url} placeholder="http://homeassistant.local:8123" onChange={(e) => set("ha_url", e.target.value)} /></label>
          <label className="f">{t("Home Assistant token")}<input type="password" value={v.ha_token} placeholder={cfg.ha_token_set ? t("saved · type to change") : ""} onChange={(e) => set("ha_token", e.target.value)} /></label>
        </div></div>
      </div> : <div>
        <p className="big">{t("Ready")}</p>
        <p className="lead">{t("You add computers and cameras under Devices.")}</p>
        <div className="tiles">
          <Tile k={t("Assistant")} v={<span style={{ fontSize: 16 }}>{v.assistant_name.trim()}</span>} />
          <Tile k={t("Model")} v={<span style={{ fontSize: 16 }}>{v.llm_model.trim() || "-"}</span>} />
          <Tile k="Home Assistant" v={<span style={{ fontSize: 16 }}>{v.ha_url.trim() ? t("will connect") : t("none")}</span>} />
        </div>
      </div>}
      <div className="actions">
        <span className="note">{err}</span>
        <button className="btn ghost" style={{ visibility: step ? "visible" : "hidden" }} onClick={() => show(Math.max(0, step - 1))}>{t("Back")}</button>
        <button className="btn" disabled={busy} onClick={() => void next()}>{step === 3 ? t("Start") : t("Next")}</button>
      </div>
    </section>
  );
}
