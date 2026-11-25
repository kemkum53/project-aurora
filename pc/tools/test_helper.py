"""The elevated helper's tickets: the hub signs (hub/app/tickets.py), the helper checks (pc/helper.py), with its
folder in a temporary directory. No action is run.

    python pc/tools/test_helper.py
"""
import base64
import json
import pathlib
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "pc"), str(ROOT / "hub" / "app"), str(ROOT / "packages" / "adp")]
import helper  # noqa: E402
import tickets  # noqa: E402

fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {name}: {got!r}" + ("" if ok else f" (want {want!r})"))


def refused(name, fn, why):
    try:
        fn()
        check(name, "accepted", f"refused ({why})")
    except helper.Refused as e:
        check(name, why in str(e), True)


tmp = pathlib.Path(tempfile.mkdtemp())
helper.DATA, helper.KEY, helper.PIN, helper.SEEN = tmp, tmp / "helper.key", tmp / "pin.json", tmp / "nonces.json"
tickets.init(tmp / "hub")

t = tickets.issue("pc", "unlock")
refused("nothing pinned yet", lambda: helper.check(t["ticket"], t["sig"]), "not linked")

helper.pin("pc", tickets.public_b64())
check("pinned", helper.pinned()["device"], "pc")
check("a ticket is accepted", helper.check(t["ticket"], t["sig"])["action"], "unlock")
refused("used twice", lambda: helper.check(t["ticket"], t["sig"]), "used already")

other = tickets.issue("laptop", "unlock")
refused("another device", lambda: helper.check(other["ticket"], other["sig"]), "another device")

t2 = tickets.issue("pc", "elevate", expect="Setup")
body = json.loads(base64.b64decode(t2["ticket"]))
body["expect"] = "cmd.exe"
forged = base64.b64encode(json.dumps(body, separators=(",", ":")).encode()).decode()
refused("changed after signing", lambda: helper.check(forged, t2["sig"]), "signature")

old = tickets.issue("pc", "unlock")
tickets.TTL_S, saved = -5, tickets.TTL_S
expired = tickets.issue("pc", "unlock")
tickets.TTL_S = saved
refused("expired", lambda: helper.check(expired["ticket"], expired["sig"]), "expired")

# A ticket from another hub's key
import importlib  # noqa: E402
other_hub = importlib.reload(tickets)
other_hub.init(tmp / "other-hub")
stranger = other_hub.issue("pc", "unlock")
refused("another hub", lambda: helper.check(stranger["ticket"], stranger["sig"]), "signature")
tickets.init(tmp / "hub")
tickets._key = None

# type: the secret sealed to the helper's key, bound to the device and the nonce
nonce = tickets.new_nonce()
tt = tickets.issue("pc", "type", nonce=nonce, name="wifi",
                   sealed=tickets.seal_for(helper.public_b64(), "s3cret-éßñ", "pc", nonce))
body = helper.check(tt["ticket"], tt["sig"])
from adp import crypto  # noqa: E402
check("sealed to the helper", crypto.unseal(helper.helper_key(), base64.b64decode(body["sealed"]), "pc", nonce).decode(),
      "s3cret-éßñ")
try:
    crypto.unseal(helper.helper_key(), base64.b64decode(body["sealed"]), "pc", "another-nonce")
    check("bound to its nonce", False, True)
except crypto.CryptoError:
    check("bound to its nonce", True, True)

check("hello", sorted(helper.handle({"op": "hello"})), ["device", "helper_key", "hub_key", "ok", "version"])
check("nonces expire from the list", all(v > time.time() for v in json.loads(helper.SEEN.read_text()).values()), True)
print("all passed" if not fails else f"{fails} failed")
sys.exit(1 if fails else 0)
