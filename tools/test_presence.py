"""presence.py without Home Assistant notifications: the location comes from the Aurora phone app's "locate" tool,
Home Assistant is only told home or away (2026-11-19). Run: python tools/test_presence.py"""

import json
import pathlib
import sys
import types

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "hub" / "app"))

import adpbridge  # noqa: E402
import presence  # noqa: E402

fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(("ok  " if ok else "FAIL") + f" {name}: {got!r}" + ("" if ok else f" (want {want!r})"))


class FakeHA:
    enabled = True

    def __init__(self):
        self.calls = []

    def _req(self, method, path, body=None, timeout=8):
        self.calls.append((method, path, body))
        return None


class FakeAdpHub:
    def __init__(self, fix, online=True):
        self.fix, self._online, self.calls = fix, online, []
        self.devices = {"phone": {"kind": "phone", "manifest": {"tools": [{"name": "locate"}]}},
                        "camera": {"kind": "camera", "manifest": {"tools": [{"name": "look"}]}}}

    def online(self, did):
        return self._online

    def call_threadsafe(self, did, tool, args=None, timeout=30, confirmed=False):
        self.calls.append((did, tool))
        return [{"type": "text", "text": json.dumps(self.fix)}]


ha = FakeHA()
p = presence.Presence(types.SimpleNamespace(scheduler=None), ha)
check("no notify method left (Home Assistant is no notification channel)", hasattr(p, "notify"), False)

adpbridge.BRIDGE = None
p.state["home"] = "not_home"
check("no bridge: an error, not a crash", "error" in p.locate(), True)

fake = FakeAdpHub({"lat": 40.99, "lon": 29.03, "accuracy_m": 12, "place": "Main St., Springfield", "battery": 64})
adpbridge.BRIDGE = types.SimpleNamespace(hub=fake)
presence.HOME = (None, None)
out = p.locate()
check("away: asks the phone app's locate", fake.calls, [("phone", "locate")])
check("place from the phone", out.get("place"), "Main St., Springfield")
check("battery kept for the prompt", p.state["battery"], 64)

fake._online = False
check("phone app offline: an error", "error" in p.locate(), True)

fake._online = True
fake.fix = {"error": "no location permission on the phone"}
check("the phone's own error is passed on", p.locate().get("error"), "no location permission on the phone")

p.state["home"] = "home"
fake.calls.clear()
check("at home: from the Wi-Fi, the phone is not asked", (p.locate()["home"], fake.calls), (True, []))

p.state["since"] = 0
p._tell_ha("not_home")
check("Home Assistant told home or away", ha.calls[-1][:2], ("POST", "states/sensor.aurora_home"))
check("its state", ha.calls[-1][2]["state"], "not_home")

# Leaving is not decided from a quiet phone alone (2026-11-23: 11 "left home" checks while the user was home).
import time  # noqa: E402


class Sched:
    def __init__(self):
        self.events = []

    def event(self, name):
        self.events.append(name)


class Hub:
    def __init__(self):
        self.scheduler, self.at_desk, self.last_sat, self.last_user_at = Sched(), None, None, 0.0

    def desk(self):
        return self.at_desk

    def label(self, sid):
        return {"pc": "PC (desk)", "satellite": "Satellite (living room)"}.get(sid, sid)


class Conn:
    def __init__(self, addr):
        self.remote_address = (addr, 50000)


presence.PHONE_IP, presence.HOME = "192.168.1.8", ("52.5200", "13.4050")
presence.Presence._own_ip = staticmethod(lambda: "192.168.1.21")


def quiet_phone(minutes, hub=None, fix=None, lan=None, phone_online=True):
    """A fresh Presence at home whose phone has been quiet on the Wi-Fi for `minutes`; one poll."""
    hub = hub or Hub()
    q = presence.Presence(hub, ha)
    q.started = time.time() - 3600
    q.wifi_check = lambda: False
    q.network_ok = lambda: True
    q.state.update(home="home", since=time.time() - 7200, wifi_seen=time.time() - minutes * 60,
                   located=time.time())
    fa = FakeAdpHub(fix or {"error": "no location"}, online=phone_online)
    fa._conns = {"phone": Conn(lan)} if lan else {}
    adpbridge.BRIDGE = types.SimpleNamespace(hub=fa)
    q.poll()
    return q, hub, fa


q, h, _ = quiet_phone(6)
check("quiet 6 min, no sign, no location: still home (waits 15 min)", (q.state["home"], h.scheduler.events),
      ("home", []))
q, h, _ = quiet_phone(16)
check("quiet 16 min, no sign, no location: left", (q.state["home"], h.scheduler.events), ("not_home", ["leave"]))
check("left since the phone went quiet", int((time.time() - q.state["since"]) // 60), 16)

h = Hub()
h.at_desk = "pc"
q, h, _ = quiet_phone(30, h)
check("input on a PC keeps it home", (q.state["home"], h.scheduler.events), ("home", []))

h = Hub()
h.last_sat, h.last_user_at = "satellite", time.time() - 60
q, h, _ = quiet_phone(30, h)
check("a request from the satellite a minute ago keeps it home", (q.state["home"], h.scheduler.events), ("home", []))

h = Hub()
h.last_sat, h.last_user_at = "phone", time.time() - 60
q, h, _ = quiet_phone(30, h)
check("a request from the phone app is no sign of home", q.state["home"], "not_home")

q, h, _ = quiet_phone(30, lan="192.168.1.8")
check("the phone app connected from the home network keeps it home", q.state["home"], "home")
q, h, _ = quiet_phone(30, lan="85.105.1.2")
check("... from outside (mobile data) does not", q.state["home"], "not_home")

q, h, fa = quiet_phone(30, fix={"lat": 52.5205, "lon": 13.4053, "accuracy_m": 20})
check("quiet, but the phone app's location is at home", (q.state["home"], fa.calls), ("home", [("phone", "locate")]))
q.poll()
check("... not asked again on the next poll", fa.calls, [("phone", "locate")])
q.state["wifi_seen"] -= 3600
q.state["asked_gps"] -= 1000
q.state["gps_home_at"] -= 1000
q.poll()
check("... still quiet 15 min later: asked again, still at home", (q.state["home"], len(fa.calls)), ("home", 2))
q, h, _ = quiet_phone(6, fix={"lat": 39.70, "lon": 27.95, "accuracy_m": 20})
check("quiet 6 min and the phone app is 8 km away: left at once", (q.state["home"], h.scheduler.events),
      ("not_home", ["leave"]))

q, h, _ = quiet_phone(3)
check("quiet 3 min: home as before", q.state["home"], "home")

print("all passed" if not fails else f"{fails} failed")
sys.exit(1 if fails else 0)
