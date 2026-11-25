// Language model: the model the assistant thinks with, and where it runs.
import { Page } from "@ui/components";
import { useT } from "@ui/i18n";

import { useApp } from "../App";
import { LlmPanel } from "../llm";

export default function Model() {
  const t = useT();
  const a = useApp();
  const v = { llm_provider: a.val("llm_provider"), llm_url: a.val("llm_url"), llm_key: a.val("llm_key"), llm_model: a.val("llm_model") };
  return (
    <Page title={t("Language model")} desc={t("The model the assistant thinks with, and where it runs.")}>
      <LlmPanel id="model" v={v} set={(k, x) => a.set(k, x)} cfg={a.cfg} setup={false} />
    </Page>
  );
}
