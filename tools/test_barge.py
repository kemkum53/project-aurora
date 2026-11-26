"""Barge-in on the PC (pc/voice.py, adp-v1.md §6.3): the wake word heard while a reply plays stops it at once and
the PC listens again; an announcement is stopped by a wake word and the hub is told (barge); a score under the
higher bar (the speakers are heard) does not stop it; switched off, nothing listens during a reply. Sound, the
microphone and the wake word model are fakes. Run from pc/:
    cd pc && python -I ../tools/test_barge.py"""
import base64
import io
import sys
import threading
import time
import wave

import numpy as np

sys.path.insert(0, ".")
import voice  # noqa: E402

fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(("ok  " if ok else "FAIL") + f" {name}: {got!r}" + ("" if ok else f" (want {want!r})"))


def wav(seconds):
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(16000)
        w.writeframes(bytes(int(16000 * seconds) * 2))
    return base64.b64encode(out.getvalue()).decode()


played, stopped = [], []
voice.system.play_wav = lambda path, wait=True: played.append(str(path))
voice.system.stop_sound = lambda: stopped.append(time.monotonic())


class Detector:
    """Gives the next score for each frame it is fed."""
    def __init__(self):
        self.scores, self.fed = [], 0

    def predict(self, frame):
        self.fed += 1
        return self.scores.pop(0) if self.scores else 0.0

    def reset(self):
        pass


calls = []
v = voice.Voice(lambda path, body=None, timeout=10: (calls.append((path, body)), {"go": False})[1],
                lambda: 0, lambda *a: None)
v.detector = Detector()


def feed(n, every=0.01):
    """The microphone: n frames, one every `every` s."""
    def go():
        for _ in range(n):
            with v.new_frame:
                v.frames.append(np.zeros(voice.FRAME, dtype=np.int16))
                v.new_frame.notify()
            time.sleep(every)
    t = threading.Thread(target=go, daemon=True)
    t.start()
    return t


# a reply cut by the wake word
v.detector.scores = [0.1, 0.2, 0.9]
feed(50)
t0 = time.monotonic()
v._play(wav(3.0), listen=True)
check("the wake word stops the reply at once", (v.barged, time.monotonic() - t0 < 1.5, bool(stopped)), (True, True, True))

# just over the normal bar but under the higher one: Aurora's own voice does not cut it
v.barged, stopped[:] = False, []
v.detector.scores = [v.cfg["wake_threshold"] + 0.05] * 10
feed(30)
t0 = time.monotonic()
v._play(wav(0.6), listen=True)
check("under the higher bar: plays to the end", (v.barged, time.monotonic() - t0 >= 0.6), (False, True))

# switched off: the reply is not listened to
v.cfg["barge_in"] = False
v.detector.fed = 0
v.detector.scores = [0.99]
feed(20)
v._play(wav(0.3), listen=True)
check("off: no barge-in", (v.barged, v.detector.fed), (False, 0))
v.cfg["barge_in"] = True

# an announcement playing (another thread): the wake word stops it and tells the hub it interrupted
stopped[:] = []
done = threading.Event()
threading.Thread(target=lambda: (v._play(wav(3.0)), done.set()), daemon=True).start()
time.sleep(0.2)
v._wake(0.9, 30, -60)
check("the announcement stops", done.wait(1.0), True)
check("the hub is told: barge", calls[-1], ("wake", {"sat": "pc", "score": 0.9, "level": 30, "active": True,
                                                     "barge": True}))

print("ALL OK" if not fails else f"{fails} failed")
sys.exit(1 if fails else 0)
