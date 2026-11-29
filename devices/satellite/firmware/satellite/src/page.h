// The device's own settings page (served at http://<device>:8091/), linked from Aurora > Devices.
#pragma once

static const char PAGE_HTML[] PROGMEM = R"HTML(<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Voice satellite</title>
<style>
  :root { --bg:#0b0f14; --card:#131a22; --line:#223040; --fg:#e6edf3; --mut:#8b9bb0; --acc:#3d8bff; --ok:#2ecc71; --bad:#e74c3c; }
  * { box-sizing: border-box; }
  body { margin:0; background:var(--bg); color:var(--fg); font:15px system-ui,-apple-system,"Segoe UI",sans-serif; }
  header { padding:18px 18px 6px; }
  h1 { margin:0; font-size:20px; } .sub { color:var(--mut); font-size:13px; margin-top:4px; }
  main { padding:8px 12px 30px; max-width:640px; margin:auto; }
  .card { background:var(--card); border:1px solid var(--line); border-radius:12px; padding:14px 16px; margin:12px 0; }
  .card h2 { margin:0 0 10px; font-size:15px; letter-spacing:.3px; }
  .row { display:flex; align-items:center; gap:12px; padding:9px 0; border-top:1px solid var(--line); }
  .row:first-of-type { border-top:0; }
  .grow { flex:1; } .hint { color:var(--mut); font-size:12px; margin-top:2px; }
  input[type=range] { width:170px; accent-color:var(--acc); }
  select, input[type=text] { background:#0e141b; color:var(--fg); border:1px solid var(--line); border-radius:8px; padding:7px 9px; font:inherit; }
  input[type=color] { width:44px; height:30px; border:0; background:none; padding:0; }
  button { background:#1d2a38; color:var(--fg); border:1px solid var(--line); border-radius:8px; padding:7px 12px; font:inherit; cursor:pointer; }
  button.p { background:var(--acc); border-color:var(--acc); }
  .val { min-width:42px; text-align:right; color:var(--mut); font-variant-numeric:tabular-nums; }
  .sw { position:relative; width:46px; height:26px; flex:none; }
  .sw input { opacity:0; width:0; height:0; }
  .sw span { position:absolute; inset:0; background:#2a3646; border-radius:20px; transition:.15s; }
  .sw span:before { content:""; position:absolute; width:20px; height:20px; left:3px; top:3px; background:#fff; border-radius:50%; transition:.15s; }
  .sw input:checked + span { background:var(--acc); } .sw input:checked + span:before { transform:translateX(20px); }
  .grid { display:grid; grid-template-columns:1fr 1fr; gap:6px 14px; font-size:13px; }
  .grid div:nth-child(odd) { color:var(--mut); }
  .dot { display:inline-block; width:9px; height:9px; border-radius:50%; margin-right:6px; vertical-align:0; }
  #toast { position:fixed; left:50%; bottom:18px; transform:translateX(-50%); background:#1d2a38; border:1px solid var(--line);
           padding:8px 14px; border-radius:10px; opacity:0; transition:.2s; pointer-events:none; }
  #toast.on { opacity:1; }
</style></head><body>
<header><h1 id="name">Voice satellite</h1><div class="sub" id="sub">loading…</div></header>
<main>
  <div class="card"><h2>Status</h2><div class="grid" id="info"></div></div>

  <div class="card"><h2>Aurora</h2>
    <div id="adp_paired" style="display:none">
      <div class="row"><div class="grow"><span id="adp_state"></span><div class="hint" id="adp_detail"></div></div>
        <button id="unpair">Unpair</button></div>
    </div>
    <div id="adp_unpaired" style="display:none">
      <div class="row"><div class="grow">Aurora's address<div class="hint">The hub (Raspberry Pi), e.g. 192.168.0.4. Port 8097 unless you add another.</div></div>
        <input type="text" id="hub_addr" style="width:150px"><button class="p" id="pair">Pair</button></div>
      <div class="hint" id="adp_err" style="color:var(--bad)"></div>
    </div>
    <div id="adp_pairing" style="display:none">
      <div class="row"><div class="grow">Pairing code<div class="hint">Open Aurora › Devices and approve the request showing the same code.</div></div>
        <span id="adp_code" style="font:600 26px ui-monospace,monospace;letter-spacing:3px"></span><button id="cancel">Cancel</button></div>
    </div>
  </div>

  <div class="card"><h2>Sound</h2>
    <div class="row"><div class="grow">Volume<div class="hint">Volume of replies and announcements.</div></div>
      <input type="range" id="volume" min="0" max="100" step="5"><span class="val" id="volume_v"></span></div>
    <div class="row"><div class="grow">Voice boost<div class="hint">Lifts the quiet parts of speech (like radio); louder without distortion.</div></div>
      <select id="boost"><option value="0">Off</option><option value="1">Medium</option><option value="2">Strong</option></select></div>
    <div class="row"><div class="grow">Speaker<div class="hint">When off, announcements play on another device.</div></div>
      <label class="sw"><input type="checkbox" id="spk"><span></span></label></div>
    <div class="row"><div class="grow">Test sound</div><button id="t_sound">Play</button></div>
  </div>

  <div class="card"><h2>Microphone and wake</h2>
    <div class="row"><div class="grow">Microphone<div class="hint">When off, the device never listens (red dot on the ring).</div></div>
      <label class="sw"><input type="checkbox" id="mic"><span></span></label></div>
    <div class="row"><div class="grow">Wake on the wake word<div class="hint" id="ww_hint">Aurora chooses the word.</div></div>
      <label class="sw"><input type="checkbox" id="wake"><span></span></label></div>
    <div class="row"><div class="grow">Sensitivity<div class="hint">High: wakes more easily, but false wakes go up.</div></div>
      <input type="range" id="sens" min="1" max="10" step="1"><span class="val" id="sens_v"></span></div>
  </div>

  <div class="card"><h2>LED ring</h2>
    <div class="row"><div class="grow">Brightness</div>
      <input type="range" id="bright" min="5" max="100" step="5"><span class="val" id="bright_v"></span></div>
    <div class="row"><div class="grow">Color while listening</div><input type="color" id="color"></div>
    <div class="row"><div class="grow">Small dot while idle<div class="hint">A dim dot that shows it is ready.</div></div>
      <label class="sw"><input type="checkbox" id="idle"><span></span></label></div>
    <div class="row"><div class="grow">Color test</div><button id="t_led">Show</button></div>
  </div>

  <div class="card"><h2>Button</h2>
    <div class="row"><div class="grow">Short press</div>
      <select id="btn_short"><option value="talk">Start talking</option><option value="stop">Only silences</option><option value="none">Nothing</option></select></div>
    <div class="row"><div class="grow">Long press (1.5 s)</div>
      <select id="btn_long"><option value="mute">Microphone on / off</option><option value="none">Nothing</option></select></div>
    <div class="hint" style="padding-top:6px">A short press while it speaks always silences it.</div>
  </div>

  <div class="card"><h2>Device</h2>
    <div class="row"><div class="grow">Name</div><input type="text" id="devname" maxlength="32" style="width:170px"><button id="save_name">Save</button></div>
    <div class="row"><div class="grow">Restart</div><button id="restart">Restart</button></div>
  </div>
</main>
<div id="toast"></div>
<script>
const $ = (id) => document.getElementById(id);
let S = null, busy = false;
function toast(t) { const e = $("toast"); e.textContent = t; e.classList.add("on"); clearTimeout(e._t); e._t = setTimeout(() => e.classList.remove("on"), 1600); }
async function api(path, body) {
  const r = await fetch(path, body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  return r.json();
}
function hex(n) { return "#" + n.toString(16).padStart(6, "0"); }
function show(s) {
  S = s; const c = s.settings, i = s.info;
  $("name").textContent = i.name; $("sub").textContent = `${i.id} · ${i.ip} · v${i.version}`;
  const dot = (ok) => `<span class="dot" style="background:${ok ? "var(--ok)" : "var(--bad)"}"></span>`;
  $("info").innerHTML = [
    ["Aurora", `${dot(i.hub_ok)}${i.paired ? (i.hub_ok ? "connected" : "unreachable") : "not paired"}`],
    ["Wi-Fi", `${i.ssid} (${i.rssi} dBm)`], ["Uptime", fmtUp(i.uptime_s)],
    ["Wake word", i.wake_ready ? i.wake_word : "failed to load"], ["Memory", `${Math.round(i.heap / 1024)} KB free`], ["Last restart", i.reset],
  ].map(([k, v]) => `<div>${k}</div><div>${v}</div>`).join("");
  const a = s.adp, st = { unpaired: "Not paired", pairing: "Pairing", connecting: "Connecting…", connected: "Connected", offline: "Not reachable" }[a.state];
  $("adp_paired").style.display = ["connecting", "connected", "offline"].includes(a.state) ? "" : "none";
  $("adp_unpaired").style.display = a.state === "unpaired" ? "" : "none";
  $("adp_pairing").style.display = a.state === "pairing" ? "" : "none";
  $("adp_state").innerHTML = `${dot(a.state === "connected")}${st}`;
  $("adp_detail").textContent = a.device_id ? `${a.hub} at ${a.hub_addr} · this device is "${a.device_id}"` +
    (a.state === "connected" ? ` · Aurora ${a.listen ? "listens here" : "does not listen here"}, ${a.speak ? "speaks here" : "does not speak here"}` : "") +
    (a.error && a.state !== "connected" ? ` · ${a.error}` : "") : "";
  $("adp_code").textContent = a.code ? a.code.slice(0, 3) + " " + a.code.slice(3) : "…";
  $("adp_err").textContent = a.error || "";
  if (document.activeElement !== $("hub_addr") && !$("hub_addr").value) $("hub_addr").value = a.last_hub || "";
  const src = i.wake_from_hub ? "its model from Aurora" : "built into this device";
  $("ww_hint").textContent = a.wake_word && a.wake_word !== i.wake_word
    ? (i.wake_note ? `Aurora chose "${a.wake_word}": ${i.wake_note}.` : `Aurora chose "${a.wake_word}"; this device has no model for it and keeps "${i.wake_word}".`)
    : `"${i.wake_word}", chosen in Aurora's settings (${src}).`;
  if (busy) return;
  $("volume").value = Math.round(c.volume * 100); $("volume_v").textContent = $("volume").value + "%";
  $("spk").checked = c.speaker; $("mic").checked = c.mic; $("wake").checked = c.wake;
  $("sens").value = c.wake_sens; $("sens_v").textContent = c.wake_sens;
  $("bright").value = c.bright; $("bright_v").textContent = c.bright + "%";
  $("color").value = hex(c.listen_color); $("idle").checked = c.idle_dot;
  $("btn_short").value = c.btn_short; $("btn_long").value = c.btn_long;
  $("boost").value = c.boost;
  if (document.activeElement !== $("devname")) $("devname").value = i.name;
}
function fmtUp(s) { const h = Math.floor(s / 3600), m = Math.floor(s / 60) % 60; return h ? `${h} h ${m} min` : `${m} min`; }
async function set(patch, msg) { busy = true; try { show(await api("/api/settings", patch)); if (msg) toast(msg); } catch (e) { toast("Could not save"); } busy = false; }
function slider(id, key, scale, label) {
  $(id).addEventListener("input", () => { $(id + "_v").textContent = $(id).value + (id === "volume" || id === "bright" ? "%" : ""); });
  $(id).addEventListener("change", () => set({ [key]: +$(id).value / scale }, label));
}
slider("volume", "volume", 100, "Volume saved"); slider("bright", "bright", 1, "Brightness saved"); slider("sens", "wake_sens", 1, "Sensitivity saved");
$("spk").onchange = () => set({ speaker: $("spk").checked }, $("spk").checked ? "Speaker on" : "Speaker off");
$("mic").onchange = () => set({ mic: $("mic").checked }, $("mic").checked ? "Microphone on" : "Microphone off");
$("wake").onchange = () => set({ wake: $("wake").checked }, "Saved");
$("idle").onchange = () => set({ idle_dot: $("idle").checked }, "Saved");
$("color").onchange = () => set({ listen_color: parseInt($("color").value.slice(1), 16) }, "Color saved");
$("btn_short").onchange = () => set({ btn_short: $("btn_short").value }, "Saved");
$("boost").onchange = () => set({ boost: +$("boost").value }, "Voice boost saved");
$("btn_long").onchange = () => set({ btn_long: $("btn_long").value }, "Saved");
$("save_name").onclick = () => set({ name: $("devname").value.trim() }, "Name saved");
$("t_sound").onclick = () => api("/api/test", { what: "sound" }).then(() => toast("Playing"));
$("t_led").onclick = () => api("/api/test", { what: "led" }).then(() => toast("Look at the ring"));
$("pair").onclick = () => api("/api/adp/pair", { addr: $("hub_addr").value.trim() }).then(() => { toast("Asking Aurora…"); poll(); });
$("cancel").onclick = () => api("/api/adp/cancel", {}).then(poll);
$("unpair").onclick = () => { if (confirm("Unpair from Aurora? You can pair again later.")) api("/api/adp/unpair", {}).then(() => { toast("Unpaired"); poll(); }); };
$("restart").onclick = () => { if (confirm("Restart the device?")) api("/api/restart", {}).then(() => toast("Restarting…")); };
async function poll() { try { show(await api("/api/state")); } catch (e) { $("sub").textContent = "device unreachable"; } }
poll(); setInterval(poll, 2000);
</script></body></html>)HTML";
