// Home: the home system Aurora controls, and when you count as at home.
import { useEffect, useState } from "react";

import { Info, Modal, Page, Pill, useToast } from "@ui/components";
import { Icon } from "@ui/icons";
import { useT } from "@ui/i18n";

import { useApp } from "../App";
import { call, tx } from "../api";
import { KInput } from "../fields";
import { Mono } from "./Overview";
import { addHome } from "./Plugins";

// The phone for presence: the hub lists the home network's devices (presence.lan_devices); a click fills both fields.
// Phones use a "private" (random) Wi-Fi address per network: those come first, marked.
type Lan = { ip: string; mac: string; name: string; private?: boolean; aurora?: string; gateway?: boolean };
const PHONE_NAME = /iphone|android|pixel|galaxy|redmi|xiaomi|oneplus|huawei|phone/i;

function LanWindow({ onClose }: { onClose: () => void }) {
  const t = useT();
  const a = useApp();
  const toast = useToast();
  const [list, setList] = useState<Lan[] | null>(null);
  const [err, setErr] = useState("");
  const scan = async () => {
    setList(null); setErr("");
    const r = await call("/api/hub/lan").catch((e) => ({ error: e.message }));
    if (r.error) return setErr(tx(r.error));
    // phones by name first, then private addresses; Aurora's own devices last
    const rank = (d: Lan) => (d.aurora ? 3 : PHONE_NAME.test(d.name) ? 0 : d.private ? 1 : 2);
    setList(((r.devices || []) as Lan[]).filter((d) => !d.gateway).sort((x, y) => rank(x) - rank(y)));
  };
  useEffect(() => { void scan(); }, []);   // eslint-disable-line react-hooks/exhaustive-deps
  const ip = a.val("phone_ip").trim(), mac = a.val("phone_mac").trim().toLowerCase();
  return (
    <Modal width={640} onClose={onClose}
      head={<div style={{ display: "flex", alignItems: "center", gap: 12 }}><div className="grow" style={{ minWidth: 0 }}><div className="t">{t("Devices on the network")}</div>
        <div className="meta">{err ? "" : list ? t("{n} devices", { n: list.length }) : t("Looking at the network…")}</div></div>
        <button className="btn ghost sm" onClick={() => void scan()}>{t("Scan again")}</button></div>}>
      <div style={{ padding: "8px 0 0" }}><div className="list">
        {err ? <div className="empty">{err}</div> : !list ? <div className="empty"><div className="spinner" style={{ margin: "6px auto" }} /></div>
          : list.length ? list.map((d, i) => {
            const mine = (mac && d.mac === mac) || (!mac && ip && d.ip === ip);
            return (
              <div className="row" key={i} style={{ cursor: "pointer" }} onClick={() => {
                a.set("phone_ip", d.ip); a.set("phone_mac", d.mac); onClose(); toast(t("Chosen: {x}", { x: d.name || d.ip }));
              }}><span className="ico"><Icon name={PHONE_NAME.test(d.name) || (d.private && !d.name) ? "phone" : "devices"} /></span>
                <div className="grow"><div className="t">{d.aurora || d.name || d.ip}{d.aurora ? <> <Pill>{t("Aurora device")}</Pill></>
                  : PHONE_NAME.test(d.name) ? <> <Pill tone="ok">{t("phone")}</Pill></> : d.private && !d.name ? <> <Pill>{t("private address · maybe a phone")}</Pill></> : null}</div>
                  <div className="s">{d.ip} · {d.mac}</div></div>
                {mine ? <Pill tone="ok">{t("chosen")}</Pill> : null}</div>);
          }) : <div className="empty">{t("No device answered.")}</div>}
      </div></div>
    </Modal>
  );
}

