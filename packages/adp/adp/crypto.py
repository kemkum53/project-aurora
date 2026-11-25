"""Keys, certificates, the pairing code and signatures (ADP v1 §3, §5, §8).

Everything is ECDSA P-256 with SHA-256: every TLS stack has it, mbedTLS on the ESP32 included.
Byte strings that are signed or hashed are framed: each part is prefixed with its length (4 bytes, big
endian), so ("ab", "c") and ("a", "bc") never give the same bytes.
"""

import datetime
import hashlib
import ipaddress
import secrets

from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

CURVE = ec.SECP256R1()
DEVICE_DAYS = 365
RENEW_AFTER_DAYS = 240
CA_DAYS = 20 * 365
SERVER_DAYS = 2 * 365


class CryptoError(Exception):
    """A key, certificate or signature that is not what it should be."""


def _now():
    return datetime.datetime.now(datetime.timezone.utc)


def frame(*parts):
    """The bytes that are signed or hashed: every part length-prefixed (str as UTF-8, int as 8 bytes)."""
    out = bytearray()
    for p in parts:
        if isinstance(p, str):
            p = p.encode("utf-8")
        elif isinstance(p, bool):
            raise TypeError("cannot frame a bool")
        elif isinstance(p, int):
            p = p.to_bytes(8, "big", signed=True)
        elif not isinstance(p, (bytes, bytearray)):
            raise TypeError(f"cannot frame {type(p).__name__}")
        out += len(p).to_bytes(4, "big") + bytes(p)
    return bytes(out)


# keys -------------------------------------------------------------------------------------------

def new_key():
    return ec.generate_private_key(CURVE)


def key_to_pem(key):
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                             serialization.NoEncryption())


def key_from_pem(data):
    key = serialization.load_pem_private_key(data, password=None)
    if not isinstance(key, ec.EllipticCurvePrivateKey) or key.curve.name != CURVE.name:
        raise CryptoError("not a P-256 key")
    return key


def public_der(key):
    """SubjectPublicKeyInfo DER of a private key, a public key or a certificate."""
    if isinstance(key, x509.Certificate):
        key = key.public_key()
    if isinstance(key, ec.EllipticCurvePrivateKey):
        key = key.public_key()
    return key.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)


def public_from_der(data):
    try:
        key = serialization.load_der_public_key(bytes(data))
    except ValueError as e:
        raise CryptoError(f"bad public key: {e}") from None
    if not isinstance(key, ec.EllipticCurvePublicKey) or key.curve.name != CURVE.name:
        raise CryptoError("not a P-256 public key")
    return key


def sign(key, *parts):
    return key.sign(frame(*parts), ec.ECDSA(hashes.SHA256()))


def verify(public, signature, *parts):
    """True when signature is public's signature of parts. public: key, DER or certificate."""
    try:
        if isinstance(public, (bytes, bytearray)):
            public = public_from_der(public)
        elif isinstance(public, x509.Certificate):
            public = public.public_key()
        public.verify(bytes(signature), frame(*parts), ec.ECDSA(hashes.SHA256()))
        return True
    except (InvalidSignature, ValueError, TypeError, CryptoError):
        return False


# certificates -----------------------------------------------------------------------------------

def cert_to_pem(cert):
    return cert.public_bytes(serialization.Encoding.PEM)


def cert_from_pem(data):
    return x509.load_pem_x509_certificate(data)


def cert_der(cert):
    return cert.public_bytes(serialization.Encoding.DER)


def cert_from_der(data):
    try:
        return x509.load_der_x509_certificate(bytes(data))
    except ValueError as e:
        raise CryptoError(f"bad certificate: {e}") from None


def fingerprint(cert):
    """SHA-256 of the certificate's DER, hex."""
    return hashlib.sha256(cert_der(cert)).hexdigest()


def _usage(sign_certs):
    return x509.KeyUsage(digital_signature=True, key_cert_sign=sign_certs, crl_sign=sign_certs,
                         content_commitment=False, key_encipherment=False, data_encipherment=False,
                         key_agreement=False, encipher_only=False, decipher_only=False)


def new_ca(name="Aurora ADP"):
    """The hub's device authority: (key, self-signed certificate)."""
    key = new_key()
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    now = _now()
    cert = (x509.CertificateBuilder()
            .subject_name(subject).issuer_name(subject)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(minutes=5))
            .not_valid_after(now + datetime.timedelta(days=CA_DAYS))
            .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
            .add_extension(_usage(True), critical=True)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
            .sign(key, hashes.SHA256()))
    return key, cert


def _leaf(ca_key, ca_cert, public, subject_cn, sans, usage, days):
    now = _now()
    return (x509.CertificateBuilder()
            .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, subject_cn)]))
            .issuer_name(ca_cert.subject)
            .public_key(public)
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(minutes=5))
            .not_valid_after(now + datetime.timedelta(days=days))
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(_usage(False), critical=True)
            .add_extension(x509.ExtendedKeyUsage([usage]), critical=False)
            .add_extension(x509.SubjectAlternativeName(sans), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_cert.public_key()),
                           critical=False)
            .sign(ca_key, hashes.SHA256()))


