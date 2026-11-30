"""The hub's one web port: HTTPS and plain HTTP on the same port when it has a certificate (no network outside
this machine). Run: python tools/test_web_port.py"""
import datetime
import http.client
import ipaddress
import json
import os
import pathlib
import socket
import ssl
import sys
import tempfile
import threading
import time

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

tls = pathlib.Path(tempfile.mkdtemp())
key = ec.generate_private_key(ec.SECP256R1())
name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "127.0.0.1")])
now = datetime.datetime.now(datetime.timezone.utc)
cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
        .serial_number(1).not_valid_before(now).not_valid_after(now + datetime.timedelta(days=1))
        .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]), False)
        .sign(key, hashes.SHA256()))
(tls / "server.crt").write_bytes(cert.public_bytes(serialization.Encoding.PEM))
(tls / "ca.crt").write_bytes(cert.public_bytes(serialization.Encoding.PEM))
(tls / "server.key").write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                                   serialization.NoEncryption()))
with socket.socket() as s:
    s.bind(("127.0.0.1", 0))
    PORT = s.getsockname()[1]
os.environ.update(TLS_DIR=str(tls), HTTPS_PORT=str(PORT))
os.environ.pop("HTTP_PORT", None)
state = tempfile.mkdtemp()
os.environ.setdefault("STATE_DIR", state)
os.environ.setdefault("AURORA_STATE", state)

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "hub" / "app"))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import web  # noqa: E402

failed = 0


def check(name, got, want):
    global failed
    ok = got == want
    failed += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {name}: {got!r}" + ("" if ok else f" (want {want!r})"))


web.Server.REQUEST_S = 1           # short here: a client that stops sending is let go of quickly
threading.Thread(target=web.serve, args=(0,), daemon=True).start()
for _ in range(50):
    try:
        socket.create_connection(("127.0.0.1", PORT), 0.2).close()
        break
    except OSError:
        time.sleep(0.1)


def get(path, https, accept="*/*", host=None, method="GET", body=None, headers=None):
    if https:
        c = http.client.HTTPSConnection("127.0.0.1", PORT, timeout=5, context=ssl._create_unverified_context())
    else:
        c = http.client.HTTPConnection("127.0.0.1", PORT, timeout=5)
    c.request(method, path, body, headers={"Accept": accept, **({"Host": host} if host else {}), **(headers or {})})
    r = c.getresponse()
    body = r.read()
    c.close()
    return r.status, r.getheader("Location"), body


st, _, body = get("/hello", True)
check("HTTPS on the one port: /hello", (st, json.loads(body).get("app")), (200, "aurora-hub"))
st, _, body = get("/hello", False)
check("plain HTTP on the same port: /hello (a PC looking for the hub)", (st, json.loads(body).get("app")),
      (200, "aurora-hub"))
st, _, body = get("/aurora-ca.crt", False, "text/html")
check("the CA certificate over plain HTTP (before the phone trusts it)", (st, body.startswith(b"-----BEGIN")),
      (200, True))
st, loc, _ = get("/aurora", False, "text/html,application/xhtml+xml", host=f"192.168.1.4:{PORT}")
check("a browser asking for a page over plain HTTP is sent to HTTPS", (st, loc),
      (302, f"https://192.168.1.4:{PORT}/aurora"))
st, loc, _ = get("/setup", False, "text/html,application/xhtml+xml")
check("this computer's own browser at 127.0.0.1 stays on HTTP (a secure context, no certificate warning)",
      (st, loc), (200, None))
st, loc, _ = get("/setup", True, "text/html")
check("the same page over HTTPS is served", (st, loc), (200, None))
st, loc, _ = get("/aurora", True, "text/html")
check("before setup the home screen sends to the wizard", (st, loc), (302, "/setup"))
st, _, _ = get("/api/hub/live", False, "application/json")
check("an API call over plain HTTP is not redirected", st != 301, True)

# a client that connects and says nothing does not hold up the others
idle = socket.create_connection(("127.0.0.1", PORT), 2)
t0 = time.monotonic()
st, _, _ = get("/hello", False)
check("a silent connection does not block the next request", (st, time.monotonic() - t0 < 2), (200, True))
idle.close()

# DNS rebinding: a web page's own name pointed at the hub is refused; the hub's IP and own names are not
check("host names", [web.host_allowed(h) for h in ("192.168.1.4:8443", "[fe80::1]:8443", "localhost:8443", "",
                                                   socket.gethostname() + ":8443", socket.gethostname() + ".local",
                                                   "evil.example.com", "evil.example.com:8443", "127.0.0.1.nip.io")],
      [True] * 6 + [False] * 3)
web.config.VALUES["allowed_hosts"] = "aurora.home, hub.lan"
check("allowed_hosts", (web.host_allowed("hub.lan:8443"), web.host_allowed("AURORA.HOME")), (True, True))
web.config.VALUES.pop("allowed_hosts")
st, _, _ = get("/aurora", True, "text/html", host=f"evil.example.com:{PORT}")
check("a page asked for by another name is refused", st, 421)
st, _, _ = get("/api/hub/live", False, host="evil.example.com", method="POST", body=b"{}")
check("an API call by another name is refused", st, 421)
st, _, _ = get("/hello", False, host="evil.example.com")
check("/hello answers any name (a PC looking for the hub)", st, 200)
st, _, _ = get("/setup", True, "text/html", host=f"localhost:{PORT}")
check("localhost is the hub's own", st, 200)

# a JSON body over its cap is not read
setup = {"X-Setup-Code": web.setup_code()}
st, _, _ = get("/api/setup/llm_test", False, method="POST", body=b"x",
               headers={"Content-Length": str(web.BODY_MAX + 1), **setup})
check("a body over 1 MB: 413", st, 413)
st, _, _ = get("/api/setup/llm_test", False, method="POST", body=b"x", headers={"Content-Length": "-5", **setup})
check("a negative Content-Length: 413", st, 413)

# a client that starts a request and stops is let go of
half = socket.create_connection(("127.0.0.1", PORT), 5)
half.sendall(b"GET /hello HTTP/1.1\r\n")
t0 = time.monotonic()
try:
    closed = half.recv(100) == b""
except OSError:
    closed = True
check("a half sent request is closed after the timeout", (closed, time.monotonic() - t0 < 4), (True, True))
half.close()
import main  # noqa: E402

os.environ["HUB_URL"] = "http://192.168.1.4:8090"
check("an older HUB_URL with :8090 points at the one port", main.hub_url(), f"http://192.168.1.4:{PORT}")
os.environ["HUB_URL"] = "http://aurora.home:9000"
check("a HUB_URL with another port is kept", main.hub_url(), "http://aurora.home:9000")
print("all passed" if not failed else f"{failed} failed")
sys.exit(1 if failed else 0)
