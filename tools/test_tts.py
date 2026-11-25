"""Device voices under a time budget, the slow-device skip and the short-phrase cache (no hub, no PC, no Piper).
Run: python tools/test_tts.py"""
import os
import pathlib
import sys
import tempfile
import time
import types

os.environ["AURORA_TTS_USAGE"] = os.path.join(tempfile.mkdtemp(), "tts_usage.json")
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "hub" / "app"))
import tts  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

failed = 0


def check(name, got, want):
    global failed
    ok = got == want
    failed += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {name}: {got!r}" + ("" if ok else f" (want {want!r})"))


RATE = 16000
piper_calls, device_calls = [], []
piper = types.SimpleNamespace(NAME="Piper", KIND="local", KEYS=(), default=lambda code=None: "")


def piper_say(text, voice, code, cfg):
    piper_calls.append(text)
    return b"\0\0" * RATE, RATE, 1                # 1 s of speech


piper.say = piper_say


class Bridge:
    """A PC's voice: `speed` seconds per second of speech (1 s of speech per call), or it hangs past the budget."""
    speed = 0.1

    def tts_devices(self):
        return [{"id": "pc", "online": True, "device": "cuda", "name": "PC", "label": "XTTS"}]

    def synthesize(self, did, text, code, voice, timeout=60):
        device_calls.append((text, timeout))
        took = self.speed
        if took > timeout:
            time.sleep(timeout)
            raise TimeoutError("no answer")
        time.sleep(took)
        return b"\1\0" * RATE, RATE, 1


bridge = Bridge()
tts.all_engines = lambda: {"piper": piper}
tts._bridge = lambda: bridge
tts._lang = lambda: "tr"
tts.count = lambda *a, **k: None

check("budget: 2 s + 60 ms a character", round(tts.budget(100), 2), 8.0)
check("budget: at most 15 s", tts.budget(1000), 15.0)
check("the device first, Piper last", tts.order(), ["pc", "piper"])

# fast enough: the device speaks
pcm, rate, ch, e = tts.say("Merhaba, nasılsın?")
check("a fast device speaks", e, "pc")
check("with its budget", device_calls[-1][1], tts.budget(len("Merhaba, nasılsın?")))

# slower than real time twice: Piper for a while, the device is not asked
bridge.speed = 1.3
tts.say("Bir.")
tts.say("İki.")
n = len(device_calls)
pcm, rate, ch, e = tts.say("Üç.")
check("after two slow calls Piper speaks", (e, len(device_calls) == n), ("piper", True))
check("the reason", tts.device_skipped("pc"), "slower than real time on its last 2 calls")
# two minutes later it is tried again
tts._skip_until["pc"] = time.monotonic() - 1
bridge.speed = 0.1
check("after the pause the device is tried again", tts.say("Dört.")[3], "pc")

# a chunk that runs past its budget: Piper speaks it
tts.BUDGET_BASE_S, tts.BUDGET_PER_CHAR_S = 0.3, 0.0
bridge.speed = 5
t0 = time.monotonic()
e = tts.say("Uzun bir cevap.")[3]
check("past its budget: Piper speaks it", (e, time.monotonic() - t0 < 2), ("piper", True))
tts.BUDGET_BASE_S, tts.BUDGET_PER_CHAR_S = 2.0, 0.06
tts._skip_until.clear()
tts._rtf.clear()
bridge.speed = 0.1

# short phrases: from the cache when the device said them, else Piper, never a fresh synthesis on the device
tts.say("Bakıyorum.")                                   # the device said it once
n = len(device_calls)
check("a phrase the device said comes from the cache", (tts.say_short("Bakıyorum.")[3], len(device_calls) == n),
      ("pc", True))
tts._warm_later = lambda *a: None
p = len(piper_calls)
check("a new phrase: Piper, not the device", (tts.say_short("Hemen.")[3], len(device_calls) == n,
                                              len(piper_calls) == p + 1), ("piper", True, True))
g = tts.groups("Bir. " + "İki üç dört beş altı. " * 40)
check("sentence groups: a short first one, then up to 500", (len(g[0]) <= 160, all(len(x) <= 500 for x in g), len(g)),
      (True, True, 3))
check("one short reply is one group", tts.groups("Tamam."), ["Tamam."])
print("all passed" if not failed else f"{failed} failed")
sys.exit(1 if failed else 0)
