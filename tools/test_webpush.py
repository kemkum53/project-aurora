"""Web Push tests for hub/app/webpush.py (no network): RFC 8291's example, a subscription's life, a VAPID token.

    python tools/test_webpush.py
"""

import base64
import json
import pathlib
import sys
import tempfile
import urllib.error

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "hub" / "app"))
import webpush  # noqa: E402
from cryptography.hazmat.primitives import hashes, serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import ec  # noqa: E402
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature  # noqa: E402

failed = 0


def check(name, got, want):
    global failed
    ok = got == want
    failed += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {name}: {got!r}" + ("" if ok else f" (want {want!r})"))


# RFC 8291, Appendix A: the same keys and salt give the same message, byte for byte.
AS_PRIVATE = "yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"
UA_PUBLIC = "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4"
AUTH = "BTBZMqHH6r4Tts7J_aSIgg"
SALT = "DGv6ra1nlYgDCS1FRnbzlw"
WANT = ("DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A"
        "_yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN")
real_gen, real_salt = webpush.ec.generate_private_key, webpush.secrets.token_bytes
webpush.ec.generate_private_key = lambda curve: ec.derive_private_key(
    int.from_bytes(webpush.unb64u(AS_PRIVATE), "big"), ec.SECP256R1())
webpush.secrets.token_bytes = lambda n: webpush.unb64u(SALT)
body = webpush.encrypt(b"When I grow up, I want to be a watermelon", UA_PUBLIC, AUTH)
webpush.ec.generate_private_key, webpush.secrets.token_bytes = real_gen, real_salt
check("RFC 8291 example message", webpush.b64u(body), WANT)

# Keys are made once and kept; subscriptions come and go.
path = tempfile.mkdtemp() + "/webpush.json"
p = webpush.Push(path)
check("the same key after a restart", webpush.Push(path).public, p.public)
check("public key: an uncompressed P-256 point", (len(webpush.unb64u(p.public)), webpush.unb64u(p.public)[0]), (65, 4))
ua = ec.generate_private_key(ec.SECP256R1())
sub = {"endpoint": "https://web.push.apple.com/QXyz", "keys": {
    "p256dh": webpush.b64u(ua.public_key().public_bytes(serialization.Encoding.X962,
                                                        serialization.PublicFormat.UncompressedPoint)),
    "auth": webpush.b64u(b"0123456789abcdef")}}
p.subscribe(sub, "iPhone")
p.subscribe(sub, "iPhone")
check("subscribed once", [s["device"] for s in webpush.Push(path).subs()], ["iPhone"])
try:
    p.subscribe({"endpoint": "http://evil.example/x", "keys": {}})
    check("a broken subscription is refused", False, True)
except ValueError:
    check("a broken subscription is refused", True, True)

# The VAPID token: for the push service's origin, signed with the hub's key.
auth = p._vapid(sub["endpoint"])
token, key = auth.removeprefix("vapid t=").split(", k=")
head, claims, sig = token.split(".")
c = json.loads(webpush.unb64u(claims))
check("token audience and contact", (c["aud"], c["sub"].startswith("mailto:"), key), ("https://web.push.apple.com", True, p.public))
raw = webpush.unb64u(sig)
pub = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), webpush.unb64u(key))
pub.verify(encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big")),
           f"{head}.{claims}".encode(), ec.ECDSA(hashes.SHA256()))
check("token signature verifies", True, True)

# A subscription the push service no longer knows (410) is removed; other refusals keep it.
sent = []


def fake_urlopen(code):
    def urlopen(req, timeout=10):
        sent.append(req.full_url)
        raise urllib.error.HTTPError(req.full_url, code, "x", {}, None)
    return urlopen


real_open = webpush.urllib.request.urlopen
webpush.urllib.request.urlopen = fake_urlopen(429)
check("a refusal keeps it", (p.send("test"), len(p.subs())), (False, 1))
webpush.urllib.request.urlopen = fake_urlopen(410)
check("gone: removed", (p.send("test"), len(p.subs())), (False, 0))
webpush.urllib.request.urlopen = real_open

print(f"{'all passed' if not failed else f'{failed} failed'}")
raise SystemExit(1 if failed else 0)
