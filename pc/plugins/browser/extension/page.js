// Functions that run inside a page (Firefox: tabs.executeScript of their source with the arguments; Chromium: this
// file injected, then the function called): reading and acting on
// the page without the mouse or the keyboard, so the browser never has to come to the front.

/* eslint-disable no-unused-vars */

var PAGE = {};        // var: Chromium injects this file again before each call

// What a page shows: text (innerText: only what is rendered), html, links, fields, or the elements' tooltips.
PAGE.read = function (a) {
  const root = a.selector ? document.querySelector(a.selector) : document.body;
  if (!root) return {error: `no element ${a.selector}`};
  const max = a.max || 12000;
  const out = {title: document.title, url: location.href};
  const label = (el) => (el.getAttribute("aria-label") || el.innerText || el.value || el.getAttribute("placeholder")
    || el.getAttribute("title") || el.getAttribute("name") || "").trim().replace(/\s+/g, " ").slice(0, 120);
  if (a.mode === "html") {
    out.html = root.outerHTML.slice(0, max);
  } else if (a.mode === "links") {
    out.links = [...root.querySelectorAll("a[href]")].filter((x) => x.offsetParent !== null || x.getClientRects().length)
      .slice(0, 300).map((x) => ({text: label(x), href: x.href}));
  } else if (a.mode === "fields") {
    out.fields = [...root.querySelectorAll("input, textarea, select, button, [role=button], [contenteditable=true]")]
      .filter((x) => x.getClientRects().length).slice(0, 200).map((x) => ({
        tag: x.tagName.toLowerCase(), type: x.type || x.getAttribute("role") || "", label: label(x),
        value: x.type === "password" ? (x.value ? "•••" : "") : (x.value || "").slice(0, 200),
        name: x.name || x.id || ""}));
  } else {
    out.text = (root.innerText || "").replace(/\n{3,}/g, "\n\n").slice(0, max);
    if ((root.innerText || "").length > max) out.more = true;
  }
  if (a.details) {
    out.tooltips = [...root.querySelectorAll("[title]")].filter((x) => x.getAttribute("title").trim())
      .slice(0, 200).map((x) => `${label(x) || x.tagName.toLowerCase()} [${x.getAttribute("title").trim().slice(0, 200)}]`);
  }
  return out;
};

