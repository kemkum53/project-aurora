// Language model: the model the assistant thinks with, and where it runs; the router that picks one per message.
import { Page } from "@ui/components";
import { useT } from "@ui/i18n";

import { useApp } from "../App";
import { LlmPanel } from "../llm";

export default function Model() {
  const t = useT();
  const a = useApp();
  const v = { llm_provider: a.val("llm_provider"), llm_url: a.val("llm_url"), llm_key: a.val("llm_key"), llm_model: a.val("llm_model") };
  const field = (k: string, label: string, hint: string) => (
    <label className="f">{t(label)}
      <input type="text" value={a.val(k)} placeholder={t(hint)} onChange={(e) => a.set(k, e.target.value)} /></label>
  );
  return (
    <Page title={t("Language model")} desc={t("The model the assistant thinks with, and where it runs.")}>
      <LlmPanel id="model" v={v} set={(k, x) => a.set(k, x)} cfg={a.cfg} setup={false} />
      <div className="panel">
        <h3>{t("Router")}</h3>
        <p className="s">{t("A very small model reads each message first, without thinking, and picks who answers: the small model for quick things (a light, a timer, small talk), the model above for normal ones, the big model for hard ones (research, long jobs). Leave the router empty to always use the model above.")}</p>
        <div className="grid" style={{ marginTop: 12 }}>
          {field("router_model", "Router model", "empty: no router")}
          {field("model_small", "Small model", "empty: the model above")}
          {field("model_big", "Big model", "empty: the model above")}
        </div>
      </div>
    </Page>
  );
}
