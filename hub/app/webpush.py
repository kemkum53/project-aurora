"""Notifications on the phone from the Aurora app itself (Web Push), not the Home Assistant app.

The installed app (on an iPhone: added to the home screen from Safari) asks for permission and subscribes
with the hub's public key; the hub sends each notification to the push service the subscription names
(Apple, Google, Mozilla), encrypted for that device (RFC 8291, aes128gcm) and signed with the hub's key
(VAPID, RFC 8292). The push service sees only the encrypted payload. Keys and subscriptions are kept in
the state folder, readable by the hub only.
"""

import base64
import json
import logging
import os
import secrets
import struct
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from cryptography.hazmat.primitives import hashes, hmac, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

log = logging.getLogger("webpush")

# The push services want a contact in the signature (Apple refuses a token without one): the owner's address
# from the settings (Settings > Notifications), never one written here.


def subject():
    contact = (os.environ.get("WEBPUSH_SUBJECT") or "").strip()
    if not contact:
        return "mailto:aurora@example.com"
    return contact if contact.startswith(("mailto:", "https:")) else f"mailto:{contact}"


def b64u(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def unb64u(text):
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _hkdf(salt, ikm, info, length):
    """HKDF-SHA256, one block (all lengths here are at most 32)."""
    h = hmac.HMAC(salt, hashes.SHA256())
    h.update(ikm)
    prk = h.finalize()
    h = hmac.HMAC(prk, hashes.SHA256())
    h.update(info + b"\x01")
    return h.finalize()[:length]


def _point(public_key):
    return public_key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


def encrypt(payload, p256dh, auth):
    """RFC 8291: the body of one push message for a subscription's keys."""
    ua_public = unb64u(p256dh)
    auth_secret = unb64u(auth)
    ua_key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua_public)
    as_private = ec.generate_private_key(ec.SECP256R1())
    as_public = _point(as_private.public_key())
    shared = as_private.exchange(ec.ECDH(), ua_key)
    ikm = _hkdf(auth_secret, shared, b"WebPush: info\x00" + ua_public + as_public, 32)
    salt = secrets.token_bytes(16)
    cek = _hkdf(salt, ikm, b"Content-Encoding: aes128gcm\x00", 16)
    nonce = _hkdf(salt, ikm, b"Content-Encoding: nonce\x00", 12)
    cipher = AESGCM(cek).encrypt(nonce, payload + b"\x02", None)      # \x02: the last (only) record
    return salt + struct.pack(">IB", 4096, len(as_public)) + as_public + cipher


class Push:
    def __init__(self, path):
        self.path = path
        self.lock = threading.Lock()
        try:
            with open(path, encoding="utf-8") as f:
                self.state = json.load(f)
        except (OSError, ValueError):
            self.state = {}
        if not self.state.get("key"):
            key = ec.generate_private_key(ec.SECP256R1())
            self.state["key"] = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                                  serialization.NoEncryption()).decode()
            self.state.setdefault("subs", [])
            self._save()
        self.key = serialization.load_pem_private_key(self.state["key"].encode(), None)
        self.public = b64u(_point(self.key.public_key()))

    def _save(self):
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.state, f)
        os.chmod(tmp, 0o600)
        os.replace(tmp, self.path)

    # subscriptions -------------------------------------------------------------------------

    def subs(self):
        return list(self.state.get("subs") or [])

    def subscribe(self, sub, device=""):
        """sub: the browser's PushSubscription as JSON ({endpoint, keys: {p256dh, auth}})."""
        endpoint = str(sub.get("endpoint") or "")
        keys = sub.get("keys") or {}
        if not endpoint.startswith("https://") or not keys.get("p256dh") or not keys.get("auth"):
            raise ValueError("not a push subscription")
        entry = {"endpoint": endpoint, "keys": {"p256dh": keys["p256dh"], "auth": keys["auth"]},
                 "device": str(device or "")[:60], "at": time.time()}
        with self.lock:
            self.state["subs"] = [s for s in self.subs() if s["endpoint"] != endpoint] + [entry]
            self._save()
        log.info("push subscription added: %s (%s)", entry["device"] or "?", urllib.parse.urlsplit(endpoint).netloc)

    def unsubscribe(self, endpoint):
        with self.lock:
            before = len(self.subs())
            self.state["subs"] = [s for s in self.subs() if s["endpoint"] != endpoint]
            self._save()
        return before != len(self.subs())

    def has(self, endpoint):
        return any(s["endpoint"] == endpoint for s in self.subs())

    # sending -------------------------------------------------------------------------------

    def _vapid(self, endpoint):
        u = urllib.parse.urlsplit(endpoint)
        header = b64u(json.dumps({"typ": "JWT", "alg": "ES256"}).encode())
        claims = b64u(json.dumps({"aud": f"{u.scheme}://{u.netloc}", "exp": int(time.time()) + 12 * 3600,
                                  "sub": subject()}).encode())
        r, s = decode_dss_signature(self.key.sign(f"{header}.{claims}".encode(), ec.ECDSA(hashes.SHA256())))
        return f"vapid t={header}.{claims}.{b64u(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}, k={self.public}"

    def send_one(self, sub, message):
        """True when the push service took it; a subscription it no longer knows is removed."""
        body = encrypt(json.dumps(message, ensure_ascii=False).encode(), sub["keys"]["p256dh"], sub["keys"]["auth"])
        req = urllib.request.Request(sub["endpoint"], data=body, method="POST", headers={
            "Content-Encoding": "aes128gcm", "Content-Type": "application/octet-stream", "TTL": "3600",
            "Urgency": message.get("urgency", "high"), "Authorization": self._vapid(sub["endpoint"])})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return 200 <= r.status < 300
        except urllib.error.HTTPError as e:
            try:
                detail = e.read()[:200].decode(errors="replace")
            except Exception:
                detail = ""
            if e.code in (404, 410):
                self.unsubscribe(sub["endpoint"])
                log.info("push subscription gone (%d), removed: %s", e.code, sub.get("device") or "?")
            else:
                log.warning("push refused (%d): %s", e.code, detail)
            return False
        except OSError as e:
            log.warning("push failed: %s", e)
            return False

    def send(self, text, title="Aurora", url="/aurora", tag=None):
        """To every subscribed device; True when at least one push service took it."""
        message = {"title": title, "body": text, "url": url, "tag": tag or ""}
        sent = sum(self.send_one(s, message) for s in self.subs())
        if sent:
            log.info("push notification to %d device(s): %s", sent, text[:120])
        return sent > 0
