"""The home screen's panels (hub/app/panels.py): the rules, short forms, lifetimes, timers, buttons.
Run: python tools/test_panels.py"""
import json
import pathlib
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "hub" / "app"))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import panels  # noqa: E402

failed = 0


def check(name, got, want):
    global failed
    ok = got == want
    failed += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {name}: {got!r}" + ("" if ok else f" (want {want!r})"))


# ---- the rules
p, errs = panels.check({"id": "makarna", "title": "Makarna", "blocks": [{"timer": 540}, {"buttons": ["+1 dk", "Duraklat"]}]})
check("short forms: timer", p["blocks"][0], ["timer", {"seconds": 540, "label": None}])
check("short forms: buttons", p["blocks"][1][1]["items"][1], {"id": "Duraklat", "label": "Duraklat"})
check("no errors", errs, [])
check("neither keep nor pop: the reply's panel", (p["keep"], p["pop"]), (False, None))
p, _ = panels.check({"id": "x", "blocks": [{"stat": ["Kasım", "162 kWh"]}, {"list": ["Süt", "Ekmek"]}, {"progress": 0.5},
                                              {"gauge": ["Nem", 48, 100, "%"]}, {"status": ["warn", "Yağmur"]}]})
check("stat", p["blocks"][0][1]["value"], "162 kWh")
check("list", p["blocks"][1][1]["items"], ["Süt", "Ekmek"])
check("gauge", (p["blocks"][3][1]["value"], p["blocks"][3][1]["max"]), (48.0, 100.0))
check("status tone", p["blocks"][4][1]["tone"], "warn")
p, errs = panels.check({"id": "bad", "blocks": [{"text": "ok"}, {"video": "kapi"}, {"chart": [1, 2]}, {"table": [["a"]]},
                                                 {"progress": 7}, {"nope": 1}]})
check("what breaks a rule is left out, the rest shown", [b[0] for b in p["blocks"]], ["text", "video", "chart"])
check("and the sender is told", len(errs), 3)
check("a third big block", any("at most two big blocks" in e for e in errs), True)
check("progress out of range", any("progress: between 0 and 1" in e for e in errs), True)
check("an unknown block", any("unknown block 'nope'" in e for e in errs), True)
check("no id", panels.check({"blocks": [{"text": "x"}]})[0], None)
check("no blocks", panels.check({"id": "x", "blocks": []})[1], ["blocks: at least one block"])
check("long text is cut", len(panels.check({"id": "x", "blocks": [{"text": "a" * 900}]})[0]["blocks"][0][1]["value"]), 280)
check("an image must be a data URL", panels.check({"id": "x", "blocks": [{"image": "http://evil/x.png"}]})[0], None)
check("an unknown icon is info", panels.check({"id": "x", "icon": "skull", "blocks": [{"text": "x"}]})[0]["icon"], "info")
check("no colours: a colour tone is dropped", panels.check({"id": "x", "tone": "#ff0000", "blocks": [{"text": "x"}]})[0]["tone"], None)
check("too many buttons", panels.check({"id": "x", "blocks": [{"buttons": ["a", "b", "c", "d"]}]})[0], None)
check("pop is 5-120 s", panels.check({"id": "x", "pop": 999, "blocks": [{"text": "x"}]})[0]["pop"], 120)
check("keep beats pop", panels.check({"id": "x", "keep": True, "pop": 10, "blocks": [{"text": "x"}]})[0]["pop"], None)

