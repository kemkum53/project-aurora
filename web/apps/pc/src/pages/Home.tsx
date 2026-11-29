import { Banner, Box, Button, Dot, Hero, Page, Pill, Row, Tile, greeting } from "@ui/components";
import { useT } from "@ui/i18n";

import { useApp } from "../App";
import { ADP_STATE, code6, gpuText, linkError, repairHub } from "../util";
import { GROUPS } from "./Caps";
import { STATE } from "./Plugins";

export default function Home() {
  const t = useT();
  const { S, go, reload } = useApp();
  const a = S.adp, c = S.config, stt = S.stt;
  const linked = a.state === "connected";
  const errs = S.plugins.filter((p) => p.enabled && p.state === "error");
  const running = S.plugins.filter((p) => p.enabled && p.state === "running").length;
  const on = (id: string) => !!(S.capabilities.find((x) => x.id === id) || { on: false }).on;
  const capsOn = S.capabilities.filter((x) => x.on).length;
  const sttText = !stt ? t("Off") : stt.state === "ready" ? t("Ready") : stt.state === "loading" ? t("Loading") : stt.state === "error" ? t("Error") : t("Off");

  return (
    <Page title={t("Overview")} desc={t("What this PC does for Aurora, at a glance.")}>
      {a.state === "pairing" && a.code ? (
        <Banner>
          <span className="grow">{t("Find this code on Aurora's Devices page and approve it:")}</span>
          <b style={{ fontSize: "1.3em", letterSpacing: ".15em" }}>{code6(a.code)}</b>
        </Banner>
      ) : null}

      <Hero
        hi={<>{greeting(t)} · <span className="g">{c.name}</span></>}
        say={linked ? t("Connected to {hub}: Aurora can see, hear and work on this PC.", { hub: a.hub || "Aurora" })
          : a.state === "unpaired" ? t("Not connected to a hub yet. Pair this PC with Aurora to start.")
          : linkError(a.error) || t(ADP_STATE[a.state] || a.state)}
        chips={<>
          <span className="chip"><Dot tone={linked ? "ok" : "bad"} />{t(ADP_STATE[a.state] || a.state)}</span>
          <span className="chip"><Dot tone={on("mic") ? "ok" : ""} />{on("mic") ? t("Listening") : t("Not listening")}</span>
          <span className="chip"><Dot tone={errs.length ? "bad" : "ok"} />{t("{n} running", { n: running })}</span>
          {c.primary ? <span className="chip">{t("main PC")}</span> : null}
          <span className="chip">{t("Version {v}", { v: S.version })}</span>
        </>}
        actions={linked ? <Button kind="ghost" onClick={() => { sessionStorage.setItem("pc_add_plugin", "1"); go("plugins"); }}>{t("Add plugin")}</Button>
          : a.state === "hub_changed" ? <Button onClick={async () => { await repairHub(); await reload(); }}>{t("Pair again")}</Button>
          : <Button onClick={() => go("link")}>{t("Connection")}</Button>}
      />

      <div className="tiles">
        <Tile icon="hub" k={t("Hub")} v={t(ADP_STATE[a.state] || a.state)} dot={linked ? "ok" : "bad"}
          s={linked ? `${a.hub || ""}${a.hub_addr ? ` · ${a.hub_addr}` : ""}` : linkError(a.error)} onClick={() => go("link")} />
        <Tile icon="sound" k={t("Sound")} v={on("mic") ? t("Listening") : t("Not listening")} dot={on("mic") ? "ok" : ""}
          s={on("speaker") ? t("speaker on") : t("speaker off")} onClick={() => go("caps")} />
        <Tile icon="plugins" k={t("Plugins")} v={t("{n} running", { n: running })} dot={errs.length ? "bad" : "ok"}
          s={errs.length ? t("{n} failed: {names}", { n: errs.length, names: errs.map((p) => p.name).join(", ") })
            : t("{n} installed", { n: S.plugins.length })} onClick={() => go("plugins")} />
        <Tile icon="caps" k={t("Capabilities")} v={t("{n} / {m} on", { n: capsOn, m: S.capabilities.length })}
          s={<div className="bar"><i style={{ width: `${S.capabilities.length ? (100 * capsOn) / S.capabilities.length : 0}%` }} /></div>}
          onClick={() => go("caps")} />
        <Tile icon="wave" k={t("Speech recognition")} v={sttText} dot={stt?.state === "ready" ? "ok" : stt?.state === "error" ? "bad" : ""}
          s={stt?.state === "ready" ? stt.label : stt?.cfg.offer ? t("for Aurora's devices too") : ""} onClick={() => go("caps")} />
      </div>

      <div className="split">
        <Box icon="plugins" title={t("Plugins")} n={`${running}/${S.plugins.length}`}
          action={<Button kind="ghost" small onClick={() => go("plugins")}>{t("All")}</Button>}>
          <div className="mini">
            {S.plugins.length ? S.plugins.map((p) => {
              const [label, tone]: [string, "ok" | "warn" | "bad" | ""] = p.enabled ? (STATE[p.state] || [p.state, ""]) : ["Off", ""];
              return (
                <Row key={p.id} icon={<span className="ico mono" style={{ background: "var(--aurora)", width: 32, height: 32, borderRadius: 10, fontSize: 13 }}>{(p.name || p.id)[0].toUpperCase()}</span>}
                  title={p.name} sub={p.summary}>
                  <Pill tone={tone}>{t(label)}</Pill>
                </Row>
              );
            }) : <div className="empty">{t("No plugins yet.")}</div>}
          </div>
        </Box>

        <div style={{ display: "grid", gap: 22 }}>
          <Box icon="caps" title={t("Capabilities")} n={`${capsOn}/${S.capabilities.length}`}
            action={<Button kind="ghost" small onClick={() => go("caps")}>{t("All")}</Button>}>
            {GROUPS.map(([g, title]) => {
              const items = S.capabilities.filter((x) => x.group === g);
              if (!items.length) return null;
              const n = items.filter((x) => x.on).length;
              return (
                <Row key={g} title={t(title)} sub={items.map((x) => t(x.title)).join(", ")}>
                  <div style={{ width: 120, textAlign: "right" }}>
                    <span className="s">{n}/{items.length}</span>
                    <div className="bar"><i style={{ width: `${(100 * n) / items.length}%` }} /></div>
                  </div>
                </Row>
              );
            })}
          </Box>

          <Box icon="link" title={t("Connection")}
            action={<Button kind="ghost" small onClick={() => go("link")}>{t("Settings")}</Button>}>
            <div className="kv">
              <span>{t("Hub")}</span><span>{a.hub || "—"}{a.hub_addr ? ` · ${a.hub_addr}` : ""}</span>
              <span>{t("Device ID")}</span><span>{a.device_id || t("not paired")}</span>
              <span>{t("Language")}</span><span>{a.aurora?.language || "—"}</span>
              <span>{t("Wake word")}</span><span>{a.aurora?.wake_word || "—"}</span>
              <span>{t("Hardware")}</span><span>{stt ? gpuText(stt, "No graphics card") : "—"}</span>
            </div>
          </Box>
        </div>
      </div>
    </Page>
  );
}
