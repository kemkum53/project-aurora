"""Start Aurora PC and keep it running (what the sign-in entry and the installer start).

The app (agent.py) runs as a child: when it stops on its own (a crash in a native library, the tray's loop ending)
it is started again, with its crash output kept in agent.err.log. pythonw has no stderr, so before this the app
could end with nothing written anywhere (2026-11-19). It is not started again when it was quit on purpose (the
tray's Quit, exit code 0) or another copy already runs (ALREADY).

    pythonw.exe run.py
"""

import os
import pathlib
import subprocess
import sys
import time

APP = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(APP))
ALREADY = 3          # agent.py: the port is taken, another copy runs
BACKOFF_S = (3, 10, 30, 60, 120)


def _log(home, text):
    try:
        with open(home / "agent.log", "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')},000 WARNING run: {text}\n")
    except OSError:
        pass


def main():
    from common import aurora_home
    home = aurora_home()
    home.mkdir(parents=True, exist_ok=True)
    py = pathlib.Path(sys.executable)
    quick = 0
    while True:
        started = time.time()
        err_file = home / "agent.err.log"
        try:
            if err_file.stat().st_size > 2_000_000:          # one older copy is enough
                os.replace(err_file, err_file.with_suffix(".log.1"))
        except OSError:
            pass
        with open(err_file, "ab") as err:
            err.write(f"\n--- {time.strftime('%Y-%m-%d %H:%M:%S')} start\n".encode())
            err.flush()
            rc = subprocess.call([str(py), str(APP / "agent.py")], cwd=str(APP), stdout=err, stderr=err,
                                 env={**os.environ, "AURORA_SUPERVISED": "1"})
        if rc in (0, ALREADY):
            return
        quick = quick + 1 if time.time() - started < 120 else 0
        wait = BACKOFF_S[min(quick, len(BACKOFF_S) - 1)]
        _log(home, f"Aurora PC stopped (exit code {rc:#x}), starting again in {wait} s (output: agent.err.log)")
        time.sleep(wait)


if __name__ == "__main__":
    main()
