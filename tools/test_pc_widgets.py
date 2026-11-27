"""This PC's widgets (pc/plugins/windows/widgets.py): the panels pass the hub's rules (hub/app/panels.py check), an
app's name is readable, a browser's hash is dropped, nothing playing is said. The PC's numbers are read for real;
what is playing is faked. Run from pc/ (Windows):
    cd pc && python -I ../tools/test_pc_widgets.py"""
import pathlib
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "pc"), str(ROOT / "pc" / "plugins" / "windows"), str(ROOT / "hub" / "app"),
                str(ROOT / "packages" / "lang")]
import panels  # noqa: E402
import widgets  # noqa: E402

fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(("ok  " if ok else "FAIL") + f" {name}: {got!r}" + ("" if ok else f" (want {want!r})"))


widgets.cpu_percent()
time.sleep(0.5)
for _ in range(3):
    st = widgets.status_panel()
p, errors = panels.check(st)
check("PC status passes the screen's rules", errors, [])
check("a widget with its sizes", (p["widget"], sorted(p["sizes"])), (True, ["l", "m", "s", "w", "xl", "xs"]))
check("its parts: a tile each, the chart", [x["id"] for x in p["parts"]][-1], "chart")
check("processor, memory and disk at least", len(st["blocks"][0]["tiles"]) >= 3, True)
check("the CPU chart once there are values", [list(b)[0] for b in st["blocks"]], ["tiles", "chart"])

from PIL import Image  # noqa: E402
import io  # noqa: E402
cover = io.BytesIO()
Image.new("RGB", (1200, 1200), (200, 30, 30)).save(cover, "PNG")
now = {"title": "Song", "artist": "Band", "app": "Spotify", "playing": True, "pos": 61, "end": 200,
       "thumb": cover.getvalue()}
m = widgets.media_panel(now)
p, errors = panels.check(m)
check("now playing passes the screen's rules", errors, [])
check("its blocks", [b[0] for b in p["blocks"]], ["text", "text", "progress", "buttons", "image"])
check("its buttons", [b["id"] for b in p["blocks"][3][1]["items"]], ["prev", "play", "next"])
check("the position", p["blocks"][2][1]["label"], "1:01 / 3:20")
src = m["blocks"][4]["image"]["src"]
import base64  # noqa: E402
check("a big cover made small", Image.open(io.BytesIO(base64.b64decode(src.split(",", 1)[1]))).size, (360, 360))
p, errors = panels.check(widgets.media_panel(None))
check("nothing playing", (errors, p["blocks"][0][0]), ([], "text"))
check("an app's name", widgets._app_name("Spotify.exe"), "Spotify")
check("a store app's name", widgets._app_name("Microsoft.ZuneMusic_8wekyb3d8bbwe!Microsoft.ZuneMusic"), "ZuneMusic")
check("a browser's hash dropped", widgets._app_name("F0DC299D809B9700"), "")

print("ALL OK" if not fails else f"{fails} failed")
sys.exit(1 if fails else 0)
