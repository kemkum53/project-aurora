"""The Windows service's keeper: under the service the hub runs as this process's child and is started again here
when it exits, so the service wrapper never sees it go.

Why: the hub exits to restart (web.restart_soon after the setup wizard and some settings) and expects to be started
again, as Docker and systemd do. Under the Windows service WinSW then tells the service manager that the service
stopped, which the LocalService account may not do: WinSW's thread died with "access denied", the service still
showed Running and no hub was in it (a user's first setup, 2026-11-30). Here nothing is reported: the child is
started again at once after a restart, and after a crash with a growing pause (2, 4 ... 60 s) so a hub that cannot
start does not spin.

Stopping the service: WinSW sends Ctrl+C and then ends the whole process tree; the child is stopped with it.
Small on purpose: no hub module is imported here (they load the settings and the models), only problems.py (it
needs paths.py alone) to note a crash as AUR-101 with the last lines of the hub's log.
"""
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))


def log(msg):
    print(f"{time.strftime('%Y-%m-%d %H:%M:%S')} INFO supervise: {msg}", file=sys.stderr, flush=True)


def _crash(code, ran):
    try:
        import paths
        import problems
        tail = ""
        try:
            with open(paths.STATE / "logs" / "hub.log", "rb") as f:
                f.seek(0, 2)
                f.seek(max(0, f.tell() - 6000))
                tail = " | ".join(f.read().decode("utf-8", "replace").strip().splitlines()[-10:])
        except OSError:
            pass
        problems.report("AUR-101", f"exit code {code} ({code & 0xFFFFFFFF:#x}) after {ran:.0f} s; last log lines: {tail}")
    except Exception as e:              # noqa: BLE001 - never stop the keeper over a note
        log(f"could not note the crash: {e}")


def run(script=None):
    script = script or os.path.join(HERE, "main.py")
    env = dict(os.environ, AURORA_CHILD="1")
    pause = 2
    while True:
        started = time.monotonic()
        child = subprocess.Popen([sys.executable, script], cwd=HERE, env=env)
        try:
            while True:                     # in steps: an endless wait on Windows does not see Ctrl+C
                try:
                    code = child.wait(timeout=1)
                    break
                except subprocess.TimeoutExpired:
                    pass
        except KeyboardInterrupt:           # the service is stopping
            try:
                child.wait(timeout=15)
            except (subprocess.TimeoutExpired, KeyboardInterrupt):
                child.kill()
            return 0
        ran = time.monotonic() - started
        if code == 0:
            log("the hub restarts")
            pause = 2
            continue
        if ran > 120:
            pause = 2
        log(f"the hub stopped with code {code} after {ran:.0f} s: started again in {pause} s")
        _crash(code, ran)
        time.sleep(pause)
        pause = min(pause * 2, 60)


if __name__ == "__main__":
    sys.exit(run())
