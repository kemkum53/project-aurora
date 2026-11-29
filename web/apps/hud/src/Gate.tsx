// Access: the gate for a browser without a key (type the hub's key, or ask to be added with six digits), and on a
// screen that is in, the requests of new screens with the same six digits (screens.py).
import { useEffect, useRef, useState } from "react";

import { useToast } from "@ui/components";

import { api, gateState, onGate, screenName, setToken } from "./api";
import { live } from "./store";
import { useTx } from "./tx";

type Pairing = { id: string; poll: string; timer: number };

export function Gate() {
  const { t } = useTx();
  const [show, setShow] = useState(gateState.open);
  const [key, setKey] = useState("");
  const [pair, setPair] = useState(false);
  const [code, setCode] = useState("--- ---");
  const [msg, setMsg] = useState("");
  const pairing = useRef<Pairing | null>(null);
  useEffect(() => onGate(setShow), []);

  // Adding this browser without the hub's key (screens.py): six digits here, approved on a screen that is in.
  const stop = () => {
    const p = pairing.current;
    if (!p) return;
    clearTimeout(p.timer);
    fetch("/api/screen/pair/" + encodeURIComponent(p.id) + "/cancel", { method: "POST", headers: { "X-Pair-Poll": p.poll } }).catch(() => {});
    pairing.current = null;
  };
  const back = () => { setPair(false); stop(); };
  const start = async () => {
    setPair(true); setMsg(t("Sending the request…")); setCode("--- ---");
    let r: { error?: string; code: string; pair_id: string; poll: string };
    try {
      r = await (await fetch("/api/screen/pair", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: screenName() }) })).json();
    } catch { setMsg(t("Could not reach Aurora.")); return; }
    if (r.error) { setMsg(r.error); return; }
    setCode(r.code.slice(0, 3) + " " + r.code.slice(3));
    setMsg(t("Waiting for approval…"));
    const p: Pairing = { id: r.pair_id, poll: r.poll, timer: 0 };
    pairing.current = p;
    const step = async () => {
      if (pairing.current !== p) return;
      let s: { state: string; key?: string; screen?: string };
      try {
        s = await (await fetch("/api/screen/pair/" + encodeURIComponent(p.id), { cache: "no-store", headers: { "X-Pair-Poll": p.poll } })).json();
      } catch { s = { state: "pending" }; }
      if (pairing.current !== p) return;
      if (s.state === "approved") {
        pairing.current = null; setPair(false);
        setToken(s.key || "", s.screen || "");
        return;
      }
      if (s.state === "rejected" || s.state === "expired") {
        setMsg(s.state === "rejected" ? t("The request was rejected.") : t("The request expired.")); pairing.current = null; return;
      }
      p.timer = window.setTimeout(step, 2000);
    };
    p.timer = window.setTimeout(step, 2000);
  };
  useEffect(() => () => stop(), []);
  if (!show) return null;
  return (
    <div className="gate"><div className="frame"><h2>{t("Access")}</h2>
      {!pair ? (
        <div>
          <input type="password" autoComplete="off" placeholder={t("Hub key")} value={key} autoFocus
            onChange={(e) => setKey(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter" && key.trim()) { setToken(key.trim()); setKey(""); } }} />
          <button type="button" className="gbtn" onClick={() => void start()}>{t("I have no key · add this screen")}</button>
        </div>
      ) : (
        <div>
          <p>{t("On a screen where Aurora is open (the home screen or Settings > Devices), find this code and approve it:")}</p>
          <b className="paircode">{code}</b><p>{msg}</p>
          <button type="button" className="gbtn ghost" onClick={back}>{t("Back")}</button>
        </div>
      )}
    </div></div>
  );
}

/** On a screen that is in: the requests of new screens and of devices (a PC, the phone, a camera pairing over
 * ADP), each with the six digits the asking side shows. */
export function ScreenRequests() {
  const { t } = useTx();
  const toast = useToast();
  const [done, setDone] = useState<Set<string>>(() => new Set());     // answered here: hidden while the state still has it
  const [busy, setBusy] = useState("");
  const devicesIn = ((live.S && live.S.device_requests) || []).map((r) => ({ ...r, dev: true }));
  const screensIn = ((live.S && live.S.screen_requests) || []).map((r) => ({ ...r, dev: false }));
  const reqs = [...devicesIn, ...screensIn].filter((r) => !done.has(r.pair_id));
  const answer = async (id: string, ok: boolean) => {
    setBusy(id);
    const dev = devicesIn.some((r) => r.pair_id === id);
    const path = dev ? (ok ? "adp/approve" : "adp/reject") : ok ? "screens/approve" : "screens/reject";
    const r = await api(path, { pair_id: id }).catch(() => ({ error: "failed" }));
    setBusy("");
    if (r.error) { toast(r.error, true); return; }
    setDone((d) => new Set(d).add(id));
  };
  if (!reqs.length) return null;
  return (
    <div className="screenreq">
      {reqs.map((r) => (
        <div className="frame" key={r.pair_id}><h2>{t(r.dev ? "New device" : "New screen")}</h2>
          <p><b style={{ color: "#fff" }}>{r.name}</b> {t("wants to be added")} · {r.source}<br />{t("Approve if the code on that screen is the same:")}{" "}
            <b className="code">{r.code.slice(0, 3)} {r.code.slice(3)}</b></p>
          <div className="row2">
            <button className="gbtn ghost" disabled={busy === r.pair_id} onClick={() => void answer(r.pair_id, false)}>{t("Reject")}</button>
            <button className="gbtn" disabled={busy === r.pair_id} onClick={() => void answer(r.pair_id, true)}>{t("Codes match, approve")}</button>
          </div>
        </div>
      ))}
    </div>
  );
}
