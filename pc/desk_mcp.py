"""The fast desktop tools (desk.py) as an MCP server for the agent's tasks, behind mcp_privacy.py
like the windows-mcp tools:

    python mcp_privacy.py -- python desk_mcp.py
"""

import desk
from aurora_plugin import Plugin

p = Plugin("desk")
WIN = {"type": "string", "description": "window: a word of its title or its app name (zen, steam, discord); "
                                        "default the front window"}


def _safe(fn):
    import inspect
    known = set(inspect.signature(fn).parameters)

    def wrapped(**a):
        try:
            return fn(**{k: v for k, v in a.items() if k in known})       # a stray argument is not a failure
        except desk.DeskError as e:
            return {"error": str(e)}
    wrapped.__name__ = fn.__name__
    return wrapped


@p.tool("Every open app window, front to back: title, app, monitor (left / middle / right / tv) and state "
        "(front, maximized, normal, minimized). Instant; use it instead of a screenshot to know what is open where.")
@_safe
def windows():
    return {"windows": [desk._public(w) for w in desk.windows()]}


@p.tool("Bring an app's window to the front (restores it when minimized). An app with no window (not running, "
        "or only in the tray like Steam) is started and its window awaited. Never hangs: fails fast when another "
        "app (a full-screen game) keeps the front.",
        {"app": {"type": "string", "description": "a word of the window title or the app name"}}, ["app"])
@_safe
def focus(app):
    return desk.focus(app)


@p.tool("Switch the browser ON SCREEN to an open tab by words of its title (the browser comes to the front), or "
        "open url in a new tab when no tab matches. Only when the user should see it: to read or use a page use "
        "web_tabs / web_open / web_read / web_act, which work in the background.",
        {"match": {"type": "string", "description": "words of the tab title (price board)"},
         "url": {"type": "string", "description": "full address to open when no tab matches"},
         "browser": {"type": "string", "description": "zen, chrome, msedge, firefox (default: the PC's default browser)"}})
@_safe
def tab(match=None, url=None, browser=None):
    return desk.tab(match, url, browser or None)


@p.tool("Find elements by their text in one window, with their centre (x, y), role and field value. Under 0.1 s; "
        "a window without an accessibility tree (Steam) is read with OCR, then it must be uncovered (focus it first).",
        {"text": {"type": "string"}, "window": WIN,
         "role": {"type": "string", "description": "button, edit, hyperlink, listitem, menuitem, tabitem, text, ..."},
         "exact": {"type": "boolean"}}, ["text"])
@_safe
def find(text, window=None, role=None, exact=False):
    return desk.find(text, window, role, bool(exact))


@p.tool("What can be acted on in one window: named buttons, fields (with their values), links, list and menu "
        "items, tabs, with positions. The fast replacement for a whole-screen Snapshot (under a second).",
        {"window": WIN, "roles": {"type": "array", "items": {"type": "string"}}})
@_safe
def elements(window=None, roles=None):
    return desk.elements(window, roles)


@p.tool("The visible text of one window, top to bottom (OCR for windows without an accessibility tree). "
        "details=true adds each element's description in [brackets]: a web page's tooltips (title=\"...\"), "
        "e.g. a red row's [Token expired]. Read the page this way before opening item pages one by one.",
        {"window": WIN, "limit": {"type": "integer", "description": "characters, default 4000"},
         "details": {"type": "boolean"}})
@_safe
def read(window=None, limit=4000, details=False):
    return desk.read_text(window, int(limit or 4000), bool(details))


@p.tool("Rest the REAL mouse on elements of a window one after another (no click) and read what appears: a hover "
        "card or tooltip. It moves the user's pointer and needs the window in front. For a web page use web_act "
        "action=hover instead (in the background, no mouse); this is for desktop apps, or when the web tools say "
        "the browser extension is not connected. Names are matched like click's near (a misheard spelling is fine).",
        {"texts": {"type": "array", "items": {"type": "string"}, "description": "the names to rest on, in order"},
         "window": WIN}, ["texts"])
