// Services: everything that comes with Aurora: the services next to it (speech, voice, memory, search), its own
// plugins and its core.
import { Fragment, useEffect, useState } from "react";

import { Info, Page, Pill, Switch } from "@ui/components";
import { Icon } from "@ui/icons";
import { useT } from "@ui/i18n";

import { useApp } from "../App";
import { call, tx } from "../api";
import { ServicePill } from "./Overview";
import { PluginCard, usePluginWindow } from "./Plugins";

export default function Services() {
  const t = useT();
  const a = useApp();
  const win = usePluginWindow();
  const [open, setOpen] = useState<Set<string>>(new Set());
  const [busy, setBusy] = useState<string | null>(null);
  const own = a.plugins.filter((x) => x.builtin);
  // an address is no change while it is what the service uses
  useEffect(() => { a.services.forEach((s) => a.setBase(s.key, s.address)); }, [a.services]);   // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <Page title={t("Services")} desc={<>{t("Everything that comes with Aurora: the services next to it (speech, voice, memory, search), its own plugins and its core.")}<br /><br />
      {t("Services come with the installation. When you turn one off the assistant does not use it; to stop its container completely, use aurora.conf.")}</>}>
      <h2>{t("Services")}</h2>
      <div className="list">
        {a.services.map((s) => (
          <Fragment key={s.id}>
            <div className={`row ${open.has(s.id) ? "open" : ""}`}><span className="ico"><Icon name={["stt", "tts", "memory", "search"].includes(s.id) ? s.id : "services"} /></span>
              <div className="grow"><div className="t">{tx(s.title)} <span className="s">· {tx(s.engine)}</span></div><div className="s">{tx(s.used_by)}</div></div>
              <ServicePill s={s} />
              <button className="btn ghost sm" onClick={() => setOpen((o) => { const n = new Set(o); if (n.has(s.id)) n.delete(s.id); else n.add(s.id); return n; })}>{t("Address")}</button>
              <Switch checked={s.on} disabled={busy === s.id} onChange={async (on) => {
                setBusy(s.id);
                const r = await call("/api/hub/config", { [`use_${s.id}`]: on });
                if (r.restart) return void a.waitRestart(on ? "Service turned on" : "Service turned off");
                await a.loadServices(); setBusy(null);
              }} />
            </div>
            <div className="more"><div className="grid">
              <label className="f">{t("Address")}<input type="text" value={a.val(s.key)} onChange={(e) => a.set(s.key, e.target.value)} /></label>
            </div></div>
          </Fragment>))}
      </div>
      {own.length ? <>
        <h2>{t("Plugins that come with Aurora")}<Info>{t("Part of Aurora: they come with the installation and can be switched off. Plugins you add yourself are under Plugins.")}</Info></h2>
        <div className="cards own-plugins">{own.map((p) => <PluginCard key={p.id} p={p} onSettings={() => win.show(p.id)} />)}</div>
      </> : null}
      <h2>{t("Core")}<Info>{t("Aurora's own abilities. They are always there; they cannot be switched off.")}</Info></h2>
      <div className="list">
        {a.builtin.map((b) => (
          <div className="row" key={b.id}><span className={`dot ${b.running ? "ok" : ""}`} />
            <div className="grow"><div className="t">{tx(b.name)}</div><div className="s">{tx(b.summary)}</div></div>{b.running ? null : <Pill>{t("off")}</Pill>}</div>))}
      </div>
      {win.node}
    </Page>
  );
}
