"""The local broker's client (docs/adp-v1-level2.md §2).

Only the agent holds Aurora PC's ADP channel. The other processes on this PC reach the hub through it:
- the plugins
- mcp_privacy.py
- secret.py
- the elevated helper

They ask through http://127.0.0.1:<port>/local/v1/<op> with the key the agent writes to local.key at every
start. No process on this PC holds a credential the hub accepts. Inside the agent process the calls go
straight to the channel (DIRECT).

    import broker
    broker.call("redact", {"text": "...", "window": "..."})   # -> {"text", "private", "zone_seen"}
    broker.secret("wifi", purpose="type")                     # -> the value, or raises BrokerError
"""

import json
import urllib.error
import urllib.request

from common import aurora_home

KEY_FILE = "local.key"
DIRECT = None          # set by the agent: fn(op, body, timeout) -> dict


class BrokerError(Exception):
    pass


def _port():
    try:
        return int(json.loads((aurora_home() / "config.json").read_text(encoding="utf-8")).get("port") or 8790)
    except (OSError, ValueError):
        return 8790


def key():
    try:
        return (aurora_home() / KEY_FILE).read_text().strip()
    except OSError:
        return ""


def url(path=""):
    return f"http://127.0.0.1:{_port()}/local/v1/{path}"


def call(op, body=None, timeout=30):
    """One request to the hub through the agent: redact, vault_names, secret. Raises BrokerError."""
    if DIRECT is not None:
        return DIRECT(op, body or {}, timeout)
    req = urllib.request.Request(url(op), data=json.dumps(body or {}).encode(),
                                 headers={"Authorization": f"Bearer {key()}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            out = json.load(r)
    except urllib.error.HTTPError as e:
        try:
            out = json.load(e)
        except ValueError:
            out = {"error": f"HTTP {e.code}"}
    except OSError as e:
        raise BrokerError(f"Aurora PC is not running ({type(e).__name__})") from None
    if out.get("error"):
        raise BrokerError(out["error"])
    return out


def front_title():
    """The focused window's title, so the user knows where a secret would be typed ("" where the desktop does not
    tell)."""
    try:
        import system
        return system.front_title()
    except (AttributeError, OSError):
        return ""


def secret(name, purpose="type", window="", task=""):
    """A vault secret to type now. The hub decides by the secret's own setting (allow, ask the user, never)."""
    name = str(name).replace("«secret:", "").strip("» ")
    return call("secret", {"name": name, "purpose": purpose, "window": window[:120], "task": task}, 60)["value"]
