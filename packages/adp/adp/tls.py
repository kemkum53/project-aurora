"""TLS settings for both sides (ADP v1 §4). TLS 1.3 only; certificates checked against the pinned authority,
not against names, so the hub can move between addresses (LAN, Tailscale)."""

import os
import secrets
import ssl
import tempfile

from cryptography.hazmat.primitives import serialization

from . import crypto


def _load_chain(ctx, cert, key):
    """Python's ssl only loads a key from a file. The file holds the key encrypted with a one-time password
    that never leaves memory, and is deleted at once."""
    password = secrets.token_bytes(32)
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                            serialization.BestAvailableEncryption(password))
    paths = []
    try:
        for data in (crypto.cert_to_pem(cert), pem):
            fd, path = tempfile.mkstemp(prefix="adp-", suffix=".pem")
            paths.append(path)
            with os.fdopen(fd, "wb") as f:
                f.write(data)
        ctx.load_cert_chain(paths[0], paths[1], password=password)
    finally:
        for p in paths:
            try:
                os.unlink(p)
            except OSError:
                pass


def _base(side):
    ctx = ssl.SSLContext(side)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    return ctx


TLS12_CIPHERS = "ECDHE-ECDSA-AES128-GCM-SHA256:ECDHE-ECDSA-AES256-GCM-SHA384:ECDHE-ECDSA-CHACHA20-POLY1305"


def server_context(ca_cert, server_key, server_cert):
    """The hub: its own certificate; a client certificate is asked for and checked when shown (pairing
    connections have none yet; the channel refuses them). TLS 1.3, and TLS 1.2 with ECDHE and an AEAD cipher
    only: the ESP32's Arduino core ships mbedTLS without TLS 1.3 (§4)."""
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.set_ciphers(TLS12_CIPHERS)
    _load_chain(ctx, server_cert, server_key)
    ctx.verify_mode = ssl.CERT_OPTIONAL
    ctx.load_verify_locations(cadata=crypto.cert_to_pem(ca_cert).decode())
    return ctx


def pairing_context():
    """A device before pairing: it does not know the hub's authority yet. The certificate the hub shows is
    checked afterwards (DevicePairing.accept) and the code covers it."""
    ctx = _base(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


def channel_context(identity):
    """A paired device: the hub must show a certificate from the pinned authority; the device shows its own."""
    ctx = _base(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_REQUIRED
    ctx.load_verify_locations(cadata=crypto.cert_to_pem(identity.hub_ca).decode())
    _load_chain(ctx, identity.cert, identity.key)
    return ctx


def peer_cert(connection):
    """The DER certificate the other side showed, or None."""
    obj = connection.transport.get_extra_info("ssl_object")
    return obj.getpeercert(binary_form=True) if obj else None
