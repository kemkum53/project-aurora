"""Browser plugin: Aurora's extension in the user's browsers (Zen, Firefox, Chrome, Edge, Brave), so pages are opened,
read and used in the background without bringing the browser forward or moving the mouse. The link itself is in the
app (browserlink.py: the extension connects to it); this gives the assistant its tool."""

import logging

from aurora_plugin import Plugin, unmask

p = Plugin("browser")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


# The video on a page: the one that has loaded (YouTube keeps a hidden preview player too), played or paused.
MEDIA_JS = """
const vs = [...document.querySelectorAll('video')];
const v = vs.find((x) => x.readyState > 0 && x.offsetParent !== null) || vs.find((x) => x.readyState > 0) || vs[0];
if (!v) return {error: 'no video on this page'};
const want = '__WANT__' === 'toggle' ? (v.paused ? 'play' : 'pause') : '__WANT__';
if (want === 'pause') v.pause();
else {
  try { await v.play(); } catch (e) {
    const b = document.querySelector('.ytp-play-button, [aria-label*="Play" i], [aria-label*="Oynat" i]');
    if (b) b.click(); else return {error: 'the page did not let the video start: ' + e.message};
    await new Promise((r) => setTimeout(r, 400));
  }
}
return {playing: !v.paused, at_s: Math.round(v.currentTime), of_s: Math.round(v.duration || 0), page: document.title};
"""


@p.tool("The browser in the background (Aurora's extension in Zen, Firefox, Chrome, Edge or Brave): read and use "
        "web pages WITHOUT bringing the browser forward or moving the mouse, so the user is not disturbed. tabs: every "
        "open tab of every window and Zen workspace (query: title or address words); open: an address or a search URL in Aurora's own tab (the same "
        "tab every time, hidden from the user's tab bar; never a new tab); read: a tab's text (mode links / fields / "
        "html, details: tooltips); act: click / fill / press / select / scroll / hover (texts: many names in one "
        "call, returns what appeared on each, e.g. a hover card); script: JavaScript in the page (a video's volume, "
        "a value act cannot reach); media: play or pause the video in a tab (value play / pause / toggle; tab: "
        "the user's tab with it, e.g. its title words): the way to start or stop a video, no script and no "
        "question to the user; shot: a picture of a tab; show: bring a tab to "
        "the screen (only when the user wants to see it). tab: empty = Aurora's own tab, an id from tabs, or title "
        "words of one of the user's tabs. browser: zen / firefox / chrome / edge / brave when more than one "
        "has the extension (empty: the one the user is in). To show something to the user: when one of their tabs "
        "already has that site (their YouTube), use that tab: click the link there (act) or open the address in it "
        "(open with that tab), then show it; the PC's open_url only when no tab has the site (it makes a new tab, "
        "2026-11-29). A video that opens plays by itself; to play or pause one, click its player (act), not a script.",
        {"op": {"type": "string", "enum": ["tabs", "open", "read", "act", "script", "media", "shot", "show", "close"]},
         "url": {"type": "string"}, "tab": {"type": "string"}, "query": {"type": "string"},
         "mode": {"type": "string", "enum": ["text", "links", "fields", "html"]}, "selector": {"type": "string"},
         "details": {"type": "boolean"},
         "action": {"type": "string", "enum": ["click", "fill", "press", "select", "scroll", "hover"]},
         "text": {"type": "string"}, "texts": {"type": "array", "items": {"type": "string"}},
         "value": {"type": "string"}, "browser": {"type": "string"},
         "code": {"type": "string", "description": "script: JavaScript, the body of an async function returning a "
                                                   "JSON-like value; the page's own objects in window.wrappedJSObject "
                                                   "(a video's volume, a player's API); in Chrome, Edge and Brave "
                                                   "they are on window itself, and a strict page may refuse scripts"}},
        required=["op"])
def web(op, url=None, tab=None, query=None, mode=None, selector=None, details=False, action=None, text=None,
        texts=None, value=None, code=None, browser=None):
    import browserclient
    browserclient.TAB_KEY = "assistant"           # the assistant's own tab, kept between requests
    if op in ("act", "script", "media", "open", "show", "close") and not p.can(
            "input" if op in ("act", "script", "media") else "web"):
        return {"error": f"web {op} is switched off on this PC"}
    args = {"tabs": dict(query=query, limit=40), "open": dict(url=url, tab=tab),
            "read": dict(tab=tab, mode=mode or "text", selector=selector, details=bool(details), max=8000),
            "act": dict(tab=tab, action=action, text=unmask(text) if text else None, texts=texts, selector=selector,
                        value=unmask(value) if value else None),
            "script": dict(tab=tab, code=code or ""),
            "shot": dict(tab=tab), "show": dict(tab=tab), "close": dict(tab=tab)}.get(op)
    if op == "media":
        # A fixed script of ours (not the model's): starting a video was a script the user had to say yes to, asked
        # as "browser web: shall I?" (2026-11-29).
        want = (value or "toggle").strip().lower()
        if want not in ("play", "pause", "toggle"):
            return {"error": "value: play, pause or toggle"}
        op, args = "script", dict(tab=tab, code=MEDIA_JS.replace("__WANT__", want))
    if args is None:
        return {"error": f"unknown op {op!r}"}
    try:
        r = browserclient.call(op, 60, browser=browser or None, **args)
    except browserclient.BrowserError as e:
        return {"error": str(e)}
    if op == "shot":
        return ("content", [{"type": "text", "text": f"{r['tab'].get('title')} — {r['tab'].get('url')}"},
                            {"type": "image", "mimeType": "image/jpeg", "data": r["image"]}])
    return r


if __name__ == "__main__":
    p.run()
