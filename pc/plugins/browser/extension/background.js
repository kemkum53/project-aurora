// Aurora's link in the browser: one WebSocket to Aurora PC on this computer (127.0.0.1, with the key the build
// wrote into config.js). Aurora asks, this does it with the tabs API, in the background:
//   tabs    every tab of every window (and Zen workspace: hidden from the screen, not from here)
//   open    an address in Aurora's own tab (one per task, reused: no new tab for every search), or in a given tab
//   read    the page's text, links, fields or html, and its tooltips
//   act     click, fill, press, select, scroll, hover (many names in one call: what appears while hovered)
//   shot    a picture of a tab without showing it (Chrome and Edge: only of the tab on screen)
//   show    bring a tab to the screen for the user; close
// Aurora's own tabs are kept out of the way unless asked to show them: hidden from the tab bar in Firefox and Zen,
// in a collapsed "Aurora" tab group in Chrome, Edge and Brave.
//
// One source for both families (pc/browserlink.py builds them): Firefox / Zen (manifest v2, background page with
// config.js and page.js loaded first) and Chromium (manifest v3, a service worker that loads them itself).

/* global AURORA, PAGE, importScripts */

if (typeof importScripts === "function") importScripts("config.js", "page.js");

const B = globalThis.browser || globalThis.chrome;
// The Chromium build (manifest v3): scripting and tab groups instead of tabs.executeScript and tabs.hide. Not told by
// globalThis.browser: Chrome has that name too now.
const CHROMIUM = B.runtime.getManifest().manifest_version === 3;
const OWN = {};                  // key -> tab id: Aurora's own tabs
const GROUP = {};                // Chromium: window id -> the collapsed "Aurora" tab group
let ws = null;
let retry = 1000;

// Loose matching. Aurora PC sends its language's folding with every request (args.fold: letters whose lower case
// differs, letters folded to ASCII), so a tab or a name matches the way it does in Aurora.
let FOLD = {};
const foldWith = (f, s) => {
  let x = s || "";
  for (const [k, v] of Object.entries((f && f.lower) || {})) x = x.split(k).join(v);
  x = x.toLowerCase();
  for (const [k, v] of Object.entries((f && f.ascii) || {})) x = x.split(k).join(v);
  return x.normalize("NFD").replace(/[̀-ͯ]/g, "");
};
const fold = (s) => foldWith(FOLD, s);

async function loadOwn() {
  const s = await B.storage.local.get("own");
  Object.assign(OWN, s.own || {});
}

function saveOwn() {
  B.storage.local.set({own: OWN});
}

function info(t) {
  return {id: t.id, title: t.title, url: t.url, active: t.active, hidden: !!t.hidden || (CHROMIUM && t.groupId >= 0
    && Object.values(GROUP).includes(t.groupId)), pinned: t.pinned, window: t.windowId, status: t.status,
    aurora: Object.values(OWN).includes(t.id), last: Math.round((Date.now() - (t.lastAccessed || Date.now())) / 1000)};
}

// The tab a request means: its id, words of its title or address, or (none / "aurora") the task's own tab.
function score(words, t) {
  const hay = fold(`${t.title} ${t.url}`);
  return words.every((w) => hay.includes(w)) ? words.length + (t.active ? 0.5 : 0) : 0;
}

async function resolve(a, create = false) {
  if (typeof a.tab === "number") return B.tabs.get(a.tab);
  if (a.tab && a.tab !== "aurora") {
    const words = fold(a.tab).split(/[^\p{L}\p{N}]+/u).filter((w) => w.length >= 2);
    const all = await B.tabs.query({});
    const best = all.map((t) => [score(words, t), t]).filter(([s]) => s > 0).sort((x, y) => y[0] - x[0])[0];
    if (!best) throw new Error(`no tab matches "${a.tab}"`);
    return best[1];
  }
  const key = a.key || "aurora";
  if (OWN[key] != null) {
    try {
      return await B.tabs.get(OWN[key]);
    } catch (e) {
      delete OWN[key];
      saveOwn();
    }
  }
  if (!create) throw new Error("Aurora has no tab of its own yet: open an address first");
  return null;
}

async function loaded(id, timeout = 20000) {
  const end = Date.now() + timeout;
  await new Promise((r) => setTimeout(r, 250));
  while (Date.now() < end) {
    const t = await B.tabs.get(id);
    if (t.status === "complete") return t;
    await new Promise((r) => setTimeout(r, 200));
  }
  return B.tabs.get(id);
}

// A function of page.js run in a tab. Firefox: its source with the arguments (tabs.executeScript). Chromium: page.js
// injected, then the function called (manifest v3 runs no code given as text in the extension's own world).
async function inPage(id, fn, args) {
  if (!CHROMIUM) {
    const code = `(${PAGE[fn].toString()})(${JSON.stringify(args)})`;
    const [res] = await B.tabs.executeScript(id, {code: `PAGE = {find: ${PAGE.find.toString()}};\n${code}`,
      runAt: "document_idle"});
    return res;
  }
  await B.scripting.executeScript({target: {tabId: id}, files: ["page.js"]});
  const [res] = await B.scripting.executeScript({target: {tabId: id}, func: (f, a) => PAGE[f](a), args: [fn, args]});
  return res && res.result;
}

