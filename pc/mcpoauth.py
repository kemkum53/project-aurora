"""Signing in to a remote MCP server by OAuth (MCP authorization, 2025-06-18), for mcpremote.

1. The server answers 401 with  WWW-Authenticate: Bearer resource_metadata="…"  (or the metadata is at
   /.well-known/oauth-protected-resource): that names its authorization server (RFC 9728).
2. The authorization server's metadata (RFC 8414, or OpenID's) gives its endpoints. A server without any metadata
   (the 2025-03-26 spec) has /authorize, /token and /register at the MCP server's own origin.
3. Aurora registers itself as a client (dynamic client registration, RFC 7591): a public client whose redirect is
   this PC's own page, http://127.0.0.1:<port>/oauth/callback.
4. The browser opens the sign-in page (PKCE S256, state, resource = the MCP server, RFC 8707); the callback trades
   the code for tokens.
5. The tokens (and the client, and the endpoints) are one JSON record in Aurora's vault, <plugin>_oauth; an access
   token that expired or was refused is refreshed with the refresh token, and the new record goes back to the vault.

A server that does not allow registration (it wants a client set up by hand) gets an error saying so.
"""

import base64
import hashlib
import json
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

PENDING = {}            # state -> what the callback needs; one sign-in at a time per plugin
PENDING_S = 600
_lock = threading.Lock()
CLIENT_NAME = "Aurora PC"
UA = {"User-Agent": "aurora-pc/1.0 (MCP client)"}     # not Python's default: Cloudflare refuses it (error 1010)


class OAuthError(RuntimeError):
    pass


LOCAL = ("127.0.0.1", "localhost", "::1")


def safe_url(url):
    """https, or http to this PC (a local server). Endpoints come from the server's own metadata, and the sign-in
    page is opened by the system (os.startfile on Windows): a file:, javascript: or other address would run there."""
    u = urllib.parse.urlsplit(str(url or "").strip())
    if not u.hostname:
        return False
    return u.scheme == "https" or (u.scheme == "http" and u.hostname.lower() in LOCAL)


def check_url(url, what):
    if not safe_url(url):
        raise OAuthError(f"the server's {what} is not an https:// address: {str(url)[:120]!r}; refused")
    return url


