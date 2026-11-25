"""Compare Whisper models on the hub: sentences spoken by Piper, with room noise, sent to each server.

    python3 stt_compare.py 127.0.0.1:10300 127.0.0.1:10311
"""

import array
import random
import sys
import time

import speech

SENTENCES = [
    "Turn on the computer, sign in to the EA FC site, the password is saved in the browser.",
    "Can you type the computer password?",
    "Did the computer not turn on?",
    "Turn off the living room light and turn on the TV.",
    "Is there any important mail since yesterday?",
    "Wake me up at seven tomorrow morning.",
]


def to16k(pcm, rate, channels):
    a = array.array("h", bytes(pcm))
    if channels > 1:
        a = array.array("h", a[::channels])
    rnd = random.Random(1)
    n = int(len(a) * 16000 / rate)
    out = array.array("h")
    for i in range(n):
        v = a[min(len(a) - 1, int(i * rate / 16000))] * 0.6 + rnd.gauss(0, 600)   # quieter voice, room noise
        out.append(max(-32768, min(32767, int(v))))
    return out.tobytes()


def main(servers):
    clips = []
    for s in SENTENCES:
        pcm, rate, ch = speech.synthesize(s)
        clips.append((s, to16k(pcm, rate, ch)))
    for srv in servers:
        host, port = srv.rsplit(":", 1)
        total = 0.0
        print(f"== {srv}")
        for want, pcm in clips:
            t0 = time.monotonic()
            got = speech._stt(host, port, pcm, "en")
            dt = time.monotonic() - t0
            total += dt
            print(f"  {dt:5.1f} s  audio {len(pcm) / 32000:4.1f} s  {got!r}")
        print(f"  total {total:.1f} s")


if __name__ == "__main__":
    main(sys.argv[1:])
