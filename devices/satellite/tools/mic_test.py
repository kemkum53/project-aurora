"""Talk to the mictest firmware: show live levels, or record each mic to a WAV file.

    python mic_test.py levels [seconds]      live level lines
    python mic_test.py record a|b|ab         4 s per mic -> mic_a.wav / mic_b.wav next to this script

The port is opened with DTR/RTS low: otherwise the board's auto-reset circuit holds the chip in reset.
"""
import sys
import time
import wave
from pathlib import Path

import serial

PORT, BAUD, RATE = "COM3", 921600, 16000
HERE = Path(__file__).resolve().parent


def open_port():
    s = serial.Serial()
    s.port, s.baudrate, s.timeout = PORT, BAUD, 0.3
    s.dtr = s.rts = False
    s.open()
    time.sleep(0.3)
    s.reset_input_buffer()
    return s


def levels(seconds):
    s = open_port()
    end = time.time() + seconds
    while time.time() < end:
        line = s.readline().decode("ascii", "replace").strip()
        if line:
            print(line, flush=True)


def record(which):
    s = open_port()
    for mic in which:
        s.reset_input_buffer()
        s.write(mic.encode())
        deadline = time.time() + 10
        header = b""
        while not header.startswith(b"PCM ") and time.time() < deadline:
            header = s.readline().strip()
        if not header.startswith(b"PCM "):
            print(f"mic {mic}: no data")
            continue
        n = int(header.split()[1])
        data = b""
        while len(data) < n and time.time() < deadline + 5:
            data += s.read(n - len(data))
        path = HERE / f"mic_{mic}.wav"
        with wave.open(str(path), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(RATE)
            w.writeframes(data)
        import array
        a = array.array("h", data)
        rms = (sum(v * v for v in a) / max(len(a), 1)) ** 0.5
        print(f"mic {mic}: {len(a) / RATE:.1f} s, rms {rms:.0f}, peak {max(map(abs, a), default=0)} -> {path}")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "levels"
    if cmd == "levels":
        levels(float(sys.argv[2]) if len(sys.argv) > 2 else 5)
    else:
        record(sys.argv[2] if len(sys.argv) > 2 else "ab")