// Find one element by a CSS selector or by its text (exact first, then the smallest one containing it).
PAGE.find = function (a) {
  if (a.selector) return document.querySelector(a.selector);
  const f = a.fold || {};                // Aurora's language's folding (background.js)
  const fold = (s) => {
    let x = s || "";
    for (const [k, v] of Object.entries(f.lower || {})) x = x.split(k).join(v);
    x = x.toLowerCase();
    for (const [k, v] of Object.entries(f.ascii || {})) x = x.split(k).join(v);
    return x.normalize("NFD").replace(/[̀-ͯ]/g, "").replace(/\s+/g, " ").trim();
  };
  const want = fold(a.text);
  if (!want) return null;
  const all = [...document.querySelectorAll("a, button, input, textarea, select, label, [role], [onclick], [tabindex], span, div, td, th, li, p, h1, h2, h3, h4, img, svg")];
  const text = (el) => fold(el.getAttribute("aria-label") || el.innerText || el.value || el.getAttribute("placeholder")
    || el.getAttribute("title") || el.getAttribute("alt") || "");
  const shown = (el) => el.getClientRects().length > 0;
  let hits = all.filter((el) => shown(el) && text(el) === want);
  if (!hits.length) hits = all.filter((el) => shown(el) && text(el).includes(want));
  if (!hits.length) {
    // a name heard wrong ("lilgrande" for LilGranade#3289): letters and digits only, a "#1234" tag dropped, and the
    // clearly closest short text when no other is as close
    const norm = (s) => fold(s).replace(/#\d+\s*$/, "").replace(/[^a-z0-9]/g, "");
    const w = norm(a.text);
    const sim = (x, y) => {
      const d = Array.from({length: y.length + 1}, (_, j) => j);
      for (let i = 1; i <= x.length; i++) {
        let prev = d[0];
        d[0] = i;
        for (let j = 1; j <= y.length; j++) {
          const t = d[j];
          d[j] = Math.min(d[j] + 1, d[j - 1] + 1, prev + (x[i - 1] === y[j - 1] ? 0 : 1));
          prev = t;
        }
      }
      return 1 - d[y.length] / Math.max(x.length, y.length, 1);
    };
    const cands = all.filter((el) => shown(el) && text(el).length <= 60 && norm(text(el)));
    const scored = cands.map((el) => [sim(w, norm(text(el))), el]).sort((p, q) => q[0] - p[0]);
    const best = scored[0];
    const rival = scored.find(([s, el]) => !best[1].contains(el) && !el.contains(best[1]) && norm(text(el)) !== norm(text(best[1])));
    if (best && best[0] >= 0.75 && (!rival || best[0] - rival[0] >= 0.08)) hits = [best[1]];
  }
  if (!hits.length) return null;
  // the innermost: an element none of whose children also matches; buttons and links before plain text
  const inner = hits.filter((el) => !hits.some((o) => o !== el && el.contains(o)));
  const pref = inner.find((el) => /^(A|BUTTON|INPUT|TEXTAREA|SELECT)$/.test(el.tagName) || el.getAttribute("role"));
  return (pref || inner[0] || hits[0]);
};

// Click, fill, press, select, scroll or hover one element; hover also takes many texts and returns what appeared.
PAGE.act = async function (a) {
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const describe = (el) => ({tag: el.tagName.toLowerCase(),
    text: (el.getAttribute("aria-label") || el.innerText || el.value || "").trim().replace(/\s+/g, " ").slice(0, 120)});
  const mouse = (el, type, extra = {}) => {
    const r = el.getBoundingClientRect();
    el.dispatchEvent(new MouseEvent(type, {bubbles: true, cancelable: true, view: window, clientX: r.left + r.width / 2,
      clientY: r.top + r.height / 2, ...extra}));
  };
  const pointer = (el, type) => {
    try {
      const r = el.getBoundingClientRect();
      el.dispatchEvent(new PointerEvent(type, {bubbles: true, cancelable: true, pointerType: "mouse",
        clientX: r.left + r.width / 2, clientY: r.top + r.height / 2}));
    } catch (e) { /* no PointerEvent */ }
  };

  const el = PAGE.find(a);
  if (!el) return {error: `no element ${a.selector || JSON.stringify(a.text)}`};
  el.scrollIntoView({block: "center"});
  if (a.action === "click") {
    // The answer first, the click after it: a click that leaves the page (a link, an order's details) took the
    // script's answer with it, and the browser never answered act (2026-11-29, Trendyol, 60 s twice). The extension
    // waits for what the click loads.
    const d = describe(el);
    setTimeout(() => {
      pointer(el, "pointerdown"); mouse(el, "mousedown"); pointer(el, "pointerup"); mouse(el, "mouseup");
      el.click();
    }, 0);
    return {done: "click", element: d};
  } else if (a.action === "fill") {
    el.focus();
    const proto = el.tagName === "TEXTAREA" ? HTMLTextAreaElement.prototype
      : el.tagName === "SELECT" ? HTMLSelectElement.prototype : HTMLInputElement.prototype;
    if (el.isContentEditable) {
      el.textContent = a.value ?? "";
    } else {
      // the native setter: React and others keep their own value otherwise
      Object.getOwnPropertyDescriptor(proto, "value").set.call(el, a.value ?? "");
    }
    el.dispatchEvent(new Event("input", {bubbles: true}));
    el.dispatchEvent(new Event("change", {bubbles: true}));
  } else if (a.action === "press") {
    el.focus();
    const key = a.value || "Enter";
    for (const type of ["keydown", "keypress", "keyup"]) {
      el.dispatchEvent(new KeyboardEvent(type, {key, code: key, bubbles: true, cancelable: true,
        keyCode: key === "Enter" ? 13 : 0, which: key === "Enter" ? 13 : 0}));
    }
    if (key === "Enter" && el.form) {
      const f = el.form;          // a form sent leaves the page: answered first, as for a click
      setTimeout(() => (f.requestSubmit ? f.requestSubmit() : f.submit()), 0);
      return {done: "press", element: describe(el)};
    }
  } else if (a.action === "select") {
    const opt = [...(el.options || [])].find((o) => o.text.trim() === a.value || o.value === a.value);
    if (!opt) return {error: `no option ${a.value}`};
    el.value = opt.value;
    el.dispatchEvent(new Event("change", {bubbles: true}));
  } else if (a.action === "scroll") {
    // scrolled into view above; "down" / "up" scroll the page instead
    if (a.value === "down") window.scrollBy(0, innerHeight * 0.8);
    if (a.value === "up") window.scrollBy(0, -innerHeight * 0.8);
  } else {
    return {error: `unknown action ${a.action}`};
  }
  await sleep(a.wait || 300);
  return {done: a.action, element: describe(el), url: location.href, title: document.title};
};

// Hover in two steps, the waiting done by the extension: a background tab's own timers are slowed to a second or more.
// start: the pointer events on the element (and, with react, the element's React onMouseEnter itself: some apps
// ignore events the page did not get from a real mouse), and a watch on what the page adds.
PAGE.hoverStart = function (a) {
  const el = PAGE.find(a);
  if (!el) return {error: "not found"};
  el.scrollIntoView({block: "center"});
  const st = window.__auroraHover = {el, added: [], before: document.body.innerText};
  st.obs = new MutationObserver((ms) => ms.forEach((m) => m.addedNodes.forEach((n) => {
    const s = (n.innerText || n.textContent || "").trim();
    if (s) st.added.push(s);
  })));
  st.obs.observe(document.body, {childList: true, subtree: true, characterData: true});
  const r = el.getBoundingClientRect();
  const at = {bubbles: true, cancelable: true, clientX: r.left + r.width / 2, clientY: r.top + r.height / 2};
  for (const type of ["pointerover", "pointerenter"]) {
    try { el.dispatchEvent(new PointerEvent(type, {...at, pointerType: "mouse"})); } catch (e) { /* none */ }
  }
  el.dispatchEvent(new MouseEvent("mouseover", {...at, relatedTarget: document.documentElement}));
  el.dispatchEvent(new MouseEvent("mouseenter", {...at, bubbles: false}));
  el.dispatchEvent(new MouseEvent("mousemove", at));
  let react = 0;
  if (a.react) {
    for (let n = el; n && n !== document.body; n = n.parentElement) {
      const w = n.wrappedJSObject || n;
      const k = Object.keys(w).find((x) => x.startsWith("__reactProps$"));
      const props = k && w[k];
      for (const h of ["onMouseEnter", "onMouseOver", "onPointerEnter"]) {
        if (props && typeof props[h] === "function") {
          try { props[h](typeof cloneInto === "function" ? cloneInto({type: "mouseenter", clientX: at.clientX, clientY: at.clientY}, window) : {type: "mouseenter", clientX: at.clientX, clientY: at.clientY}); react++; }
          catch (e) { /* its own error */ }
        }
      }
    }
  }
  return {name: (el.innerText || el.getAttribute("aria-label") || "").trim().replace(/\s+/g, " ").slice(0, 80), react};
};

// end: what appeared (added nodes, else the lines of text that are new), the element's tooltip; then the pointer out.
PAGE.hoverEnd = function (a) {
  const st = window.__auroraHover;
  if (!st) return {error: "no hover"};
  st.obs.disconnect();
  const NL = String.fromCharCode(10);
  let appeared = st.added.join(NL);
  if (!appeared) {
    const old = new Set(st.before.split(NL));
    appeared = document.body.innerText.split(NL).filter((l) => l.trim() && !old.has(l)).join(NL);
  }
  const el = st.el;
  const title = el.getAttribute("title") || el.closest("[title]")?.getAttribute("title") || "";
  const r = el.getBoundingClientRect();
  const at = {bubbles: true, cancelable: true, clientX: r.left + r.width / 2, clientY: r.top + r.height / 2};
  for (const type of ["pointerout", "pointerleave"]) {
    try { el.dispatchEvent(new PointerEvent(type, {...at, pointerType: "mouse"})); } catch (e) { /* none */ }
  }
  el.dispatchEvent(new MouseEvent("mouseout", {...at, relatedTarget: document.documentElement}));
  el.dispatchEvent(new MouseEvent("mouseleave", {...at, bubbles: false}));
  if (a.react) {
    for (let n = el; n && n !== document.body; n = n.parentElement) {
      const w = n.wrappedJSObject || n;
      const k = Object.keys(w).find((x) => x.startsWith("__reactProps$"));
      const props = k && w[k];
      if (props && typeof props.onMouseLeave === "function") {
        try { props.onMouseLeave(typeof cloneInto === "function" ? cloneInto({type: "mouseleave"}, window) : {type: "mouseleave"}); } catch (e) { /* its own error */ }
      }
    }
  }
  window.__auroraHover = null;
  return {appeared: appeared.split(NL).map((l) => l.trim()).filter(Boolean).join(" · ").slice(0, 600),
    ...(title ? {title} : {})};
};

// Any script on the page (the page's own objects through window.wrappedJSObject): the result must be JSON-like.
PAGE.script = async function (a) {
  const fn = new Function("args", `return (async () => { ${a.code} })()`);
  return {result: await fn(a.args || {})};
};
