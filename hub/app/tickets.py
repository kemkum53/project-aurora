"""Tickets for Aurora PC's elevated helper (docs/adp-v1-level2.md §4).

The helper runs as SYSTEM and trusts nothing from the user's session: it acts only on a ticket the hub signed
with its ticket key (Ed25519, kept next to the ADP state, never leaving the hub). A ticket is JSON:

    {"v": 1, "action": "elevate" | "type" | "unlock", "device": "<device id>", "exp": <unix s>, "nonce": "<hex>",
     ...the action's own fields: "expect" (the app named on the UAC prompt), "sealed" (the secret, sealed to the
     helper's own key with the device id and the nonce as context)}

sent as {"ticket": base64(json), "sig": base64(Ed25519 signature of those bytes)}. The helper pins the public
key once (an administrator's prompt), checks the device id, the expiry (TTL_S) and that the nonce is new.
"""

import base64
import json
import os
import pathlib
import secrets
import threading
import time

TTL_S = 60
_lock = threading.Lock()
_key = None
_folder = None


def init(folder):
    global _folder
    _folder = pathlib.Path(folder)


def key():
    """The hub's ticket key: made once, kept in the ADP state folder (only the hub's user can read it)."""
    global _key
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    with _lock:
        if _key is None:
            path = (_folder or pathlib.Path(".")) / "ticket.key"
            if path.exists():
                _key = Ed25519PrivateKey.from_private_bytes(path.read_bytes())
            else:
                _key = Ed25519PrivateKey.generate()
                path.parent.mkdir(parents=True, exist_ok=True)
                tmp = path.with_suffix(".tmp")
                tmp.write_bytes(_key.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw,
                                                   serialization.NoEncryption()))
                os.chmod(tmp, 0o600)
                tmp.replace(path)
        return _key


def public_b64():
    from cryptography.hazmat.primitives import serialization
    return base64.b64encode(key().public_key().public_bytes(serialization.Encoding.Raw,
                                                            serialization.PublicFormat.Raw)).decode()


def new_nonce():
    return secrets.token_hex(16)


def issue(device_id, action, nonce=None, **fields):
    body = {"v": 1, "action": action, "device": device_id, "exp": int(time.time()) + TTL_S,
            "nonce": nonce or new_nonce(), **fields}
    raw = json.dumps(body, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return {"ticket": base64.b64encode(raw).decode(), "sig": base64.b64encode(key().sign(raw)).decode()}


def seal_for(helper_key_b64, value, device_id, nonce):
    """A secret sealed to the helper's own P-256 key, bound to this device and this ticket's nonce."""
    import adp
    sealed = adp.crypto.seal(base64.b64decode(helper_key_b64), value, device_id, nonce)
    return base64.b64encode(sealed).decode()
