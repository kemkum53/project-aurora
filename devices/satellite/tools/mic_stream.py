"""Record a mic of the mictest firmware for N seconds as one WAV, then find speech and transcribe it.

    python mic_stream.py [seconds=60] [a|b]

Writes stream_<mic>.wav (raw) and stream_<mic>_speech.wav (DC removed, loud part, normalised) next to this
script and prints what the PC's Whisper (127.0.0.1:10300) heard.
"""
import array
import sys
import time
import wave
from pathlib import Path

import serial

HERE = Path(__file__).resolve().parent
RATE = 16000
sys.path.insert(0, str(HERE.parents[1] / "camera" / "tools"))


def save(path, samples):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(samples.tobytes())


def main():
    seconds = float(sys.argv[1]) if len(sys.argv) > 1 else 60
    mic = sys.argv[2] if len(sys.argv) > 2 else "a"
    s = serial.Serial()
    s.port, s.baudrate, s.timeout = "COM3", 921600, 0.5
    s.dtr = s.rts = False
    s.open()
    time.sleep(0.3)
    s.write(b"x")                       # stop anything running
    time.sleep(0.3)
    s.reset_input_buffer()
    s.write(b"s" if mic == "a" else b"S")
    data = bytearray()
    end = time.time() + seconds
    while time.time() < end:
        data += s.read(8192)
    s.write(b"x")
    data = data[: len(data) // 2 * 2]
    a = array.array("h", bytes(data))
    print(f"recorded {len(a) / RATE:.1f} s (expected {seconds:.0f})", flush=True)
    save(HERE / f"stream_{mic}.wav", a)

    mean = sum(a) / len(a)
    ac = [v - mean for v in a]
    win = RATE // 4
    levels = [(sum(v * v for v in ac[i:i + win]) / win) ** 0.5 for i in range(0, len(ac) - win, win)]
    floor = sorted(levels)[len(levels) // 5]
    loud = [i for i, l in enumerate(levels) if l > 3 * floor]
    print(f"noise floor rms {floor:.0f}, loudest {max(levels):.0f}, loud windows {len(loud)} of {len(levels)}")
    if not loud:
        print("no speech found")
        return
    start, stop = max(0, (loud[0] - 4) * win), min(len(ac), (loud[-1] + 6) * win)
    seg = ac[start:stop]
    peak = max(abs(v) for v in seg) or 1
    g = min(20.0, 23000 / peak)
    speech = array.array("h", [int(max(-32767, min(32767, v * g))) for v in seg])
    save(HERE / f"stream_{mic}_speech.wav", speech)
    print(f"speech {start / RATE:.1f}-{stop / RATE:.1f} s, gain x{g:.1f}")
    import stt_compare
    t = time.time()
    text = stt_compare.transcribe("127.0.0.1:10300", speech.tobytes(), RATE)
    print(f"whisper ({time.time() - t:.1f} s): {text}")


if __name__ == "__main__":
    main()