def _get_json(url, timeout=15):
    if not safe_url(url):
        return None
    req = urllib.request.Request(url, headers={**UA, "Accept": "application/json", "MCP-Protocol-Version": "2025-06-18"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read())
    except (urllib.error.URLError, ValueError, OSError):
        return None


def _post_form(url, fields, timeout=20):
    check_url(url, "token endpoint")
    req = urllib.request.Request(url, urllib.parse.urlencode(fields).encode(),
                                 {**UA, "Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
                                 method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        try:
            d = json.loads(e.read())
            why = d.get("error_description") or d.get("error") or ""
        except ValueError:
            why = ""
        raise OAuthError(f"HTTP {e.code} {why}".strip()) from None
    except (urllib.error.URLError, OSError) as e:
        raise OAuthError(f"could not be reached: {e}") from None


def www_params(header):
    """The parameters of a WWW-Authenticate: Bearer … header."""
    out = {}
    for part in urllib.request.parse_http_list((header or "").split(" ", 1)[-1]):
        if "=" in part:
            k, v = part.split("=", 1)
            out[k.strip().lower()] = v.strip().strip('"')
    return out


def _wellknown(base, name):
    """RFC 8414 / 9728: https://host/path -> https://host/.well-known/<name>/path (then the root one)."""
    u = urllib.parse.urlsplit(base)
    path = u.path.rstrip("/")
    root = f"{u.scheme}://{u.netloc}/.well-known/{name}"
    return [root + path, root] if path else [root]


def resource_of(url):
    u = urllib.parse.urlsplit(url)
    return urllib.parse.urlunsplit((u.scheme, u.netloc.lower(), u.path, u.query, ""))


def discover(url, www=""):
    """Where to sign in for this MCP server: {"authorization_endpoint", "token_endpoint", "registration_endpoint",
    "scopes", "resource"}. None if it names no authorization at all."""
    params = www_params(www)
    prm = None
    if params.get("resource_metadata"):
        prm = _get_json(params["resource_metadata"])
    if prm is None:
        for cand in _wellknown(url, "oauth-protected-resource"):
            prm = _get_json(cand)
            if prm:
                break
    scopes = params.get("scope") or " ".join((prm or {}).get("scopes_supported") or [])
    o = urllib.parse.urlsplit(url)
    issuer = ((prm or {}).get("authorization_servers") or [f"{o.scheme}://{o.netloc}"])[0]
    # OpenID also puts it after the path: https://host/path/.well-known/openid-configuration
    cands = (_wellknown(issuer, "oauth-authorization-server") + _wellknown(issuer, "openid-configuration")
             + [issuer.rstrip("/") + "/.well-known/openid-configuration"])
    meta = None
    for cand in dict.fromkeys(cands):
        meta = _get_json(cand)
        if isinstance(meta, dict) and meta.get("authorization_endpoint") and meta.get("token_endpoint"):
            break
        meta = None
    if meta is None:
        if prm is None and not www.lower().startswith("bearer"):
            return None
        root = f"{urllib.parse.urlsplit(issuer).scheme}://{urllib.parse.urlsplit(issuer).netloc}"
        meta = {"authorization_endpoint": root + "/authorize", "token_endpoint": root + "/token",
                "registration_endpoint": root + "/register"}
    if "S256" not in (meta.get("code_challenge_methods_supported") or ["S256"]):
        raise OAuthError("the server does not support PKCE (S256)")
    check_url(meta["authorization_endpoint"], "sign-in page (authorization_endpoint)")
    check_url(meta["token_endpoint"], "token endpoint")
    if meta.get("registration_endpoint"):
        check_url(meta["registration_endpoint"], "registration endpoint")
    return {"authorization_endpoint": meta["authorization_endpoint"], "token_endpoint": meta["token_endpoint"],
            "registration_endpoint": meta.get("registration_endpoint"), "scopes": scopes,
            "resource": resource_of((prm or {}).get("resource") or url)}


def register(meta, redirect):
    if not meta.get("registration_endpoint"):
        raise OAuthError("this server does not allow automatic client registration; a client set up by hand is needed")
    check_url(meta["registration_endpoint"], "registration endpoint")
    body = json.dumps({"client_name": CLIENT_NAME, "redirect_uris": [redirect],
                       "grant_types": ["authorization_code", "refresh_token"], "response_types": ["code"],
                       "token_endpoint_auth_method": "none"}).encode()
    req = urllib.request.Request(meta["registration_endpoint"], body,
                                 {**UA, "Content-Type": "application/json", "Accept": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            d = json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise OAuthError(f"client registration refused (HTTP {e.code})") from None
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise OAuthError(f"client registration failed: {e}") from None
    if not d.get("client_id"):
        raise OAuthError("client registration gave no client_id")
    return {k: d[k] for k in ("client_id", "client_secret") if d.get(k)}


def begin(pid, url, www, redirect, old=None):
    """The sign-in page's address for a plugin. old: its earlier record (its client is used again)."""
    meta = discover(url, www)
    if meta is None:
        raise OAuthError("the server gives no sign-in information (OAuth)")
    client = (old or {}).get("client") if (old or {}).get("redirect") == redirect else None
    client = client or register(meta, redirect)
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    state = secrets.token_urlsafe(24)
    q = {"response_type": "code", "client_id": client["client_id"], "redirect_uri": redirect,
         "code_challenge": challenge, "code_challenge_method": "S256", "state": state, "resource": meta["resource"]}
    if meta["scopes"]:
        q["scope"] = meta["scopes"]
    with _lock:
        now = time.time()
        for s, p in list(PENDING.items()):
            if p["pid"] == pid or now - p["at"] > PENDING_S:
                PENDING.pop(s)
        PENDING[state] = {"pid": pid, "verifier": verifier, "meta": meta, "client": client, "redirect": redirect,
                          "at": now}
    check_url(meta["authorization_endpoint"], "sign-in page (authorization_endpoint)")
    sep = "&" if "?" in meta["authorization_endpoint"] else "?"
    return meta["authorization_endpoint"] + sep + urllib.parse.urlencode(q)


def _record(tokens, meta, client, redirect, old=None):
    if not tokens.get("access_token"):
        raise OAuthError("the server gave no access token")
    rec = {"access_token": tokens["access_token"],
           "refresh_token": tokens.get("refresh_token") or (old or {}).get("refresh_token"),
           "expires_at": time.time() + float(tokens["expires_in"]) - 30 if tokens.get("expires_in") else None,
           "meta": meta, "client": client, "redirect": redirect}
    return rec


def finish(state, code):
    """The callback: (plugin id, record for the vault)."""
    with _lock:
        p = PENDING.pop(state, None)
    if p is None or time.time() - p["at"] > PENDING_S:
        raise OAuthError("this sign-in request was not recognised or has expired; try again")
    fields = {"grant_type": "authorization_code", "code": code, "redirect_uri": p["redirect"],
              "client_id": p["client"]["client_id"], "code_verifier": p["verifier"],
              "resource": p["meta"]["resource"]}
    if p["client"].get("client_secret"):
        fields["client_secret"] = p["client"]["client_secret"]
    return p["pid"], _record(_post_form(p["meta"]["token_endpoint"], fields), p["meta"], p["client"], p["redirect"])


def refresh(rec):
    """A new record from the refresh token; OAuthError if it cannot (the user signs in again)."""
    if not rec.get("refresh_token"):
        raise OAuthError("the session has expired; sign in again")
    fields = {"grant_type": "refresh_token", "refresh_token": rec["refresh_token"],
              "client_id": rec["client"]["client_id"], "resource": rec["meta"]["resource"]}
    if rec["client"].get("client_secret"):
        fields["client_secret"] = rec["client"]["client_secret"]
    try:
        tokens = _post_form(rec["meta"]["token_endpoint"], fields)
    except OAuthError as e:
        raise OAuthError(f"the session could not be refreshed ({e}); sign in again") from None
    return _record(tokens, rec["meta"], rec["client"], rec["redirect"], rec)


def expired(rec):
    return bool(rec.get("expires_at")) and time.time() >= rec["expires_at"]