@_safe
def hover(texts, window=None):
    return desk.hover(texts, window)


@p.tool("Click an element by its text in a window (the window comes to the front first), or a screen point. "
        "Prefer text: it finds the element itself, no screenshot needed. With near: the element with exactly "
        "that text in the row of that name (text 'ID', near 'LastUpdate': the ID button of that account's row).",
        {"text": {"type": "string"}, "window": WIN, "role": {"type": "string"},
         "near": {"type": "string", "description": "a name in the same row (a misheard spelling is matched)"},
         "nth": {"type": "integer", "description": "which match, 1 = the top-most"},
         "button": {"type": "string", "enum": ["left", "right", "middle"]}, "double": {"type": "boolean"},
         "x": {"type": "integer"}, "y": {"type": "integer"}, "exact": {"type": "boolean"}})
@_safe
def click(text=None, window=None, role=None, nth=1, button="left", double=False, x=None, y=None, exact=False,
          near=None):
    return desk.click(text, window, role, int(nth or 1), button or "left", bool(double), x, y, bool(exact), near)


@p.tool("Type text into the field that has the focus (after a click, ctrl+l, ctrl+f). Nothing is clicked. Goes "
        "only to the window the task works in (the last focus / click / tab): when another app came to the front "
        "(the user's own window) nothing is typed and you get an error. Give window to be sure.",
        {"text": {"type": "string"}, "enter": {"type": "boolean", "description": "press Enter after"},
         "clear": {"type": "boolean", "description": "select all and delete first"}, "window": WIN}, ["text"])
@_safe
def type(text, enter=False, clear=False, window=None):
    return desk.type_text(text, bool(enter), bool(clear), window or None)


@p.tool("Press a key or a combination: enter, esc, tab, ctrl+l, ctrl+t, ctrl+v, alt+f4, ctrl+shift+t, f5. Like "
        "type, only into the task's window (give window to be sure).",
        {"keys": {"type": "string"}, "times": {"type": "integer"}, "window": WIN}, ["keys"])
@_safe
def key(keys, times=1, window=None):
    return desk.key(keys, int(times or 1), window or None)


@p.tool("Wait until a text appears in a window (or disappears with gone=true) and return at once; instead of "
        "sleeping. timeout in seconds (default 30, at most 180).",
        {"text": {"type": "string"}, "window": WIN, "timeout": {"type": "number"}, "gone": {"type": "boolean"}},
        ["text"])
@_safe
def wait(text, window=None, timeout=30, gone=False):
    return desk.wait_text(text, window, float(timeout or 30), bool(gone))


@p.tool("Click a notification-area (tray) icon by its name, also the hidden ones under the ^ arrow, then "
        "optionally an item of the menu it opens (right click by default).",
        {"icon": {"type": "string"}, "item": {"type": "string"},
         "button": {"type": "string", "enum": ["left", "right"]}}, ["icon"])
@_safe
def tray(icon, item=None, button="right"):
    return desk.tray(icon, item, button or "right")


@p.tool("A picture of one window or one monitor: only when text is not enough (an image, a chart, a layout). "
        "Coordinates in the picture: screen x = left + px / scale.",
        {"window": WIN, "monitor": {"type": "string", "enum": ["left", "middle", "right", "tv"]}})
@_safe
def look(window=None, monitor=None):
    data, origin = desk.look(window, monitor)
    return ("content", [{"type": "image", "mimeType": "image/jpeg", "data": data},
                        {"type": "text", "text": f"left={origin['left']} top={origin['top']} scale={origin['scale']}"}])


# the browser in the background (Aurora's extension in the user's browsers, browserlink.py) ----------------------------------------------

TAB = {"description": "which tab: leave empty for your own tab (one per task, reused), a tab id from web_tabs, or "
                      "words of a tab's title or address (an open tab of the user's)"}


def _web(op, timeout=40, **a):
    import browserclient
    try:
        return browserclient.call(op, timeout, **a)
    except browserclient.BrowserError as e:
        return {"error": str(e)}


