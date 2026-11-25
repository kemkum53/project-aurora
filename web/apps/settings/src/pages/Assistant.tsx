// Assistant: who Aurora is, how it speaks and the rules it follows; notifications on this device.
import { useEffect, useState } from "react";

import { Info, Page, Switch, useToast } from "@ui/components";
import { useT } from "@ui/i18n";

import { useApp } from "../App";
import { call } from "../api";
import { KInput, KSelect } from "../fields";

function b64uBytes(s: string) {
  const b = atob(s.replace(/-/g, "+").replace(/_/g, "/") + "=".repeat((4 - (s.length % 4)) % 4));
  return Uint8Array.from(b, (c) => c.charCodeAt(0));
}
function deviceName() {
  const u = navigator.userAgent;
  return /iPhone/.test(u) ? "iPhone" : /iPad/.test(u) ? "iPad" : /Android/.test(u) ? "Android" :
    /Windows/.test(u) ? "Windows" : /Mac/.test(u) ? "Mac" : "Browser";
}

// Notifications from the Aurora app (Web Push). On an iPhone only the app added to the home screen
// from Safari can receive them; other phones and desktops work in the browser too.
function Push() {
  const t = useT();
  const toast = useToast();
  const [st, setSt] = useState<{ text: string; on: boolean; can: boolean; test: boolean }>({ text: "", on: false, can: false, test: false });
  const [busy, setBusy] = useState(false);
  const [sub, setSub] = useState<PushSubscription | null>(null);
  const [key, setKey] = useState<string | null>(null);

  const load = async () => {
    // each sentence is looked up in the interface language on its own (joined they match no translation)
    const say = (...parts: string[]) => parts.filter(Boolean).join(" ");
    const others = (n: number) => (n ? t("Devices receiving notifications: {n}.", { n }) : "");
    if (!("serviceWorker" in navigator) || !("PushManager" in window) || !window.isSecureContext) {
      const r = await call("/api/hub/push").catch(() => ({ devices: [] }));
      setSt({ on: false, can: false, test: false, text: say(t(/iPhone|iPad/.test(navigator.userAgent)
        ? "This screen cannot receive notifications: open Aurora from the icon added with Share > Add to Home Screen in Safari."
        : "This browser cannot receive notifications."), others((r.devices || []).length)) });
      return;
    }
    const reg = await navigator.serviceWorker.register("/sw.js");
    const s = await reg.pushManager.getSubscription();
    setSub(s);
    const r = await call("/api/hub/push" + (s ? "?endpoint=" + encodeURIComponent(s.endpoint) : ""));
    setKey(r.key);
    const on = !!(s && r.subscribed);
    if (Notification.permission === "denied") {
      setSt({ on, can: false, test: false, text: say(t("Notification permission is off; turn it on in the device settings."), others(r.devices.length)) });
      return;
    }
    // with no device for notifications the hub says the news in the room, or keeps it for the phone app when you are out
    setSt({ on, can: !!r.key, test: on, text: say(t(on ? "This device receives notifications." : "This device does not receive notifications."), others(r.devices.length),
      r.devices.length ? "" : t("No device receives notifications yet: Aurora says the news in the room, or keeps it for the phone app while you are out.")) });
  };
  const refresh = () => load().catch((e) => setSt({ on: false, can: false, test: false, text: t("Could not load notifications: {e}", { e: e.message }) }));
  useEffect(() => { void refresh(); }, []);   // eslint-disable-line react-hooks/exhaustive-deps

  const toggle = async () => {
    setBusy(true);
    try {
      const reg = await navigator.serviceWorker.ready;
      if (sub && (await call("/api/hub/push?endpoint=" + encodeURIComponent(sub.endpoint))).subscribed) {
        await call("/api/hub/push", { op: "unsubscribe", endpoint: sub.endpoint });
        await sub.unsubscribe().catch(() => {});
        toast(t("No more notifications to this device"));
        return await refresh();
      }
      if ((await Notification.requestPermission()) !== "granted") { toast(t("Notification permission was not given"), true); return await refresh(); }
      try {
        const s = sub || await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: b64uBytes(key || "") });
        const r = await call("/api/hub/push", { op: "subscribe", subscription: s.toJSON(), device: deviceName() });
        if (r.error) throw new Error(r.error);
        toast(t("Notifications will come to this device"));
      } catch (e) { toast(t("Could not subscribe: {e}", { e: (e as Error).message }), true); }
      await refresh();
    } finally { setBusy(false); }
  };

  return (
    <div className="row"><div className="grow"><div className="t">{t("Notifications on this device")}</div><div className="s">{st.text}</div></div>
      {st.test ? <button className="btn ghost sm" onClick={async () => {
        const r = await call("/api/hub/push", { op: "test", endpoint: sub && sub.endpoint });
        toast(r.ok ? t("Sent") : t("Could not send"), !r.ok);
      }}>{t("Test")}</button> : null}
      <Switch checked={st.on} disabled={!st.can || busy} onChange={() => void toggle()} />
    </div>
  );
}

