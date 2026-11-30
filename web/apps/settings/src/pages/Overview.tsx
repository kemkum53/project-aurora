// Overview: Aurora at a glance: what is on and what needs you.
import { Banner, Box, Button, Hero, Page, Pill, Tile, greeting } from "@ui/components";
import { Icon } from "@ui/icons";
import { useT } from "@ui/i18n";

import { useApp } from "../App";
import { ago, KIND, KIND_ORDER, tx, type Service } from "../api";
import { allDevices } from "../devices";
import { PROVIDERS } from "../llm";

export function ServicePill({ s }: { s: Service }) {
  const t = useT();
  return !s.installed && !s.reachable ? <Pill>{t("Not installed")}</Pill>
    : s.on ? (s.reachable ? <Pill tone="ok">{t("Running")}</Pill> : <Pill tone="bad">{t("Unreachable")}</Pill>) : <Pill>{t("Off")}</Pill>;
}

export const Ico = ({ name }: { name: string }) => <span className="ico"><Icon name={name} /></span>;
export const Mono = ({ name, bg }: { name: string; bg?: string }) =>
  <span className="ico mono" style={{ background: bg || "var(--aurora)" }}>{(name || "?")[0]}</span>;

export default function Overview() {
  const t = useT();
  const { cfg, langs, wakes, plugins, builtin, services, adp, arms, go, problems } = useApp();
  const all = allDevices(adp, arms), online = all.filter((a) => a.online);
  const svcBad = services.filter((s) => s.on && s.installed !== false && !s.reachable);   // "not installed" is a choice, not a failure
  const plOn = plugins.filter((p) => p.enabled), plBad = plOn.filter((p) => !p.running);
  const req = arms.requests.length + (adp.pending || []).length;
  const issues = svcBad.length + plBad.length + (cfg.llm_model ? 0 : 1) + problems.length;
  const wake = (wakes && wakes[cfg.wake_word]) || cfg.wake_word;
  const chip = (dot: string | null, text: string) => <span className="chip">{dot != null ? <span className={`dot ${dot}`} /> : null}<span>{text}</span></span>;
  const order = (k: string) => { const i = KIND_ORDER.indexOf(k); return i < 0 ? 9 : i; };
  const devs = all.slice().sort((a, b) => (Number(b.online) - Number(a.online)) || (order(a.kind) - order(b.kind)));
  const onOf = t("{n} of {m} on", { n: online.length, m: all.length });

  return (
    <Page title={t("Overview")} desc={t("Aurora at a glance: what is on and what needs you.")}>
      {arms.requests.length ? (
        <Banner><span className="grow">{t(arms.requests.length === 1 ? "{n} device wants to connect." : "{n} devices want to connect.", { n: arms.requests.length })}</span>
          <Button small onClick={() => go("devices")}>{t("Devices")}</Button></Banner>) : null}
      {problems.length ? (
        <Banner><span className="grow">{problems.length === 1 ? t("{code}: {x}", { code: problems[0].code, x: t(problems[0].title) })
          : t("{n} problems, each with a code and what to do.", { n: problems.length })}</span>
          <Button small onClick={() => go("problems")}>{t("Problems")}</Button></Banner>) : null}
      <Hero
        hi={<><span>{greeting(t)}</span>{cfg.user_name ? <> · <span className="g">{cfg.user_name}</span></> : null}</>}
        say={issues ? <span>{issues === 1 ? t("One thing needs you.") : t("{n} things need you.", { n: issues })}</span>
          : <><span>{t("{x} is ready.", { x: cfg.assistant_name || "Aurora" })}</span> <span>{t("Everything is running.")}</span></>}
        chips={<>{chip(online.length ? "ok" : "", onOf)}{chip(cfg.llm_model ? "ok" : "bad", cfg.llm_model || t("not chosen"))}
          {langs[cfg.language] ? chip(null, langs[cfg.language]) : null}{wake ? chip(null, t("Wake word: {x}", { x: wake })) : null}</>}
        actions={<><a className="btn ghost" href="/aurora">{t("Home screen")}</a>{req ? <Button onClick={() => go("devices")}>{t("Devices")}</Button> : null}</>}
      />
      <div className="tiles">
        <Tile icon="assistant" k={t("Assistant")} v={cfg.assistant_name || "Aurora"} s={langs[cfg.language] || ""} onClick={() => go("assistant")} />
        <Tile icon="model" k={t("Language model")} v={cfg.llm_model || t("not chosen")} dot={cfg.llm_model ? "ok" : "bad"}
          s={(PROVIDERS.find((p) => p.id === cfg.llm_provider) || { name: "" }).name || cfg.llm_url || ""} onClick={() => go("model")} />
        <Tile icon="devices" k={t("Devices")} v={onOf} dot={online.length ? "ok" : ""}
          s={online.map((a) => a.name).join(", ") || (all.length ? t("all offline") : t("none yet"))} onClick={() => go("devices")} />
        <Tile icon="plugins" k={t("Plugins")} v={t("{n} on", { n: plOn.length })} dot={plBad.length ? "bad" : ""}
          s={plBad.length ? plBad.map((p) => p.name).join(", ") : t("{n} installed", { n: plugins.length })} onClick={() => go("plugins")} />
        <Tile icon="home" k={t("Home")} v={cfg.ha_url_set || cfg.ha_url ? "Home Assistant" : t("not connected")}
          s={cfg.presence === "wifi" ? t("presence: phone") : t("presence: off")} dot={cfg.ha_url ? "ok" : ""} onClick={() => go("home")} />
        <Tile icon="services" k={t("Services")} v={svcBad.length ? t("{n} failing", { n: svcBad.length }) : t("all running")}
          s={svcBad.map((s) => tx(s.title)).join(", ")} dot={svcBad.length ? "bad" : "ok"} onClick={() => go("services")} />
      </div>
      <div className="split">
        <Box icon="devices" title={t("Devices")} n={`${online.length}/${all.length}`} action={<Button kind="ghost" small onClick={() => go("devices")}>{t("All")}</Button>}>
          {devs.length ? devs.map((d) => (
            <div className="row" key={d.id}><Ico name={d.kind} />
              <div className="grow"><div className="t">{d.name}</div><div className="s">{[t(KIND[d.kind] || d.kind), d.place, d.sw].filter(Boolean).join(" · ")}</div></div>
              {d.online ? <Pill tone="ok">{t("connected")}</Pill> : <Pill>{d.seen == null ? t("offline") : `${t("offline")} · ${ago(Date.now() / 1000 - d.seen, t)}`}</Pill>}
            </div>)) : <div className="empty">{t("No devices yet.")}</div>}
        </Box>
        <div style={{ display: "grid", gap: 22 }}>
          <Box icon="services" title={t("Services")} n={`${services.length - svcBad.length}/${services.length}`}
            action={<Button kind="ghost" small onClick={() => go("services")}>{t("All")}</Button>}>
            {services.map((x) => (
              <div className="row" key={x.id}><Ico name={["stt", "tts", "memory", "search"].includes(x.id) ? x.id : "services"} />
                <div className="grow"><div className="t">{tx(x.title)}</div><div className="s">{tx(x.engine || "")}</div></div><ServicePill s={x} /></div>))}
          </Box>
          <Box icon="plugins" title={t("Plugins")} n={`${plOn.length + builtin.filter((b) => b.running).length}/${plugins.length + builtin.length}`}
            action={<Button kind="ghost" small onClick={() => go("plugins")}>{t("All")}</Button>}>
            {plugins.map((x) => (
              <div className="row" key={x.id}><Mono name={x.name} />
                <div className="grow"><div className="t">{tx(x.name)}</div><div className="s">{tx(x.summary || "")}</div></div>
                {!x.enabled ? <Pill>{t("Off")}</Pill> : x.running ? <Pill tone="ok">{t("Running")}</Pill> : <Pill tone="bad">{t("Error")}</Pill>}</div>))}
            {builtin.map((b) => (
              <div className="row" key={b.id}><Ico name="plug" />
                <div className="grow"><div className="t">{tx(b.name)}</div><div className="s">{tx(b.summary || "")}</div></div>
                {b.running ? <Pill tone="ok">{t("Running")}</Pill> : <Pill>{t("off")}</Pill>}</div>))}
          </Box>
        </div>
      </div>
    </Page>
  );
}