def issue_device(ca_key, ca_cert, device_public, device_id, kind, days=DEVICE_DAYS):
    """A device certificate: CN and SAN URI adp:device/<id>, its kind as SAN URI adp:kind/<kind>."""
    if isinstance(device_public, (bytes, bytearray)):
        device_public = public_from_der(device_public)
    elif isinstance(device_public, ec.EllipticCurvePrivateKey):
        device_public = device_public.public_key()
    sans = [x509.UniformResourceIdentifier(f"adp:device/{device_id}"),
            x509.UniformResourceIdentifier(f"adp:kind/{kind}")]
    return _leaf(ca_key, ca_cert, device_public, device_id, sans, ExtendedKeyUsageOID.CLIENT_AUTH, days)


def issue_server(ca_key, ca_cert, server_key, names=("aurora.local",), days=SERVER_DAYS):
    """The hub's ADP server certificate. Devices check it against the pinned CA, not the name; the names
    are there for tools such as openssl."""
    sans = []
    for n in names:
        try:
            sans.append(x509.IPAddress(ipaddress.ip_address(n)))
        except ValueError:
            sans.append(x509.DNSName(n))
    return _leaf(ca_key, ca_cert, server_key.public_key(), "aurora-hub", sans, ExtendedKeyUsageOID.SERVER_AUTH,
                 days)


def _uris(cert):
    try:
        san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    except x509.ExtensionNotFound:
        return []
    return san.get_values_for_type(x509.UniformResourceIdentifier)


def device_id_of(cert):
    return next((u.split("/", 1)[1] for u in _uris(cert) if u.startswith("adp:device/")), None)


def kind_of(cert):
    return next((u.split("/", 1)[1] for u in _uris(cert) if u.startswith("adp:kind/")), None)


def check_issued(cert, ca_cert, at=None):
    """Raise CryptoError unless cert was signed by ca_cert and is valid now (or at `at`)."""
    at = at or _now()
    try:
        cert.verify_directly_issued_by(ca_cert)
    except (ValueError, TypeError, InvalidSignature) as e:
        raise CryptoError(f"not issued by this authority: {e}") from None
    if not (cert.not_valid_before_utc <= at <= cert.not_valid_after_utc):
        raise CryptoError("certificate not valid at this time")


def needs_renewal(cert, at=None):
    """True after RENEW_AFTER_DAYS of the certificate's life (§8.5)."""
    at = at or _now()
    return at >= cert.not_valid_before_utc + datetime.timedelta(days=RENEW_AFTER_DAYS)


# the pairing code -------------------------------------------------------------------------------

def nonce():
    return secrets.token_bytes(16)


def pairing_code(hub_ca_der, device_public_der, nonce_device, nonce_hub):
    """Six digits both screens show (§5): they match only if neither side's key was swapped on the way."""
    digest = hashlib.sha256(frame("adp-v1-sas", hub_ca_der, device_public_der, nonce_device, nonce_hub)).digest()
    return f"{int.from_bytes(digest, 'big') % 1_000_000:06d}"


# sealed secrets (Level 2, adp-v1-level2.md §4) --------------------------------------------------

def seal(public, plaintext, *context):
    """Encrypt to a P-256 public key (key, DER or certificate): ephemeral ECDH, HKDF-SHA256, AES-256-GCM.
    context (framed) is bound as associated data, e.g. the device id and the message id."""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF
    if isinstance(public, (bytes, bytearray)):
        public = public_from_der(public)
    elif isinstance(public, x509.Certificate):
        public = public.public_key()
    eph = ec.generate_private_key(CURVE)
    eph_pub = eph.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    shared = eph.exchange(ec.ECDH(), public)
    key = HKDF(hashes.SHA256(), 32, salt=eph_pub, info=b"adp-v1-seal").derive(shared)
    iv = secrets.token_bytes(12)
    data = plaintext.encode() if isinstance(plaintext, str) else bytes(plaintext)
    return eph_pub + iv + AESGCM(key).encrypt(iv, data, frame("adp-v1-seal", *context))


def unseal(private, sealed, *context):
    """The plaintext bytes of seal(); CryptoError when it was not sealed to this key with this context."""
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF
    sealed = bytes(sealed)
    if len(sealed) < 65 + 12 + 16:
        raise CryptoError("sealed data too short")
    eph_pub, iv, body = sealed[:65], sealed[65:77], sealed[77:]
    try:
        eph = ec.EllipticCurvePublicKey.from_encoded_point(CURVE, eph_pub)
        key = HKDF(hashes.SHA256(), 32, salt=eph_pub, info=b"adp-v1-seal").derive(private.exchange(ec.ECDH(), eph))
        return AESGCM(key).decrypt(iv, body, frame("adp-v1-seal", *context))
    except (InvalidTag, ValueError) as e:
        raise CryptoError("cannot unseal") from e
