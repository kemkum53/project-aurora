"""hub/app/router.py: the model of each message (no model: its answers are written here)."""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "hub" / "app"))
import config  # noqa: E402
import router  # noqa: E402

failed = 0


def check(name, got, want):
    global failed
    ok = got == want
    failed += not ok
    print(("ok  " if ok else "FAIL") + f" {name}: {got!r}" + ("" if ok else f" (want {want!r})"))


config.VALUES.update(llm_model="main", router_model="", model_small="small", model_big="big")
check("no router model: no routing", router.route("ışığı kapat", chat=lambda *a, **k: 1 / 0)[:2], ("M", "main"))

config.VALUES["router_model"] = "tiny"
seen = {}


def says(letter):
    def chat(messages, model, timeout):
        seen.update(model=model, text=messages[-1]["content"])
        return {"content": letter}
    return chat


check("S: the small model", router.route("ışığı kapat", chat=says("S"))[:2], ("S", "small"))
check("asked the router model", seen["model"], "tiny")
check("L: the big model", router.route("iyice araştır", chat=says("L"))[:2], ("L", "big"))
check("a letter with words around it", router.route("x", chat=says("**M**\n\nbecause"))[:2], ("M", "main"))
check("nonsense: the normal model", router.route("x", chat=says("hello"))[:2], ("M", "main"))
check("an error: the normal model", router.route("x", chat=lambda *a, **k: (_ for _ in ()).throw(OSError("down")))[:2],
      ("M", "main"))
check("a picture is never quick", router.route("bu ne", image=True, chat=says("S"))[:2], ("M", "main"))
router.route("evet", history=[{"user": "Kargolarımı detaylı araştır", "assistant": "Hepsini mi?"}], chat=says("L"))
check("the last exchange goes with it", "Kargolarımı detaylı araştır" in seen["text"], True)
config.VALUES["model_big"] = ""
check("no big model: the normal one", router.route("x", chat=says("L"))[:2], ("L", "main"))

print("ALL OK" if not failed else f"{failed} failed")
sys.exit(1 if failed else 0)
