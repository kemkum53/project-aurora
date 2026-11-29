"""The hub's wake word models per format (hub/app/config.py, docs/adp-v1.md §7.4.1): Aurora's own, a word added on
Settings > Voice with some of its formats, removing it.  python tools/test_wakewords.py"""

import json
import os
import pathlib
import shutil
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
tmp = pathlib.Path(tempfile.mkdtemp())
os.environ["AURORA_CONFIG"] = str(tmp / "aurora.json")
os.environ["AURORA_WAKE_DIR"] = str(tmp / "wakewords")
sys.path.insert(0, str(ROOT / "hub" / "app"))
import config  # noqa: E402

config.WAKE_BUILTIN = ROOT / "packages" / "wakewords"
failed = 0


def check(name, got, want):
    global failed
    ok = got == want
    failed += not ok
    print(("ok  " if ok else "FAIL") + f" {name}" + ("" if ok else f": {got!r} != {want!r}"))


ONNX, TFL = b"\x08\x07onnx", b"\x1c\x00\x00\x00TFL3rest"
check("Aurora's own has all three formats", sorted(config.wake_formats("hey_aurora")),
      ["micro", "openwakeword", "openwakeword_tflite"])
check("a ready model has no files on the hub", config.wake_formats("hey_jarvis"), {})
# the tested ready words first; Aurora's own (in development) after them, and still there (2026-11-29)
check("Hey Jarvis comes first", next(iter(config.wake_words())), "hey_jarvis")
check("Hey Aurora is still offered", "hey_aurora" in config.wake_words(), True)
check("a new hub wakes to Hey Jarvis", config.FIELDS["wake_word"][1], "hey_jarvis")

check("only the PC's format", config.wake_save("hey_nova", "Hey Nova", {"hey_nova.onnx": ONNX}), ["openwakeword"])
cat = {w["name"]: w for w in config.wake_catalog()}
check("listed as added, with its label", (cat["hey_nova"]["source"], cat["hey_nova"]["label"]), ("added", "Hey Nova"))
check("the ADP hub gets its bytes", config.wake_models("hey_nova"), {"openwakeword": [("hey_nova.onnx", ONNX)]})

check("the micro model later, both files", config.wake_save("hey_nova", "", {
    "hey_nova_micro.tflite": TFL, "hey_nova_micro.json": json.dumps({"type": "micro"}).encode()}),
    ["micro", "openwakeword"])
check("the label is kept", config.wake_words()["hey_nova"], "Hey Nova")


def refused(name, label, files):
    try:
        config.wake_save(name, label, files)
        return False
    except ValueError:
        return True


check("a wrong file name", refused("hey_nova", "", {"other.onnx": ONNX}), True)
check("not an ONNX file", refused("hey_nova", "", {"hey_nova.onnx": b"garbage"}), True)
check("a bad name", refused("Hey Nova!", "", {"x.onnx": ONNX}), True)
check("a ready model's name", refused("alexa", "", {"alexa.onnx": ONNX}), True)
check("micro without its json", refused("hey_luna", "", {"hey_luna_micro.tflite": TFL}), True)
check("and nothing of it is left", "hey_luna" in config.wake_words(), False)

config.wake_remove("hey_nova")
check("removed", "hey_nova" in config.wake_words(), False)
try:
    config.wake_remove("hey_aurora")
    check("Aurora's own cannot be removed", True, False)
except ValueError:
    check("Aurora's own cannot be removed", True, True)

shutil.rmtree(tmp, ignore_errors=True)
print("FAILED" if failed else "all passed")
sys.exit(1 if failed else 0)