# ---- the board
said, acted = [], []
b = panels.Board(announce=said.append)
b.actions["mail"] = lambda pid, button, label: acted.append((pid, button, label))
r = b.show({"id": "t", "title": "Makarna", "keep": True, "blocks": [{"timer": 2}, {"buttons": ["Duraklat"]}]})
check("shown", (r["ok"], r["key"]), (True, "aurora:t"))
s = b.snapshot()[0]
check("a keep panel goes to the side", (s["kind"], s["where"], s["own"]), ("keep", "side", True))
check("the timer counts", s["blocks"][0][1]["left"] in (1, 2), True)
b.timer("aurora:t", "pause")
time.sleep(1.2)
check("paused: it does not count", b.snapshot()[0]["blocks"][0][1]["left"] in (1, 2), True)
b.timer("aurora:t", "add", 1)
check("added", b.snapshot()[0]["blocks"][0][1]["seconds"], 3)
b.timer("aurora:t", "resume")
time.sleep(3.3)
b.tick()
check("the end is said once", said, ["Makarna"])
b.tick()
check("only once", len(said), 1)
check("a finished timer stays on the screen", b.snapshot()[0]["blocks"][0][1]["done"], True)
check("Aurora's button is the user's words", b.press("aurora:t", "Duraklat"), {"say": "Duraklat (Makarna)"})

b.show({"id": "kapi", "pop": 5, "tone": "warn", "blocks": [{"video": "kapi"}, {"buttons": ["Aç"]}]}, "camera", "Kamera")
check("a pop panel has its time", b.snapshot()[-1]["left_s"] <= 5, True)
check("another sender's button goes to it", (b.press("camera:kapi", "Aç"), acted), ({"ok": True}, []))
b.show({"id": "m", "pop": 5, "blocks": [{"toggles": [["Işık", True, "light"]]}]}, "mail", "E-posta")
b.press("mail:m", "Işık")
check("a toggle flips and its sender hears", (acted[-1], b.snapshot()[-1]["blocks"][0][1]["items"][0]["on"]), (("m", "Işık", "Işık"), False))
b.touch("camera:kapi")
check("a tapped popup stops counting", next(p for p in b.snapshot() if p["key"] == "camera:kapi")["left_s"], None)
b.panels["mail:m"]["until"] = time.time() - 1
b.tick()
check("a popup goes when its time is up", any(p["key"] == "mail:m" for p in b.snapshot()), False)

b.show({"id": "r1", "blocks": [{"text": "one"}]})
b.show({"id": "r2", "blocks": [{"text": "two"}]})
check("one reply panel at a time", [p["key"] for p in b.snapshot() if p["kind"] == "reply"], ["aurora:r2"])
b.talk_over()
b.panels["aurora:r2"]["talk_end"] = time.time() - panels.REPLY_S - 1
b.tick()
check("the reply panel goes a minute after the talk", any(p["key"] == "aurora:r2" for p in b.snapshot()), False)
b.pin("camera:kapi")
check("pinned: kept at the side", next((p["kind"], p["where"], p["pinned"]) for p in b.snapshot() if p["key"] == "camera:kapi"),
      ("keep", "side", True))
b.show({"id": "t", "title": "Makarna", "keep": True, "blocks": [{"timer": 3}]})
check("an update with the same seconds keeps the timer as it is", next(p for p in b.snapshot() if p["key"] == "aurora:t")["blocks"][0][1]["done"], True)
check("the model's note", "aurora:t (keep): Makarna from Aurora, timer 0:00 done" in b.note(), True)
check("hidden", (b.hide("aurora:t"), any(p["key"] == "aurora:t" for p in b.snapshot())), (True, False))

# ---- senders: a hub plugin (aurora/show), an ADP device and Aurora PC's plugins (adpbridge), presses back to them
import types  # noqa: E402

import adpbridge  # noqa: E402
import mcphost  # noqa: E402

panels.BOARD = board = panels.Board()
routed = []
board.route = lambda source, pid, button, label: routed.append((source, pid, button))
mcphost.discover_plugins = lambda: {"mail": ({"name": "Mail"}, "x")}
r = mcphost.host_request("mail", "aurora/show", {"id": "new", "pop": 20, "blocks": [{"message": ["Ayşe", "Hi"]},
                                                                                  {"buttons": ["Read"]}]})
