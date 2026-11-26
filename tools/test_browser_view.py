"""The browser plugin's live view (pc/plugins/browser/server.py): a step in a tab shows that tab's picture on Aurora's
screen, renewed while the work goes on, then taken away; nothing when the setting is off, when the browser cannot
take the picture, or once the user closed it. The extension and the screen are fakes.
Run from pc/:
    cd pc && python -I ../tools/test_browser_view.py"""
import base64
import io
import os
import sys
import time

sys.path.insert(0, ".")
os.environ.setdefault("AURORA_PLUGIN_ID", "browser")
sys.path.insert(0, "plugins/browser")
sys.path.insert(0, "../packages/plugin")
import browserclient  # noqa: E402
import server  # noqa: E402

fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(("ok  " if ok else "FAIL") + f" {name}: {got!r}" + ("" if ok else f" (want {want!r})"))


def jpeg(width, shade):
    from PIL import Image
    out = io.BytesIO()
    Image.new("RGB", (width, width // 2), (shade, 0, 0)).save(out, "JPEG")
    return base64.b64encode(out.getvalue()).decode()


shown, hidden, shots = [], [], []
frames = iter([jpeg(2560, 10), jpeg(2560, 10), jpeg(2560, 200)] + [jpeg(2560, 200)] * 100)
can_shoot = True


def call(op, timeout=40, **args):
    if op == "shot":
        shots.append(args)
        if not can_shoot:
            raise browserclient.BrowserError("this browser takes a picture only of the tab on screen")
        return {"tab": {"id": args["tab"], "title": "Google Gemini"}, "image": next(frames)}
    if op == "open":
        return {"id": 4, "title": "Google Gemini", "url": "https://gemini.google.com/app"}
    if op == "act":
        return {"tab": {"id": 4, "title": "Google Gemini"}, "done": True}
    if op == "read":
        return {"tab": {"id": 4}, "text": "page"}
    return {}


answer = {}
browserclient.call = call
server.p.show = lambda panel: (shown.append(panel), dict(answer) or {"ok": True})[1]
server.p.hide = lambda pid: hidden.append(pid)
server.p.can = lambda c: True
server.VIEW_EVERY_S, server.VIEW_WATCH_S, server.VIEW_STAY_S = 0.05, 0.4, 0.2

server.web("read", tab="4")
time.sleep(0.2)
check("reading a page shows nothing", (shown, shots), ([], []))

server.web("open", url="https://gemini.google.com/app")
time.sleep(0.25)
check("a step shows its tab", shown[0]["id"] if shown else None, "view")
check("big, on the stage", (shown[0]["where"], shown[0]["keep"], shown[0]["title"]), ("full", True, "Google Gemini"))
src = shown[0]["blocks"][0]["image"]["src"]
from PIL import Image  # noqa: E402
w = Image.open(io.BytesIO(base64.b64decode(src.split(",", 1)[1]))).width
check("a 4K tab made smaller", w, server.VIEW_WIDTH)
time.sleep(1.2)
check("goes after the work", (hidden, server._view["running"]), (["view"], False))
check("only a changed picture is sent (3 kinds of frames, 2 changes)", (len(shots) > 3, len(shown)), (True, 2))

# a new step keeps it on for longer
shown.clear(), hidden.clear()
server.web("act", tab="4", action="click", text="Send")
time.sleep(0.3)
server.web("act", tab="4", action="click", text="Send")
time.sleep(0.3)
check("still on after the second step", hidden, [])
time.sleep(0.9)
check("then goes", hidden, ["view"])

# Chrome: no picture of a tab not on screen: nothing shown, the loop ends
shown.clear(), hidden.clear(), shots.clear()
can_shoot = False
server.web("open", url="https://example.com")
time.sleep(0.3)
check("no picture: nothing on the screen", (shown, hidden, server._view["running"]), ([], [], False))
can_shoot = True

# closed by the user: it stops
shown.clear(), hidden.clear()
answer.update(ok=False, closed=True)
server.web("open", url="https://example.com")
time.sleep(0.3)
check("closed by the user: no more pictures", (len(shown), server._view["running"]), (1, False))
answer.clear()

# the setting off
shown.clear()
server.p.settings["live_view"] = False
server.web("open", url="https://example.com")
time.sleep(0.2)
check("setting off: nothing", shown, [])

print("ALL OK" if not fails else f"{fails} failed")
sys.exit(1 if fails else 0)
