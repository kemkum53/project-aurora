"""Pairing between a test hub (8190) and a test Aurora PC (8791), both directions.

    python tools/pairing_probe.py <hub key>
The hub must run with AURORA_ARM_PORTS=8791; the PC must not be paired yet.
"""
import json
import sys
import time
import urllib.error
import urllib.request

HUB, PC, KEY = "http://127.0.0.1:8190", "http://127.0.0.1:8791", sys.argv[1]
failed = 0


def check(name, got, want):
    global failed
    ok = got == want
    failed += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {name}: {got!r}" + ("" if ok else f" (want {want!r})"))


def req(url, body=None, key=None):
    h = {"Content-Type": "application/json"}
    if key:
        h["Authorization"] = f"Bearer {key}"
    r = urllib.request.Request(url, json.dumps(body).encode() if body is not None else None, h)
    try:
        with urllib.request.urlopen(r, timeout=60) as resp:
            return json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as e:
        return {"http": e.code, **json.loads(e.read() or b"{}")}


def wait(cond, s=40):
    for _ in range(s * 2):
        if cond():
            return True
        time.sleep(0.5)
    return False


check("pc not paired", req(PC + "/hello")["paired"], False)
t0 = time.time()
found = req(HUB + "/api/hub/arms/scan", {}, KEY)["found"]
print(f"     scan took {time.time() - t0:.1f} s")
me = [f for f in found if f["id"] == "testpc"]
check("hub scan finds the PC", (len(me), me[0]["kind"] if me else None, me[0]["paired"] if me else None), (1, "pc", False))
r = req(HUB + "/api/hub/arms/pair", {"addr": me[0]["addr"], "port": 8791}, KEY)
check("pair request waits for the PC's user", r, {"id": "testpc", "state": "waiting"})
st = req(PC + "/api/state")
check("PC shows the request", (st["pairing"]["pending"] or {}).get("hub_name"), "Aurora")
check("the key is not shown to the page", "token" in (st["pairing"]["pending"] or {}), False)
check("no tools before approval", req(PC + "/mcp", {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, "wrong").get("http"), 401)
check("approve on the PC", req(PC + "/api/pair/approve", {}).get("ok"), True)
check("hub sees the PC report in", wait(lambda: any(a["id"] == "testpc" and a["seen"] for a in req(HUB + "/api/hub/arms", key=KEY)["arms"])), True)
arm = next(a for a in req(HUB + "/api/hub/arms", key=KEY)["arms"] if a["id"] == "testpc")
check("arm online with tools", (arm["online"], arm["kind"], len(arm["tools"]) > 0 or wait(
    lambda: len(next(a for a in req(HUB + "/api/hub/arms", key=KEY)["arms"] if a["id"] == "testpc")["tools"]) > 0, 30)),
      (True, "pc", True))
check("PC says paired", req(PC + "/hello")["paired"], True)

# the other way: the PC asks, the hub approves
check("remove from the hub", req(HUB + "/api/hub/arms/remove", {"id": "testpc"}, KEY).get("ok"), True)
hubs = req(PC + "/api/hubs", {"port": 8190})["hubs"]
check("PC finds the hub", [h["name"] for h in hubs], ["Aurora"])
check("PC asks the hub", req(PC + "/api/hubs/request", {"url": hubs[0]["url"]}).get("ok"), True)
reqs = req(HUB + "/api/hub/arms", key=KEY)["requests"]
check("hub lists the request", [r["id"] for r in reqs], ["testpc"])
check("approve on the hub", req(HUB + "/api/hub/arms/approve", {"id": "testpc"}, KEY).get("state"), "paired")
check("PC reports in again", wait(lambda: any(a["id"] == "testpc" and a["online"] for a in req(HUB + "/api/hub/arms", key=KEY)["arms"])), True)
check("a stranger's approved pairing is not taken", req(PC + "/pair", {"hub_url": "http://10.0.0.9:8090", "token": "x" * 20,
                                                                     "approved": True, "request_id": "guess"}).get("state"), "waiting")
req(PC + "/api/pair/reject", {})
check("hub key still works for the HUD", "config" in req(HUB + "/api/hub/config", key=KEY), True)
print("all passed" if not failed else f"{failed} failed")