check("a hub plugin shows, in its own name", (r["key"], board.snapshot()[-1]["sender"], board.snapshot()[-1]["own"]),
      ("plugin:mail:new", "Mail", False))
board.press("plugin:mail:new", "Read")
check("its button goes back to it", routed[-1], ("plugin:mail", "new", "Read"))
check("a plugin cannot pass for Aurora", board.snapshot()[-1]["own"], False)
check("and hides its own", (mcphost.host_request("mail", "aurora/hide", {"id": "new"}), board.snapshot()),
      ({"ok": True}, []))

bridge = types.SimpleNamespace(state=types.SimpleNamespace(label=lambda d: {"cam": "Kamera", "pc": "Masaüstü"}[d]))
r = adpbridge.Bridge._panel(bridge, "cam", "show", {"id": "kapi", "pop": 30, "blocks": [{"video": "kapi"}]})
check("an ADP device shows in its name", (r["key"], board.snapshot()[-1]["sender"]), ("cam:kapi", "Kamera"))
r = adpbridge.Bridge._panel(bridge, "pc", "show", {"plugin": "obs", "plugin_name": "OBS",
                                                   "panel": {"id": "rec", "keep": True, "blocks": [{"status": ["bad", "Recording"]}]}})
check("Aurora PC's plugin: PC · plugin, its id kept apart", (r["key"], board.snapshot()[-1]["sender"]),
      ("pc:obs.rec", "Masaüstü · OBS"))
check("and hides it", adpbridge.Bridge._panel(bridge, "pc", "hide", {"plugin": "obs", "panel": {"id": "rec"}}), {"ok": True})
board.forget("cam")
check("an unpaired device's panels go", board.snapshot(), [])

# ---- what the model really sent (2026-11-26): "bigger" with size, the camera as a block, the screen's own key
p, errs = panels.check({"id": "k", "keep": True, "size": "large", "blocks": [{"camera": "Kamera 1", "size": "big"}]})
check("size: large is the big place", p["where"], "full")
check("the camera block is the video block", p["blocks"][0], ["video", {"camera": "Kamera 1"}])
check("an extra key in a block is told", any("one key per block" in e for e in errs), True)
check("an unknown panel field is told", any("not a panel field" in e for e in panels.check(
    {"id": "k", "color": "red", "blocks": [{"text": "x"}]})[1]), True)
import builtin.core as core  # noqa: E402
panels.BOARD = panels.Board()
screen = core.make_screen().tools["screen"][0]
r = screen("show", panel={"id": "aurora:kamera", "keep": True, "blocks": [{"video": "Kamera 1"}]})
check("the screen tool takes the screen's own key as the id", r["key"], "aurora:kamera")
check("and says when something did not work", "did not" in screen("show", panel={"id": "x", "size": "big", "zoom": 2,
                                                                                    "blocks": [{"text": "x"}]})["note"], True)

# ---- widgets: a panel marked widget, with the blocks it shows per size; the home layouts (home.py)
p, errs = panels.check({"id": "hava", "widget": True, "title": "Hava", "sizes": {"s": [0], "m": [0, 1], "huge": [0]},
                        "blocks": [{"stat": ["Şimdi", "12°"]}, {"tiles": [["sun", "Yarın", "14°"]]}]})
check("a widget is kept", (p["widget"], p["keep"]), (True, True))
check("its sizes", p["sizes"], {"s": [0], "m": [0, 1]})
check("an unknown size is told", any("sizes.huge" in e for e in errs), True)
check("a widget without sizes shows all at m and l", panels.check({"id": "w", "widget": True, "blocks": [{"text": "x"}]})[0]["sizes"],
      {"m": [0], "l": [0]})
b2 = panels.Board()
b2.show({"id": "hava", "widget": True, "blocks": [{"text": "x"}]}, "plugin:weather", "Hava")
check("a widget panel's kind", b2.snapshot()[0]["kind"], "widget")

import json as _json  # noqa: E402
import tempfile  # noqa: E402

