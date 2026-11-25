"""A PC's microphone and speaker switches, from the hub and from the PC (test hub 8190, test PC 8791).
python tools/audio_probe.py <hub key>"""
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


def req(url, body=None, key=KEY):
    h = {"Content-Type": "application/json"}
    if key:
        h["Authorization"] = f"Bearer {key}"
    r = urllib.request.Request(url, json.dumps(body).encode() if body is not None else None, h)
    try:
        with urllib.request.urlopen(r, timeout=30) as resp:
            return json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as e:
        return {"http": e.code}


def pc_caps():
    return {c["id"]: c["on"] for c in req(PC + "/api/state", key=None)["capabilities"] if c["id"] in ("mic", "speaker")}


def hub_audio():
    arm = next((a for a in req(HUB + "/api/hub/arms")["arms"] if a["id"] == "testpc"), {})
    return {k: v for k, v in (arm.get("audio") or {}).items() if k in ("mic", "speaker")}


def wait(cond, s=15):
    for _ in range(s * 4):
        if cond():
            return True
        time.sleep(0.25)
    return False


check("hub knows the PC's audio", wait(lambda: hub_audio() == {"mic": True, "speaker": True}), True)
r = req(HUB + "/api/hub/arms/testpc/capability", {"id": "mic", "on": False})
check("hub switches the PC's microphone off", r.get("ok"), True)
check("the PC's own switch is off", pc_caps(), {"mic": False, "speaker": True})
check("the hub's card shows it", hub_audio(), {"mic": False, "speaker": True})
check("the HUD's listening switch follows the main PC", wait(lambda: req(HUB + "/api/hub/live").get("settings", {}).get("pc_voice") is False), True)
t0 = time.time()
req(PC + "/api/capability", {"id": "speaker", "on": False}, key=None)
check("a switch on the PC reaches the hub at once", wait(lambda: hub_audio().get("speaker") is False, 5), True)
print(f"     in {time.time() - t0:.1f} s")
check("a stranger cannot switch it", req(PC + "/remote/capability", {"id": "mic", "on": True}, key="wrong").get("http"), 401)
req(HUB + "/api/hub/settings", {"pc_voice": True})
check("the HUD's listening switch turns the PC's microphone on", wait(lambda: pc_caps()["mic"] is True, 10), True)
req(PC + "/api/capability", {"id": "speaker", "on": True}, key=None)
req(PC + "/api/capability", {"id": "mic", "on": False}, key=None)     # leave the test PC deaf
print("all passed" if not failed else f"{failed} failed")