// Chromium: a script in the page's own world, where its objects are (the page's security policy may forbid it).
async function inMain(id, code, args) {
  const [res] = await B.scripting.executeScript({target: {tabId: id}, world: "MAIN", args: [code, args || {}],
    func: async (c, a) => {
      const fn = new Function("args", `return (async () => { ${c} })()`);
      return {result: await fn(a)};
    }});
  return res && res.result;
}

// Aurora's own tab out of the user's way: hidden (Firefox, Zen) or in the window's collapsed "Aurora" group.
async function tuck(t) {
  if (!CHROMIUM) {
    try { await B.tabs.hide(t.id); } catch (e) { /* the active tab cannot be hidden */ }
    return;
  }
  if (t.active) return;
  const into = async (groupId) => {
    const gid = await B.tabs.group(groupId != null ? {tabIds: [t.id], groupId} : {tabIds: [t.id]});
    await B.tabGroups.update(gid, {title: "Aurora", color: "purple", collapsed: true});
    GROUP[t.windowId] = gid;
  };
  try {
    await into(GROUP[t.windowId]);
  } catch (e) {
    try { await into(null); } catch (e2) { /* a window that cannot have groups (a pop-up) */ }
  }
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// Each name: the pointer on it, a wait here (not in the page: its timers are slowed in the background), what came.
// If plain events bring nothing on the first one, the rest go through the page's React handlers too (Firefox: the
// page's objects are reachable from the extension there).
async function hover(id, a) {
  const texts = a.texts || [a.text];
  const out = [];
  let react = !!a.react && !CHROMIUM;
  for (const [i, t] of texts.entries()) {
    const sel = texts.length === 1 ? a.selector : null;
    let start = await inPage(id, "hoverStart", {text: t, selector: sel, react, fold: a.fold});
    if (start.error) { out.push({name: t, error: start.error}); continue; }
    await sleep(a.wait || 400);
    let end = await inPage(id, "hoverEnd", {react});
    if (!end.appeared && !react && !CHROMIUM && i === 0) {
      react = true;
      start = await inPage(id, "hoverStart", {text: t, selector: sel, react, fold: a.fold});
      await sleep(a.wait || 400);
      end = await inPage(id, "hoverEnd", {react});
    }
    out.push({name: start.name || t, ...end, ...(react ? {via: "react"} : {})});
  }
  return out;
}

const OPS = {
  async script(a) {
    const t = await resolve(a);
    return {tab: info(t), ...(CHROMIUM ? await inMain(t.id, a.code, a.args) : await inPage(t.id, "script", a))};
  },

  async hello() {
    return {version: B.runtime.getManifest().version};
  },

  async tabs(a) {
    let all = await B.tabs.query({});
    if (a.query) {
      const words = fold(a.query).split(/[^\p{L}\p{N}]+/u).filter((w) => w.length >= 2);
      all = all.filter((t) => score(words, t) > 0);
    }
    all.sort((x, y) => (y.lastAccessed || 0) - (x.lastAccessed || 0));
    return {tabs: all.slice(0, a.limit || 80).map(info), total: all.length};
  },

  async open(a) {
    if (!/^https?:\/\//.test(a.url || "") && !/^about:/.test(a.url || "")) throw new Error("url must be http(s)");
    let t = await resolve(a, true);
    if (t) {
      t = await B.tabs.update(t.id, {url: a.url, ...(a.show ? {active: true} : {})});
    } else {
      t = await B.tabs.create({url: a.url, active: !!a.show});
      OWN[a.key || "aurora"] = t.id;
      saveOwn();
    }
    if (!a.show && OWN[a.key || "aurora"] === t.id) await tuck(t);
    if (a.show) await OPS.show({tab: t.id});
    t = await loaded(t.id, a.timeout || 20000);
    return info(t);
  },

  async read(a) {
    const t = await resolve(a);
    if (a.wait) await loaded(t.id, a.wait);
    return {tab: info(t), ...(await inPage(t.id, "read", a))};
  },

  async act(a) {
    const t = await resolve(a);
    if (a.action === "hover") return {tab: info(t), hovered: await hover(t.id, a)};
    // A page that goes away under the script may still leave it unanswered: after 15 s the action counts as done
    // and the tab says where it went.
    const res = await Promise.race([inPage(t.id, "act", a),
      new Promise((r) => setTimeout(() => r({done: a.action, note: "the page changed while acting"}), 15000))]);
    if (a.action === "click" || a.action === "press") {
      await new Promise((r) => setTimeout(r, a.wait || 300));
      await loaded(t.id, 8000);
    }
    const now = await B.tabs.get(t.id);
    return {tab: info(now), ...res, url: now.url, title: now.title};
  },

  async shot(a) {
    const t = await resolve(a);
    let url;
    if (!CHROMIUM) {
      url = await B.tabs.captureTab(t.id, {format: "jpeg", quality: a.quality || 70});
    } else {
      if (!t.active) throw new Error("this browser takes a picture only of the tab on screen: read the page instead, or show it first");
      url = await B.tabs.captureVisibleTab(t.windowId, {format: "jpeg", quality: a.quality || 70});
    }
    return {tab: info(t), image: url.slice(url.indexOf(",") + 1)};
  },

  async show(a) {
    const t = await resolve(a);
    if (!CHROMIUM && t.hidden) await B.tabs.show(t.id);
    if (CHROMIUM && t.groupId >= 0 && Object.values(GROUP).includes(t.groupId)) {
      try { await B.tabs.ungroup(t.id); } catch (e) { /* already out */ }
    }
    await B.tabs.update(t.id, {active: true});
    await B.windows.update(t.windowId, {focused: true});
    return info(await B.tabs.get(t.id));
  },

  async close(a) {
    const t = await resolve(a);
    await B.tabs.remove(t.id);
    for (const k of Object.keys(OWN)) if (OWN[k] === t.id) delete OWN[k];
    saveOwn();
    return {closed: t.id};
  },

  // Aurora's own tabs that no task used for a while
  async tidy(a) {
    const keep = new Set(a.keep || []);
    let n = 0;
    for (const [k, id] of Object.entries(OWN)) {
      if (keep.has(k)) continue;
      try {
        const t = await B.tabs.get(id);
        if (Date.now() - (t.lastAccessed || 0) > (a.older_s || 1800) * 1000) {
          await B.tabs.remove(id);
          delete OWN[k];
          n++;
        }
      } catch (e) {
        delete OWN[k];
      }
    }
    saveOwn();
    return {closed: n};
  },

  // a newer version is in the folder Aurora PC keeps (Chromium, loaded unpacked): load it
  async reload() {
    setTimeout(() => B.runtime.reload(), 300);
    return {reloading: true};
  },
};

// Which browser this is, for Aurora PC's list: Zen, Firefox, Edge, Brave, Chrome...
async function who() {
  if (B.runtime.getBrowserInfo) {
    try { return (await B.runtime.getBrowserInfo()).name; } catch (e) { /* older */ }
  }
  const brands = ((navigator.userAgentData && navigator.userAgentData.brands) || []).map((b) => b.brand);
  if (navigator.brave) return "Brave";
  return brands.find((b) => !/Not.?A.?Brand|Chromium/i.test(b)) || (/Edg\//.test(navigator.userAgent) ? "Microsoft Edge" : "Chromium");
}

function send(obj) {
  if (ws && ws.readyState === 1) ws.send(JSON.stringify(obj));
}

async function connect() {
  if (ws) return;
  try {
    ws = new WebSocket(`ws://127.0.0.1:${AURORA.port}/browser`);
  } catch (e) {
    ws = null;
    setTimeout(connect, retry);
    return;
  }
  const name = await who();
  ws.onopen = async () => {
    retry = 1000;
    let focused = false;
    try { focused = !!(await B.windows.getLastFocused()).focused; } catch (e) { /* no window */ }
    send({t: "hello", key: AURORA.key, version: B.runtime.getManifest().version, name,
      family: CHROMIUM ? "chromium" : "firefox", browser: navigator.userAgent, focused});
  };
  ws.onmessage = async (ev) => {
    let msg;
    try { msg = JSON.parse(ev.data); } catch (e) { return; }
    if (!msg.id || !OPS[msg.op]) {
      if (msg.id) send({id: msg.id, ok: false, error: `unknown op ${msg.op}`});
      return;
    }
    try {
      if (msg.args && msg.args.fold) FOLD = msg.args.fold;
      const data = await OPS[msg.op](msg.args || {});
      send({id: msg.id, ok: true, data});
    } catch (e) {
      send({id: msg.id, ok: false, error: String(e && e.message || e)});
    }
  };
  ws.onclose = () => {
    ws = null;
    retry = Math.min(retry * 2, 15000);
    setTimeout(connect, retry);
  };
}

// The browser the user is in: Aurora uses that one when more than one has the extension.
B.windows.onFocusChanged.addListener((w) => {
  if (w !== B.windows.WINDOW_ID_NONE) send({t: "focus"});
});

// Chromium stops a quiet service worker after 30 s: a message every 20 s keeps the link (and the worker) alive, and
// an alarm each minute brings it back if it was stopped anyway.
setInterval(() => send({t: "ping"}), 20000);
B.alarms.create("aurora-link", {periodInMinutes: 1});
B.alarms.onAlarm.addListener(() => { if (!ws) connect(); });

loadOwn().then(connect);
