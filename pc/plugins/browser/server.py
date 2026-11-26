"""Browser plugin: Aurora's extension in the user's browsers (Zen, Firefox, Chrome, Edge, Brave), so pages are opened,
read and used in the background without bringing the browser forward or moving the mouse. The link itself is in the
app (browserlink.py: the extension connects to it); this gives the assistant its tool."""

import base64
import io
import logging
import threading
import time

from aurora_plugin import Plugin, unmask

p = Plugin("browser")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("browser")

# ---- the live view: the tab the assistant works in, as a picture on Aurora's screen, step by step and for a while
# after (a page loading, an answer being written). Work in a hidden tab was invisible: the user saw only words
# (2026-11-26). Zen and Firefox take a tab's picture without showing it; Chrome, Edge and Brave only the tab on
# screen, so there the view shows only such a tab.
VIEW_ID = "view"
VIEW_EVERY_S = 2.0          # a new picture this often while it works
VIEW_WATCH_S = 35           # and this long after its last step
VIEW_STAY_S = 12            # then the last picture stays this long, and goes
VIEW_WIDTH = 1280           # pictures are made this wide at most (a 4K tab is megabytes)
VIEW_OPS = ("open", "act", "show")
_view = {"tab": None, "browser": None, "last": 0.0, "running": False}
_view_lock = threading.Lock()


def _view_on():
    return p.settings.get("live_view", True) is not False


def _shrink(data):
    """The tab's picture, at most VIEW_WIDTH wide, as JPEG (base64)."""
    try:
        from PIL import Image
        im = Image.open(io.BytesIO(base64.b64decode(data)))
        if im.width > VIEW_WIDTH:
            im = im.resize((VIEW_WIDTH, round(im.height * VIEW_WIDTH / im.width)), Image.LANCZOS)
        out = io.BytesIO()
        im.convert("RGB").save(out, "JPEG", quality=62, optimize=True)
        return base64.b64encode(out.getvalue()).decode()
    except Exception:  # noqa: BLE001 - no Pillow, an odd picture: as it came
        return data


def _watch(result, browser):
    """A step in a tab went well: show that tab, and keep showing it for a while."""
    if not _view_on() or not isinstance(result, dict):
        return
    tab = result.get("tab") if isinstance(result.get("tab"), dict) else result
    if not tab.get("id"):
        return
    with _view_lock:
        _view.update(tab=tab["id"], browser=browser, last=time.time())
        if _view["running"]:
            return
        _view["running"] = True
    threading.Thread(target=_view_loop, name="live-view", daemon=True).start()


def _view_loop():
    import browserclient
    shown, sent = False, None
    try:
        while True:
            with _view_lock:
                tab, browser, last = _view["tab"], _view["browser"], _view["last"]
            idle = time.time() - last
            if idle > VIEW_WATCH_S + VIEW_STAY_S or not _view_on():
                break
            if idle <= VIEW_WATCH_S:
                try:
                    r = browserclient.call("shot", 20, browser=browser, tab=tab, quality=80)
                except browserclient.BrowserError as e:
                    # Chrome and its kin: no picture of a tab that is not on screen; a closed tab
                    log.info("live view: no picture (%s)", e)
                    if not shown:
                        break
                    r = None
                if r and r.get("image") and r["image"] != sent:
                    sent = r["image"]
                    title = str((r.get("tab") or {}).get("title") or "")[:60]
                    # big, on the stage: the picture is the point (a tile at the side was too small to read)
                    panel = {"id": VIEW_ID, "icon": "globe", "keep": True, "where": "full",
                             "blocks": [{"image": {"src": "data:image/jpeg;base64," + _shrink(sent), "alt": title}}]}
                    if title:
                        panel["title"] = title
                    out = p.show(panel)
                    if out.get("closed"):
                        break                   # the user closed it: not again for this work
                    shown = shown or bool(out.get("ok"))
            time.sleep(VIEW_EVERY_S)
    except Exception:  # noqa: BLE001 - the view must never break the tool
        log.exception("live view")
    finally:
        with _view_lock:
            _view["running"] = False
        if shown:
            try:
                p.hide(VIEW_ID)
            except Exception:  # noqa: BLE001
                pass


@p.tool("The browser in the background (Aurora's extension in Zen, Firefox, Chrome, Edge or Brave): read and use "
        "web pages WITHOUT bringing the browser forward or moving the mouse, so the user is not disturbed. tabs: every "
        "open tab of every window and Zen workspace (query: title or address words); open: an address or a search URL in Aurora's own tab (the same "
        "tab every time, hidden from the user's tab bar; never a new tab); read: a tab's text (mode links / fields / "
        "html, details: tooltips); act: click / fill / press / select / scroll / hover (texts: many names in one "
        "call, returns what appeared on each, e.g. a hover card); script: JavaScript in the page (a video's volume, "
        "a value act cannot reach); shot: a picture of a tab; show: bring a tab to "
        "the screen (only when the user wants to see it). tab: empty = Aurora's own tab, an id from tabs, or title "
        "words of one of the user's tabs. browser: zen / firefox / chrome / edge / brave when more than one "
        "has the extension (empty: the one the user is in). To show a site to the user use the PC's open_url instead.",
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
    if op in VIEW_OPS:
        _watch(r, browser or None)
    if op == "shot":
        return ("content", [{"type": "text", "text": f"{r['tab'].get('title')} — {r['tab'].get('url')}"},
                            {"type": "image", "mimeType": "image/jpeg", "data": r["image"]}])
    return r


if __name__ == "__main__":
    p.run()
