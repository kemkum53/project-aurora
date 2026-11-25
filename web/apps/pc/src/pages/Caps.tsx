import { useState } from "react";

import { H2, List, Page, Row, Select, Switch, useToast } from "@ui/components";
import { Icon } from "@ui/icons";
import { useT } from "@ui/i18n";

import { useApp } from "../App";
import { api, type Stt } from "../api";
import { gpuText } from "../util";

export const GROUPS: [string, string][] = [
  ["sound", "Sound"], ["see", "Sight and control"], ["apps", "Apps"], ["system", "System"],
  ["net", "Internet and messaging"], ["plugins", "Plugin capabilities"],
];
const MODELS = ["auto", "small", "medium", "large-v3-turbo", "large-v3"];

function SttBlock() {
  const t = useT();
  const { S, reload } = useApp();
  const [model, setModel] = useState(S.stt?.cfg.model || "auto");
  const s = S.stt;
  if (!s) return null;
  const set = async (k: string, v: unknown) => {
    const r = await api<{ stt?: Stt }>("/api/stt", { [k]: v });
    if (r.stt) await reload();
  };
  const state = s.state === "ready" ? `${t("Ready: {x}", { x: s.label })}${s.last_ms != null ? ` · ${t("last sentence {t}", { t: `${s.last_ms} ms` })}` : ""}`
    : s.state === "loading" ? t("Loading: {m} (the model is downloaded the first time)", { m: s.model || "" })
    : s.state === "error" ? t("Could not load: {e}", { e: s.error || "" }) : t("Off");
  return (
    <div>
      <H2>{t("Speech recognition")}</H2>
      <List>
        <Row title={t("Status")} sub={state} />
        <Row title={t("Hardware")} sub={gpuText(s, "No graphics card")}>
          <Select value={s.cfg.device} onChange={(v) => set("device", v)}
            options={[["auto", t("Automatic")], ["cuda", t("Graphics card")], ["cpu", t("Processor")]]} />
        </Row>
        <Row title={t("Model")} sub={t("auto, a size (small, large-v3-turbo) or the name or folder of your own model")}>
          <input type="text" list="sttModels" value={model} onChange={(e) => setModel(e.target.value)}
            onBlur={() => set("model", model.trim() || "auto")} onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()} />
          <datalist id="sttModels">{MODELS.map((m) => <option key={m} value={m} />)}</datalist>
        </Row>
        <Row title={t("Do speech recognition for Aurora")} sub={t("Speech from the camera and other devices is turned into text on this PC")}>
          <Switch checked={s.cfg.offer} onChange={(v) => set("offer", v)} />
        </Row>
      </List>
    </div>
  );
}

export default function Caps() {
  const t = useT();
  const toast = useToast();
  const { S, reload } = useApp();
  const [busy, setBusy] = useState("");
  const toggle = async (id: string, on: boolean) => {
    setBusy(id);
    const r = await api<{ ok: boolean; error?: string; capabilities: { id: string; title: string; on: boolean }[] }>("/api/capability", { id, on });
    const c = r.ok && r.capabilities.find((x) => x.id === id);
    toast(c ? t(c.on ? "{x} turned on" : "{x} turned off", { x: t(c.title) }) : r.error || "", !r.ok);
    await reload();
    setBusy("");
  };
  return (
    <Page title={t("Capabilities")} desc={t("What Aurora may do on this PC. A capability that is off is not offered to Aurora at all.")}>
      <div className="cols">
      <SttBlock />
      {GROUPS.map(([g, title]) => {
        const items = S.capabilities.filter((c) => c.group === g);
        if (!items.length) return null;
        return (
          <div key={g}>
            <H2>{t(title)}</H2>
            <List>
              {items.map((c) => (
                <Row key={c.id} titleAttr={c.summary} icon={<span className="ico"><Icon name={g} /></span>} title={t(c.title)}
                  sub={c.used_by.length ? t("Used by: {x}", { x: c.used_by.join(", ") }) : t("No plugin uses it")}>
                  <Switch checked={c.on} disabled={busy === c.id} onChange={(v) => toggle(c.id, v)} />
                </Row>
              ))}
            </List>
          </div>
        );
      })}
      </div>
    </Page>
  );
}
