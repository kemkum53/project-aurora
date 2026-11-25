"""The files a new hub needs before its first start, made in Python so every installer uses the same code
(install.sh, the Windows setup, generate_config.sh for Docker):

    tls/vault.key     the key of the secret vault (Fernet), made once
    tls/ca.crt, ca.key, server.crt, server.key
                      a home CA and the hub's HTTPS certificate for its address on the home network (the
                      phone's microphone needs HTTPS); a phone trusts the CA once (/aurora-ca.crt)

    python firstrun.py                       # the vault key only
    python firstrun.py --https 192.168.1.20  # and the certificate for that address

Existing files are kept: running it again changes nothing.
"""

import argparse
import base64
import datetime
import ipaddress
import os
import pathlib
import sys

import paths


def _private(p, data):
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_bytes(data)
    if os.name != "nt":
        os.chmod(tmp, 0o600)
    tmp.replace(p)


def vault_key(tls=None):
    """tls/vault.key, made once. -> its path."""
    p = pathlib.Path(tls or paths.TLS) / "vault.key"
    if not p.exists():
        _private(p, base64.urlsafe_b64encode(os.urandom(32)) + b"\n")
    return p


def certificate(address, tls=None, days=825):
    """A home CA (made once) and a server certificate for `address` (an IP or a host name). Kept when it
    exists. -> the server certificate's path."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    tls = pathlib.Path(tls or paths.TLS)
    crt = tls / "server.crt"
    if crt.exists():
        return crt
    pem = serialization.Encoding.PEM
    key_pem = lambda k: k.private_bytes(pem, serialization.PrivateFormat.TraditionalOpenSSL,  # noqa: E731
                                        serialization.NoEncryption())
    now = datetime.datetime.now(datetime.timezone.utc)
    if (tls / "ca.crt").exists() and (tls / "ca.key").exists():
        ca_key = serialization.load_pem_private_key((tls / "ca.key").read_bytes(), None)
        ca = x509.load_pem_x509_certificate((tls / "ca.crt").read_bytes())
    else:
        ca_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Aurora home CA")])
        ca = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(ca_key.public_key())
              .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(minutes=5))
              .not_valid_after(now + datetime.timedelta(days=3650))
              .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
              .add_extension(x509.KeyUsage(digital_signature=True, key_cert_sign=True, crl_sign=True,
                                           content_commitment=False, key_encipherment=False, data_encipherment=False,
                                           key_agreement=False, encipher_only=False, decipher_only=False),
                             critical=True)
              .sign(ca_key, hashes.SHA256()))
        _private(tls / "ca.key", key_pem(ca_key))
        (tls / "ca.crt").write_bytes(ca.public_bytes(pem))
    try:
        alt = x509.IPAddress(ipaddress.ip_address(address))
    except ValueError:
        alt = x509.DNSName(address)
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    cert = (x509.CertificateBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, address)]))
            .issuer_name(ca.subject).public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(minutes=5)).not_valid_after(now + datetime.timedelta(days=days))
            .add_extension(x509.SubjectAlternativeName([alt]), critical=False)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .sign(ca_key, hashes.SHA256()))
    _private(tls / "server.key", key_pem(key))
    crt.write_bytes(cert.public_bytes(pem))
    return crt


def main(argv=None):
    a = argparse.ArgumentParser(description="Make the files a new Aurora hub needs (kept when they exist).")
    a.add_argument("--https", metavar="ADDRESS", help="also an HTTPS certificate for this address (IP or name)")
    a.add_argument("--tls", help=f"the folder (default {paths.TLS})")
    args = a.parse_args(argv)
    print("vault key:", vault_key(args.tls))
    if args.https:
        print("certificate:", certificate(args.https, args.tls))
    return 0


if __name__ == "__main__":
    sys.exit(main())
