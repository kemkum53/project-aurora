"""Pairing (ADP v1 §5), without the network: the hub's desk of pending requests and the device's side.

The HTTP layer only moves these JSON bodies:
    device  POST /adp/v1/pair         body = DevicePairing.request()       -> PairingDesk.submit()
    hub     200                       PairingDesk.submit() result          -> DevicePairing.accept()
    device  GET  /adp/v1/pair/<id>    headers = DevicePairing.poll_headers() -> PairingDesk.collect()
    hub     200                       PairingDesk.collect() result         -> DevicePairing.finish()
Approving happens on the admin page only: PairingDesk.approve() is never reachable with a device's
credentials.
"""

import base64
import re
import secrets
import threading
import time
from dataclasses import dataclass, field

from . import crypto

PENDING_S = 600            # a request waits this long for the user
MAX_PER_SOURCE = 5         # pending requests from one address
MAX_PENDING = 50
KIND = re.compile(r"^[a-z][a-z0-9-]{0,31}$")
DEVICE_ID = re.compile(r"^[a-z][a-z0-9-]{0,31}$")
SCOPE = re.compile(r"^(ask|notify|listen|manage|show|stream:(audio_in|video_in)|event:[a-z][a-z0-9_.-]{0,63}|"
                   r"task|redact|vault_names|secret:use|mcp:[a-z][a-z0-9_-]{0,31}|ticket:[a-z_]{1,32})$")
LEVEL2_SCOPES = re.compile(r"^(task|redact|vault_names|secret:use|mcp:.*|ticket:.*)$")


