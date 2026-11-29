"""Browser plugin: Aurora's extension in the user's browsers (Zen, Firefox, Chrome, Edge, Brave), so pages are opened,
read and used in the background without bringing the browser forward or moving the mouse. The link itself is in the
app (browserlink.py: the extension connects to it); this gives the assistant its tool."""

import logging

from aurora_plugin import Plugin, unmask

p = Plugin("browser")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@p.tool("The browser in the background (Aurora's extension in Zen, Firefox, Chrome, Edge or Brave): read and use "
        "web pages WITHOUT bringing the browser forward or moving the mouse, so the user is not disturbed. tabs: every "
        "open tab of every window and Zen workspace (query: title or address words); open: an address or a search URL in Aurora's own tab (the same "
        "tab every time, hidden from the user's tab bar; never a new tab); read: a tab's text (mode links / fields / "
        "html, details: tooltips); act: click / fill / press / select / scroll / hover (texts: many names in one "
        "call, returns what appeared on each, e.g. a hover card); script: JavaScript in the page (a video's volume, "
        "a value act cannot reach); shot: a picture of a tab; show: bring a tab to "
        "the screen (only when the user wants to see it). tab: empty = Aurora's own tab, an id from tabs, or title "
        "words of one of the user's tabs. browser: zen / firefox / chrome / edge / brave when more than one "
        "has the extension (empty: the one the user is in). To show something to the user: when one of their tabs "
        "already has that site (their YouTube), use that tab: click the link there (act) or open the address in it "
        "(open with that tab), then show it; the PC's open_url only when no tab has the site (it makes a new tab, "
        "2026-11-29). A video that opens plays by itself; to play or pause one, click its player (act), not a script.",
        {"op": {"type": "string", "enum": ["tabs", "open", "read", "act", "script", "shot", "show", "close"]},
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
    if op in ("act", "script", "open", "show", "close") and not p.can("input" if op in ("act", "script") else "web"):
        return {"error": f"web {op} is switched off on this PC"}
    args = {"tabs": dict(query=query, limit=40), "open": dict(url=url, tab=tab),
            "read": dict(tab=tab, mode=mode or "text", selector=selector, details=bool(details), max=8000),
            "act": dict(tab=tab, action=action, text=unmask(text) if text else None, texts=texts, selector=selector,
                        value=unmask(value) if value else None),
            "script": dict(tab=tab, code=code or ""),
            "shot": dict(tab=tab), "show": dict(tab=tab), "close": dict(tab=tab)}.get(op)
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
