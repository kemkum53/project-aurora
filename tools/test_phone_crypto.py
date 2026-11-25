"""The phone app's ADP crypto (phone/lib/adp/crypto.dart) against the adp package, both ways.

    python tools/test_phone_crypto.py
"""
import json
import os
import pathlib
import shutil
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packages" / "adp"))
from adp import crypto  # noqa: E402
from adp.pairing import b64, unb64  # noqa: E402

PHONE = ROOT / "phone"
FIX = PHONE / "test" / "fixtures"
fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {name}" + ("" if ok else f": {got!r} (want {want!r})"))


def flutter(step):
    r = subprocess.run("flutter test test/crypto_test.dart", cwd=PHONE, shell=True, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", env={**os.environ, "STEP": step})
    ok = r.returncode == 0
    check(f"dart {step}", ok, True)
    if not ok:
        print(r.stdout[-2000:], r.stderr[-1000:])
    return ok


if shutil.which("flutter") is None:
    print("skip: no Flutter here (the phone's Dart side is checked where Flutter is installed)")
elif flutter("make"):
    d = json.loads((FIX / "dart_out.json").read_text())
    spki = unb64(d["spki"])
    check("python reads the dart key", crypto.public_der(crypto.public_from_der(spki)), spki)
    check("python verifies the dart signature", crypto.verify(spki, unb64(d["sig"]), "adp-v1-poll", "pair-1", 29530000),
          True)
    check("a changed message fails", crypto.verify(spki, unb64(d["sig"]), "adp-v1-poll", "pair-2", 29530000), False)
    check("same pairing code", d["code"], crypto.pairing_code(bytes(range(40)), spki, bytes([7] * 16), bytes([9] * 16)))
    key = crypto.key_from_pem(d["pem"].encode())
    check("the PKCS#8 PEM is the same key", crypto.public_der(key), spki)
    ca_key, ca = crypto.new_ca("Aurora ADP")
    other_key, other = crypto.new_ca("Someone else")
    cert = crypto.issue_device(ca_key, ca, crypto.public_from_der(spki), "phone", "phone")
    srv_key = crypto.new_key()
    server = crypto.issue_server(ca_key, ca, srv_key)
    (FIX / "py_out.json").write_text(json.dumps({"ca": b64(crypto.cert_der(ca)), "cert": b64(crypto.cert_der(cert)),
                                                  "other_ca": b64(crypto.cert_der(other)),
                                                  "server": b64(crypto.cert_der(server))}))
    flutter("check")
for f in ("dart_out.json", "py_out.json"):
    (FIX / f).unlink(missing_ok=True)
print("all passed" if not fails else f"{fails} failed")
sys.exit(1 if fails else 0)