@p.tool("Every open browser tab, in every window and Zen workspace (also the ones not on screen), newest first: id, "
        "title, address. With query: only the tabs whose title or address has those words. Instant; use it to find "
        "a tab instead of looking at the screen.",
        {"query": {"type": "string"}, "limit": {"type": "integer"}})
def web_tabs(query=None, limit=40):
    return _web("tabs", query=query, limit=int(limit or 40))


@p.tool("Open an address in the browser WITHOUT bringing it to the front and without the mouse: by default in your "
        "own tab, which every later web_open of this task reuses (never a new tab per search; it is hidden from the "
        "user's tab bar). Searches too: https://www.google.com/search?q=... Waits until the page has loaded. "
        "show=true only when the user should see the page (it comes to the front).",
        {"url": {"type": "string"}, "tab": TAB, "show": {"type": "boolean"}}, ["url"])
def web_open(url, tab=None, show=False):
    return _web("open", url=url, tab=tab, show=bool(show))


@p.tool("Read a tab without showing it: mode text (what the page shows, default), links, fields (inputs and buttons "
        "with their labels and values), html. selector: a CSS selector to read only a part. details=true adds the "
        "elements' tooltips (title=\"...\"). The way to read a web page: no screenshot, no focus.",
        {"tab": TAB, "mode": {"type": "string", "enum": ["text", "links", "fields", "html"]},
         "selector": {"type": "string"}, "details": {"type": "boolean"}, "max": {"type": "integer"}})
def web_read(tab=None, mode="text", selector=None, details=False, max=12000):
    return _web("read", tab=tab, mode=mode or "text", selector=selector, details=bool(details), max=int(max or 12000))


@p.tool("Act on a page in the background, no mouse or keyboard of the user's: click / fill (value) / press (value: "
        "Enter by default) / select (value: an option) / scroll (value down or up) / hover. The element is found by "
        "its text (a button's label, a field's label or placeholder) or a CSS selector. hover takes texts: many names "
        "in one call, each returns what appeared while it was hovered (a card, a tooltip). A site that ignores these "
        "(rare) needs the screen tools (click, type).",
        {"action": {"type": "string", "enum": ["click", "fill", "press", "select", "scroll", "hover"]},
         "text": {"type": "string"}, "texts": {"type": "array", "items": {"type": "string"}},
         "selector": {"type": "string"}, "value": {"type": "string"}, "tab": TAB}, ["action"])
def web_act(action, text=None, texts=None, selector=None, value=None, tab=None):
    return _web("act", 60, action=action, text=text, texts=texts, selector=selector, value=value, tab=tab)


@p.tool("Run JavaScript in a tab's page in the background (the body of an async function; return a JSON-like value; "
        "the page's own objects are in window.wrappedJSObject). For what web_read cannot give: a value in the "
        "page's data, a list built from the DOM. Never to type or reveal passwords.",
        {"code": {"type": "string"}, "tab": TAB}, ["code"])
def web_script(code, tab=None):
    return _web("script", 60, code=code, tab=tab)


@p.tool("A picture of a tab's page without bringing it to the front: only when text is not enough (an image, a "
        "chart, a layout).", {"tab": TAB})
def web_shot(tab=None):
    r = _web("shot", tab=tab)
    if "error" in r:
        return r
    return ("content", [{"type": "image", "mimeType": "image/jpeg", "data": r["image"]},
                        {"type": "text", "text": f"{r['tab'].get('title')} — {r['tab'].get('url')}"}])


@p.tool("Show a tab to the user: it comes to the front of its window and the window to the front of the screen "
        "(also a tab in another workspace, or your own hidden one). Only when the user asked to see it.", {"tab": TAB})
def web_show(tab=None):
    return _web("show", tab=tab)


@p.tool("Close a tab (your own when tab is empty). Never close the user's tabs unless asked.", {"tab": TAB})
def web_close(tab=None):
    return _web("close", tab=tab)


if __name__ == "__main__":
    p.run()