import home  # noqa: E402
lay, errs = home.check({"grid": "8x5", "theme": "stars", "items": [
    {"id": "c", "widget": "clock", "size": "l", "x": 0, "y": 1},
    {"id": "t", "widget": "today", "size": "m", "x": 4, "y": 0},
    {"id": "o", "widget": "jobs", "size": "s", "x": 2, "y": 2},          # overlaps the clock
    {"id": "f", "widget": "devices", "size": "xl", "x": 4, "y": 2},      # 6 wide from 4 does not fit 8
    {"id": "p", "widget": "panel", "panel": "plugin:weather:hava", "size": "m", "x": 4, "y": 3},
    {"id": "z", "widget": "nope", "size": "s", "x": 6, "y": 0}]})
check("layout: what fits and does not overlap", [i["id"] for i in lay["items"]], ["c", "t", "p"])
check("layout: the sender is told why", len(errs), 3)
check("layout: an unknown theme falls back", home.check({"theme": "neon", "items": []})[0]["theme"], "lava")
path = tempfile.mkdtemp() + "/home.json"
L = home.Layouts(path)
check("no layout yet", L.get("s1"), None)
L.put(None, {"grid": "12x6", "theme": "mist", "items": []})
check("a screen without its own gets the default", L.get("s1")["theme"], "mist")
L.put("s1", {"grid": "4x6", "theme": "aurora", "items": [{"widget": "clock", "size": "m", "x": 0, "y": 0}]})
check("a screen keeps its own", (L.get("s1")["grid"], L.get("s2")["grid"]), ("4x6", "12x6"))
L.put("s2", {"grid": "8x5", "theme": "dusk", "items": []}, everywhere=True)
check("everywhere: one layout for all", (L.get("s1")["theme"], list(_json.load(open(path, encoding="utf-8")))), ("dusk", ["default"]))

check("a camera's picture goes big by default", panels.check({"id": "c", "keep": True, "blocks": [{"video": "Kamera 1"}]})[0]["where"], "full")
check("unless it is a popup", panels.check({"id": "c", "pop": 20, "blocks": [{"video": "kapi"}]})[0]["where"], None)

# a big picture goes by its address, not in the snapshot every page asks four times a second (2026-11-26)
import base64  # noqa: E402
big = "data:image/jpeg;base64," + base64.b64encode(bytes([0xFF, 0xD8]) + bytes(40_000)).decode()
pb = panels.Board()
pb.show({"id": "view", "keep": True, "blocks": [{"image": big}]})
src = pb.snapshot()[0]["blocks"][0][1]["src"]
check("a big picture by address", src.startswith("/api/hub/panel_image?key=aurora%3Aview&v="), True)
check("its bytes from the board", pb.image("aurora:view")[1], "image/jpeg")
pb.show({"id": "view", "keep": True, "blocks": [{"image": big[:-8] + "BBBBBBBB"}]})
check("a new picture, a new address", pb.snapshot()[0]["blocks"][0][1]["src"] != src, True)
small = "data:image/png;base64," + base64.b64encode(bytes(100)).decode()
pb.show({"id": "s", "keep": True, "blocks": [{"image": small}]})
check("a small one stays in it", pb.snapshot()[-1]["blocks"][0][1]["src"], small)
check("no picture: none", pb.image("aurora:nope"), None)

# closed by the user: an update does not bring it back until its sender takes it away itself (2026-11-26)
pc = panels.Board()
pc.show({"id": "agents.view", "keep": True, "blocks": [{"text": "1"}]}, source="pc", name="PC")
pc.hide("pc:agents.view", by_user=True)
check("closed: an update does not bring it back",
      pc.show({"id": "agents.view", "keep": True, "blocks": [{"text": "2"}]}, source="pc")["ok"], False)