export default function Assistant() {
  const t = useT();
  const a = useApp();
  const [prompt, setPrompt] = useState<string | null>(null);
  const [show, setShow] = useState(false);
  const langOpts = Object.entries(a.langs) as [string, string][];
  return (
    <Page title={t("Assistant")} desc={t("Who Aurora is, how it speaks and the rules it follows.")}>
      <div className="cols">
        <div className="wide">
          <h2>{t("General")}<Info>{t("Everything follows the language: what Aurora says and writes, speech recognition on the hub, on Aurora PC and on the phone, cameras and satellites, and the voice of spoken replies. The wake word stays as it is: its models are trained on English phrases. The interface language is only this page's own.")}</Info></h2>
          <div className="panel"><div className="grid">
            <KInput k="assistant_name" label={t("Name")} />
            <KInput k="user_name" label={t("Your name")} />
            {/* the Piper voice follows the language: a new language starts on its own voice */}
            <KSelect k="language" label={t("Language")} options={langOpts} onPicked={() => a.set("tts_voice", "")} />
            <KSelect k="ui_language" label={t("Interface language")} options={[["", t("Same as Aurora")], ...langOpts]} />
          </div></div>
        </div>
        <div>
          <h2>{t("Notifications")}<Info>{t("Apple and Google ask the server that sends notifications for a contact address; it goes only to them.")}</Info></h2>
          <div className="list">
            <Push />
            <div className="row"><div className="grow">
              <div className="t">{t("Contact e-mail")}<Info>{t("Apple and Google want an address from the server that sends notifications, so they can write if something goes wrong. It goes only to them; Aurora sends nothing there.")}</Info></div>
              <div className="s">{t("For Apple's and Google's notification servers")}</div></div>
              <input type="text" value={a.val("push_contact")} placeholder="you@example.com" onChange={(e) => a.set("push_contact", e.target.value)} />
            </div>
          </div>
        </div>
        <div>
          <h2>{t("Instructions")}</h2>
          <div className="panel">
            <label className="f">{t("Your rules the assistant follows in every conversation")}
              <textarea value={a.val("instructions")} placeholder={t("Example: Don't call me 'buddy'. Keep your answers short. On weekends, give the morning summary at 10.")}
                onChange={(e) => a.set("instructions", e.target.value)} /></label>
          </div>
        </div>
      </div>
      <h2>{t("Default instructions")} <span className="spacer" style={{ flex: 1 }} />
        <button className="btn ghost sm" onClick={async () => {
          if (!show) setPrompt((await call("/api/hub/prompt")).system);
          setShow(!show);
        }}>{show ? t("Hide") : t("Show")}</button></h2>
      {show ? <pre className="code">{prompt}</pre> : null}
    </Page>
  );
}