class PairingError(Exception):
    """Refused, with a code from §6.6 (bad_request, denied, expired, busy)."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def b64(data):
    return base64.urlsafe_b64encode(bytes(data)).decode().rstrip("=")


def unb64(text, what="value"):
    try:
        text = str(text)
        return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    except (ValueError, TypeError):
        raise PairingError("bad_request", f"{what} is not base64url") from None


def _minute(now):
    return int(now // 60)


def _text(body, key, limit, required=True):
    v = body.get(key)
    if not required and (v is None or v == ""):
        return ""
    if not isinstance(v, str) or not v.strip() or len(v) > limit or any(ord(c) < 32 for c in v):
        raise PairingError("bad_request", f"{key}: text of 1-{limit} printable characters")
    return v.strip()


@dataclass
class Pending:
    pair_id: str
    source: str
    kind: str
    name: str
    ui: str
    sw: str
    level: int
    wants: list
    device_public: bytes
    nonce_device: bytes
    nonce_hub: bytes
    code: str
    created: float
    state: str = "pending"          # pending | approved | rejected
    device_id: str = ""
    scopes: list = field(default_factory=list)
    tools: dict = field(default_factory=dict)
    cert: object = None

    def summary(self, now=None):
        """What the admin page shows for it."""
        return {"pair_id": self.pair_id, "code": self.code, "kind": self.kind, "name": self.name, "ui": self.ui,
                "sw": self.sw, "level": self.level, "wants": list(self.wants), "source": self.source,
                "age_s": int((now or time.time()) - self.created), "state": self.state}


class PairingDesk:
    """The hub's pending pairing requests. Thread-safe; `clock` is replaceable for tests."""

    def __init__(self, ca_key, ca_cert, hub_name="Aurora", clock=time.time):
        self.ca_key, self.ca_cert, self.hub_name, self.clock = ca_key, ca_cert, hub_name, clock
        self.ca_der = crypto.cert_der(ca_cert)
        self._pending = {}
        self._lock = threading.Lock()

    def _expire(self):
        now = self.clock()
        for pid in [p for p, r in self._pending.items() if now - r.created > PENDING_S]:
            del self._pending[pid]

    def submit(self, body, source):
        """A device asks to pair. Returns the hub's answer; the code goes to the admin page."""
        if not isinstance(body, dict) or body.get("v") != 1:
            raise PairingError("version", "ADP v1 pairing expected")
        kind = str(body.get("kind") or "")
        if not KIND.match(kind):
            raise PairingError("bad_request", "kind: lowercase letters, digits and '-'")
        name = _text(body, "name", 64)
        ui = _text(body, "ui", 256, required=False)
        if ui and not re.match(r"^https?://", ui):
            raise PairingError("bad_request", "ui: an http(s) address")
        sw = _text(body, "sw", 64, required=False)
        level = body.get("level", 1)
        if level not in (1, 2):
            raise PairingError("bad_request", "level: 1 or 2")
        wants = body.get("wants") or []
        if not isinstance(wants, list) or len(wants) > 32 or not all(isinstance(w, str) and SCOPE.match(w)
                                                                       for w in wants):
            raise PairingError("bad_request", "wants: up to 32 known scopes")
        if level == 1 and any(LEVEL2_SCOPES.match(w) for w in wants):
            raise PairingError("denied", "a level 1 device cannot ask for level 2 scopes")
        device_public = unb64(body.get("key"), "key")
        try:
            crypto.public_from_der(device_public)
        except crypto.CryptoError as e:
            raise PairingError("bad_request", str(e)) from None
        nonce_device = unb64(body.get("nonce"), "nonce")
        if len(nonce_device) != 16:
            raise PairingError("bad_request", "nonce: 16 bytes")
        with self._lock:
            self._expire()
            if len(self._pending) >= MAX_PENDING or \
                    sum(r.source == source for r in self._pending.values()) >= MAX_PER_SOURCE:
                raise PairingError("busy", "too many pairing requests waiting")
            # The same device asking again (it restarted while waiting): its new request replaces the old one,
            # so a restart never locks it out for ten minutes.
            for pid in [k for k, r in self._pending.items() if r.device_public == device_public and r.state == "pending"]:
                del self._pending[pid]
            nonce_hub = crypto.nonce()
            req = Pending(pair_id=secrets.token_urlsafe(12), source=source, kind=kind, name=name, ui=ui, sw=sw,
                          level=level, wants=wants, device_public=device_public, nonce_device=nonce_device,
                          nonce_hub=nonce_hub,
                          code=crypto.pairing_code(self.ca_der, device_public, nonce_device, nonce_hub),
                          created=self.clock())
            self._pending[req.pair_id] = req
        return {"v": 1, "pair_id": req.pair_id, "hub_ca": b64(self.ca_der), "nonce": b64(nonce_hub),
                "hub_name": self.hub_name, "expires": int(req.created + PENDING_S)}

    def pending(self):
        with self._lock:
            self._expire()
            now = self.clock()
            return [r.summary(now) for r in self._pending.values()]

    def get(self, pair_id):
        with self._lock:
            self._expire()
            return self._pending.get(pair_id)

    def approve(self, pair_id, device_id, scopes=(), tools=None):
        """The user approved on the admin page. Issues the certificate; the device collects it."""
        if not DEVICE_ID.match(device_id or ""):
            raise PairingError("bad_request", "device id: lowercase letters, digits and '-'")
        with self._lock:
            self._expire()
            req = self._pending.get(pair_id)
            if req is None:
                raise PairingError("expired", "no such pairing request (expired?)")
            if req.state != "pending":
                raise PairingError("bad_request", f"already {req.state}")
            scopes = [s for s in scopes if s in req.wants]          # never more than it asked for
            if req.level == 1 and any(LEVEL2_SCOPES.match(s) for s in scopes):
                raise PairingError("denied", "level 2 scopes for a level 1 device")
            req.cert = crypto.issue_device(self.ca_key, self.ca_cert, req.device_public, device_id, req.kind)
            req.state, req.device_id, req.scopes, req.tools = "approved", device_id, scopes, dict(tools or {})
            return req

    def reject(self, pair_id):
        with self._lock:
            req = self._pending.get(pair_id)
            if req is not None:
                req.state = "rejected"

    def collect(self, pair_id, signature_b64):
        """The device asks how its request stands, signing the pair id and the current minute with its key.
        An approved request is handed out once and forgotten."""
        with self._lock:
            self._expire()
            req = self._pending.get(pair_id)
            if req is None:
                raise PairingError("expired", "no such pairing request (expired?)")
            sig = unb64(signature_b64, "signature")
            m = _minute(self.clock())
            if not any(crypto.verify(req.device_public, sig, "adp-v1-poll", pair_id, mm) for mm in (m, m - 1, m + 1)):
                raise PairingError("denied", "bad signature")
            if req.state == "pending":
                return {"v": 1, "status": "pending"}
            del self._pending[pair_id]
            if req.state == "rejected":
                return {"v": 1, "status": "rejected"}
            return {"v": 1, "status": "approved", "device_id": req.device_id, "scopes": req.scopes,
                    "cert": b64(crypto.cert_der(req.cert))}


