"""supervise.py, the Windows service's keeper: the hub's exit (a restart) starts it again at once, a crash after a
pause, and the child knows it is the child; a crash is noted as AUR-101."""
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import time

APP = pathlib.Path(__file__).resolve().parent.parent / "hub" / "app"
fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(("ok  " if ok else "FAIL") + f" {name}: {got}" + ("" if ok else f" (want {want})"))


with tempfile.TemporaryDirectory() as d:
    runs = pathlib.Path(d) / "runs.txt"
    fake = pathlib.Path(d) / "fake_main.py"
    # runs 1 and 2 exit 0 (a restart), run 3 crashes with 3, run 4 stays
    fake.write_text(f"""import os, sys, time
p = {str(runs)!r}
with open(p, "a") as f: f.write(os.environ.get("AURORA_CHILD", "-") + chr(10))
n = len(open(p).read().split())
if n <= 2: sys.exit(0)
if n == 3: sys.exit(3)
time.sleep(30)
""")
    keeper = subprocess.Popen([sys.executable, "-c", f"import sys; sys.path.insert(0, {str(APP)!r}); import supervise; "
                               f"supervise.run({str(fake)!r})"], stderr=subprocess.PIPE, text=True,
                              env=dict(os.environ, AURORA_DATA=d))
    t0 = time.monotonic()
    while time.monotonic() - t0 < 15 and (not runs.exists() or len(runs.read_text().split()) < 4):
        time.sleep(0.2)
    took = time.monotonic() - t0
    keeper.kill()
    out = keeper.stderr.read()
    lines = runs.read_text().split() if runs.exists() else []
    check("a restart and a crash: started 4 times", len(lines), 4)
    check("the child knows it is the child", set(lines), {"1"})
    check("a crash waits before the next start (2 s)", 2 <= took < 10, True)
    check("the keeper says why", "restarts" in out and "code 3" in out, True)
    noted = [json.loads(x) for x in (pathlib.Path(d) / "state" / "problems.jsonl").read_text().splitlines()]
    check("the crash is noted (not the restarts)", [(r["code"], r["detail"][:12]) for r in noted],
          [("AUR-101", "exit code 3 ")])
print("all passed" if not fails else f"{fails} failed")
sys.exit(1 if fails else 0)