export default function Home() {
  const t = useT();
  const a = useApp();
  const toast = useToast();
  const [open, setOpen] = useState(false);
  const [lan, setLan] = useState(false);
  const { cfg } = a;
  const ha = cfg.ha_url || cfg.ha_token_set;
  const others = a.plugins.filter((p) => p.category === "home");
  return (
    <Page title={t("Home")} desc={t("The home system Aurora controls, and when you count as at home.")}>
      <h2>{t("Home systems")}</h2>
      <div className="cards home-systems">
        <div className={`card ${open ? "open" : ""}`}>
          <div className="top"><Mono name="H" bg="#18bcf2" /><div className="grow"><div className="t">Home Assistant</div>
            <div className="s">{ha ? cfg.ha_url || t("connected") : t("not connected")}</div></div>{ha ? <Pill tone="ok">{t("Connected")}</Pill> : null}</div>
          <div className="foot"><span className="grow" /><button className="btn ghost sm" onClick={() => setOpen(!open)}>{ha ? t("Settings") : t("Connect")}</button></div>
          <div className="body"><div className="grid">
            <KInput k="ha_url" label={t("Address")} placeholder="http://homeassistant.local:8123" />
            <KInput k="ha_token" label={t("Token")} />
          </div></div>
        </div>
        {others.map((p) => (
          <div className="card" key={p.id}><div className="top"><Mono name={p.name} />
            <div className="grow"><div className="t">{tx(p.name)}</div><div className="s">{tx(p.summary)}</div></div>{p.enabled ? <Pill tone="ok">{t("On")}</Pill> : <Pill>{t("Off")}</Pill>}</div></div>))}
        <div className="card" style={{ borderStyle: "dashed" }}>
          <div className="top"><span className="ico"><Icon name="plug" /></span><div className="grow"><div className="t">{t("Another system")}<Info>{t("Any home system with an MCP server can be added.")}</Info></div></div></div>
          <div className="foot"><span className="grow" /><button className="btn ghost sm" onClick={() => { addHome.on = true; a.go("plugins"); }}>{t("Add")}</button></div>
        </div>
      </div>
      <div className="split" style={{ marginTop: 30 }}>
        <div><h2>{t("Presence detection")}<Info>{t("For the routines that run when you leave and come home, and to decide whether later news goes to the phone or to the room.")}</Info></h2>
          <div className="panel">
            <div className="seg">{[["wifi", "The phone's Wi-Fi connection"], ["off", "Off"]].map(([p, n]) =>
              <button key={p} className={a.presence === p ? "on" : ""} onClick={() => a.setPresence(p)}>{t(n)}</button>)}</div>
            {a.presence === "wifi" ? <>
              <div className="grid" style={{ marginTop: 14, alignItems: "end" }}>
                <KInput k="phone_ip" label={t("Phone's IP address")} placeholder="192.168.1.23" />
                <KInput k="phone_mac" label={t("Phone's Wi-Fi MAC address")} placeholder="aa:bb:cc:dd:ee:ff" />
              </div>
              <div className="actions" style={{ justifyContent: "flex-start" }}><button className="btn ghost" onClick={() => setLan(true)}>{t("Choose from the network")}</button></div>
            </> : null}
          </div></div>
        <div><h2>{t("Location")}<Info>{t("For the weather and the travel time home.")}</Info></h2>
          <div className="panel">
            <div className="grid">
              <KInput k="home_lat" label={t("Latitude")} />
              <KInput k="home_lon" label={t("Longitude")} />
            </div>
            <div className="actions">
              <button className="btn ghost" onClick={async () => {
                const r = await call("/api/hub/ha/location", {});
                if (!r.ok) return toast(tx(r.error), true);
                a.set("home_lat", String(r.lat)); a.set("home_lon", String(r.lon));
                toast(r.name ? t("Location received: {x}", { x: r.name }) : t("Location received"));
              }}>{t("Get from Home Assistant")}</button>
              <button className="btn ghost" onClick={() => {
                if (!navigator.geolocation) return toast(t("This browser does not give a location"), true);
                navigator.geolocation.getCurrentPosition((p) => {
                  a.set("home_lat", p.coords.latitude.toFixed(5)); a.set("home_lon", p.coords.longitude.toFixed(5));
                }, () => toast(t("Could not get the location (needs HTTPS)"), true));
              }}>{t("This device's location")}</button>
            </div>
          </div></div>
      </div>
      {lan ? <LanWindow onClose={() => setLan(false)} /> : null}
    </Page>
  );
}
