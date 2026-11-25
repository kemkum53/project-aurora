// The language model's panel (Settings > Language model, and the first start's second step).
import { useState } from "react";

import { useT } from "@ui/i18n";

import { call, tx, type Cfg } from "./api";

export const PROVIDERS = [
  { id: "anthropic", name: "Anthropic", sub: "Claude", color: "#d97757", url: "https://api.anthropic.com/v1", model: "claude-sonnet-5-5" },
  { id: "openai", name: "OpenAI", sub: "GPT", color: "#10a37f", url: "https://api.openai.com/v1", model: "gpt-4.1-mini" },
  { id: "gemini", name: "Google", sub: "Gemini", color: "#4285f4", url: "https://generativelanguage.googleapis.com/v1beta/openai", model: "gemini-2.5-flash" },
  { id: "openrouter", name: "OpenRouter", sub: "Many models", color: "#6366f1", url: "https://openrouter.ai/api/v1", model: "" },
  { id: "ollama", name: "Ollama", sub: "On this network", color: "#64748b", url: "http://127.0.0.1:11434/v1", model: "llama3.2", nokey: true },
  { id: "custom", name: "Other", sub: "OpenAI compatible", color: "#334155", url: "", model: "" },
];

/** What the panel shows for a saved config: with no address yet, the provider's own address and model. */
export function llmInitial(cfg: Cfg): { llm_provider: string; llm_url: string; llm_model: string } {
  const cur = PROVIDERS.find((p) => p.id === cfg.llm_provider) ||
    PROVIDERS.find((p) => p.url && cfg.llm_url && String(cfg.llm_url).startsWith(p.url)) || (cfg.llm_url ? PROVIDERS[5] : PROVIDERS[0]);
  if (cfg.llm_url) return { llm_provider: cur.id, llm_url: String(cfg.llm_url), llm_model: String(cfg.llm_model ?? "") };
  return { llm_provider: cur.id, llm_url: cur.url || "", llm_model: cur.model || String(cfg.llm_model ?? "") };
}

type Vals = { llm_provider: string; llm_url: string; llm_key: string; llm_model: string };

export function LlmPanel({ id, v, set, cfg, setup }: {
  id: string; v: Vals; set: (k: keyof Vals, val: string) => void; cfg: Cfg; setup: boolean;
}) {
  const t = useT();
  const [picked, setPicked] = useState(false);
  const [res, setRes] = useState<{ ok: boolean; text: string } | "testing" | null>(null);
  const [models, setModels] = useState<string[]>([]);
  const prov = PROVIDERS.find((p) => p.id === v.llm_provider) || PROVIDERS[0];
  const keyPh = (picked || !cfg.llm_url) && prov.nokey ? t("not needed") : cfg.llm_key_set ? t("saved · type to change") : "";
  const pick = (pid: string) => {
    const p = PROVIDERS.find((x) => x.id === pid)!;
    setPicked(true);
    set("llm_provider", pid);
    if (p.url) set("llm_url", p.url);
    if (p.model) set("llm_model", p.model);
  };
  const test = async () => {
    setRes("testing");
    const r = await call(setup ? "/api/setup/llm_test" : "/api/hub/llm/test",
      { url: v.llm_url.trim(), key: v.llm_key.trim(), model: v.llm_model.trim() }, { auth: !setup });
    setModels(r.models || []);
    setRes(r.ok ? { ok: true, text: `${t("Works")}${r.ms ? ` · ${(r.ms / 1000).toFixed(1)} s` : ""}${r.models && r.models.length ? ` · ${r.models.length} model` : ""}` }
      : { ok: false, text: tx(r.error || r.models_error || "Could not connect") });
  };
  return (
    <div className="panel">
      <div className="choices">
        {PROVIDERS.map((p) => (
          <button key={p.id} className={`choice ${p.id === prov.id ? "on" : ""}`} onClick={() => pick(p.id)}>
            <span className="mono" style={{ background: p.color }}>{p.name[0]}</span>
            <span><div className="t">{t(p.name)}</div><div className="s">{t(p.sub)}</div></span>
          </button>
        ))}
      </div>
      <div className="grid" style={{ marginTop: 16 }}>
        <label className="f">{t("Address")}<input type="text" value={v.llm_url} onChange={(e) => set("llm_url", e.target.value)} /></label>
        <label className="f">{t("Key")}<input type="password" value={v.llm_key} placeholder={keyPh} onChange={(e) => set("llm_key", e.target.value)} /></label>
        <label className="f">{t("Model")}<input type="text" value={v.llm_model} list={`models_${id}`} onChange={(e) => set("llm_model", e.target.value)} />
          <datalist id={`models_${id}`}>{models.map((m) => <option key={m} value={m} />)}</datalist></label>
      </div>
      <div className="test">
        <button className="btn ghost sm" disabled={res === "testing"} onClick={() => void test()}>{t("Test connection")}</button>
        {res === "testing" ? <span><span className="dot" /> {t("Testing")}</span>
          : res ? <span><span className={`dot ${res.ok ? "ok" : "bad"}`} /> {res.text}</span> : null}
      </div>
    </div>
  );
}