class DevicePairing:
    """The device's side of one pairing attempt."""

    def __init__(self, key, kind, name, ui="", sw="", wants=(), level=1, clock=time.time):
        self.key, self.clock = key, clock
        self.body = {"v": 1, "kind": kind, "name": name, "ui": ui, "sw": sw, "level": level,
                     "wants": list(wants), "key": b64(crypto.public_der(key))}
        self.nonce_device = crypto.nonce()
        self.body["nonce"] = b64(self.nonce_device)
        self.pair_id = self.hub_ca = self.code = self.hub_name = None

    def request(self):
        return dict(self.body)

    def accept(self, answer, server_cert_der=None):
        """The hub's answer to the request. server_cert_der: the certificate the TLS connection showed; it must
        come from the authority the hub named. Returns the code the device's page shows."""
        if not isinstance(answer, dict) or answer.get("v") != 1:
            raise PairingError("version", "ADP v1 answer expected")
        ca = crypto.cert_from_der(unb64(answer.get("hub_ca"), "hub_ca"))
        if server_cert_der is not None:
            try:
                crypto.check_issued(crypto.cert_from_der(server_cert_der), ca)
            except crypto.CryptoError as e:
                raise PairingError("denied", f"the hub's TLS certificate is not from its authority: {e}") from None
        nonce_hub = unb64(answer.get("nonce"), "nonce")
        self.pair_id = str(answer.get("pair_id") or "")
        self.hub_ca, self.hub_name = ca, str(answer.get("hub_name") or "Aurora")[:64]
        self.code = crypto.pairing_code(crypto.cert_der(ca), crypto.public_der(self.key), self.nonce_device, nonce_hub)
        return self.code

    def poll_headers(self):
        sig = crypto.sign(self.key, "adp-v1-poll", self.pair_id, _minute(self.clock()))
        return {"ADP-Sig": b64(sig)}

    def finish(self, answer):
        """The hub's answer to a poll: None while pending; the identity once approved; PairingError if
        rejected or wrong."""
        status = answer.get("status") if isinstance(answer, dict) else None
        if status == "pending":
            return None
        if status == "rejected":
            raise PairingError("denied", "the user rejected the pairing")
        if status != "approved":
            raise PairingError("bad_request", f"unexpected answer {status!r}")
        cert = crypto.cert_from_der(unb64(answer.get("cert"), "cert"))
        try:
            crypto.check_issued(cert, self.hub_ca)
        except crypto.CryptoError as e:
            raise PairingError("denied", str(e)) from None
        if crypto.public_der(cert) != crypto.public_der(self.key):
            raise PairingError("denied", "the certificate is not for this device's key")
        device_id = crypto.device_id_of(cert)
        if device_id != answer.get("device_id"):
            raise PairingError("denied", "device id mismatch")
        return Identity(device_id=device_id, key=self.key, cert=cert, hub_ca=self.hub_ca,
                        scopes=list(answer.get("scopes") or []), hub_name=self.hub_name)


@dataclass
class Identity:
    """What a paired device keeps: its key and certificate, and the pinned hub authority."""
    device_id: str
    key: object
    cert: object
    hub_ca: object
    scopes: list
    hub_name: str = "Aurora"
    hub_addr: str = ""

    def save(self, store):
        import json
        store.put("device.key", crypto.key_to_pem(self.key))
        store.put("device.crt", crypto.cert_to_pem(self.cert))
        store.put("hub-ca.crt", crypto.cert_to_pem(self.hub_ca))
        store.put("identity.json", json.dumps({"device_id": self.device_id, "scopes": self.scopes,
                                                "hub_name": self.hub_name, "hub_addr": self.hub_addr}).encode())

    @classmethod
    def load(cls, store):
        """The saved identity, or None when the device is not paired."""
        import json
        parts = [store.get(n) for n in ("device.key", "device.crt", "hub-ca.crt", "identity.json")]
        if not all(parts):
            return None
        meta = json.loads(parts[3])
        return cls(device_id=meta["device_id"], key=crypto.key_from_pem(parts[0]),
                   cert=crypto.cert_from_pem(parts[1]), hub_ca=crypto.cert_from_pem(parts[2]),
                   scopes=meta.get("scopes") or [], hub_name=meta.get("hub_name") or "Aurora",
                   hub_addr=meta.get("hub_addr") or "")

    @staticmethod
    def forget(store):
        """Unpaired: the certificate and pinned authority go; the device key stays for the next pairing."""
        for n in ("device.crt", "hub-ca.crt", "identity.json"):
            store.delete(n)


def suggest_id(kind, taken):
    """A free device id from the kind: camera, camera-2, ..."""
    base = re.sub(r"[^a-z0-9-]", "", kind.lower())[:28] or "device"
    if not base[0].isalpha():
        base = "d" + base
    if base not in taken:
        return base
    n = 2
    while f"{base}-{n}" in taken:
        n += 1
    return f"{base}-{n}"