check("another panel still shows", pc.show({"id": "other", "keep": True, "blocks": [{"text": "x"}]}, source="pc")["ok"], True)
pc.hide_from("pc", "agents.view")
check("its sender took it away: the next one shows",
      pc.show({"id": "agents.view", "keep": True, "blocks": [{"text": "3"}]}, source="pc")["ok"], True)
pc.hide("pc:agents.view")
check("taken away by the sender: shows again", pc.show({"id": "agents.view", "keep": True, "blocks": [{"text": "4"}]},
                                                       source="pc")["ok"], True)

# ---- a widget's parts the user may hide (2026-11-27), the one-row sizes
p, errs = panels.check({"id": "pc", "widget": True, "blocks": [{"tiles": [["chip", "CPU", "%5"], ["disk", "Disk", "9 GB"]]},
                                                               {"chart": [1, 2, 3]}],
                        "sizes": {"xs": [0], "w": [0]},
                        "parts": [{"id": "cpu", "label": "CPU", "block": 0, "item": 0}, {"id": "chart", "label": "Chart", "block": 1},
                                  {"id": "bad", "block": 7}, {"id": "cpu", "block": 0}]})
check("parts: kept, a wrong block and a second id told", ([x["id"] for x in p["parts"]], len(errs)), (["cpu", "chart"], 2))
check("parts: the tile's place kept", p["parts"][0].get("item"), 0)
check("the one-row sizes are widget sizes", sorted(p["sizes"]), ["w", "xs"])
check("no parts: none (the page offers each block)", panels.check({"id": "w", "widget": True, "blocks": [{"text": "x"}]})[0]["parts"], None)
lay, errs = home.check({"grid": "8x5", "items": [
    {"id": "a", "widget": "panel", "panel": "pc:x:status", "size": "xs", "x": 0, "y": 0, "hide": ["cpu", "0.1", True, 3]},
    {"id": "b", "widget": "clock", "size": "w", "x": 2, "y": 0, "hide": []},
    {"id": "c", "widget": "clock", "size": "w", "x": 4, "y": 1}]})
check("a 2x1 and two 4x1 widgets", ([it["size"] for it in lay["items"]], errs), (["xs", "w", "w"], []))
check("hidden parts kept per item, as text", (lay["items"][0].get("hide"), "hide" in lay["items"][1]), (["cpu", "0.1", "3"], False))

# ---- what a model writes its own way (2026-11-28: a list of objects showed as JSON)
p, errs = panels.check({"id": "kargo", "keep": True, "where": "top-left", "pin": True, "blocks": [{"list": [
    {"title": "TP-Link router", "text": "Kargoda · 1 Aralık"}, ["Teyp", "Henüz kargolanmadı"], "Kalem"]}]})
lst = p["blocks"][0][1]
check("list objects: the thing, its detail under it", (lst["items"], lst["notes"]),
      (["TP-Link router", "Teyp", "Kalem"], ["Kargoda · 1 Aralık", "Henüz kargolanmadı", ""]))
check("no braces anywhere", any("{" in x for x in lst["items"] + lst["notes"]), False)
check("an object in a text block: its words", panels.check({"id": "t", "blocks": [{"text": {"value": {"name": "A", "status": "ok"}}}]})[0]["blocks"][0][1]["value"], "A · ok")
check("a place that is not one is told", any("pin" in e for e in errs), True)
pb = panels.Board()
r = pb.show({"id": "kargo", "pin": True, "blocks": [{"text": "x"}]})
check("pin: kept and pinned", (pb.snapshot()[0]["kind"], pb.snapshot()[0]["pinned"]), ("keep", True))
pb.hide(r["key"], by_user=True)
check("closed: an update does not bring it back", pb.show({"id": "kargo", "blocks": [{"text": "x"}]})["ok"], False)
check("closed: the user asking again does", pb.show({"id": "kargo", "blocks": [{"text": "x"}]}, asked=True)["ok"], True)

print("all passed" if not failed else f"{failed} failed")
sys.exit(1 if failed else 0)
