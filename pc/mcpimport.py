"""Any MCP server as an Aurora PC plugin, without writing one: paste what an MCP's README says, or pick one already
set up in another app on this PC (docs: PLUGINS.md, "MCP servers").

Understood:
- the common config:   {"mcpServers": {"name": {"command": "npx", "args": [...], "env": {...}}}}  (Claude Desktop,
  Cursor, Windsurf, Claude Code)
- VS Code's:           {"servers": {...}} or {"mcp": {"servers": {...}}}
- one server:          {"command": ..., "args": [...]} or {"name": {"command": ...}}
- a command line:      npx -y @modelcontextprotocol/server-filesystem C:\\Users\\me\\Desktop
- a remote server:     {"url": "https://…/mcp", "type": "http" | "sse", "headers": {...}} (+ Claude Code's
  "headersHelper", a command that prints the headers)

Keys (secret env values, every header value) never go into plugin.json: split_secrets() takes them out, the PC puts
them into Aurora's vault, and plugin.json keeps «secret:<name>» in their place, filled in when the server starts.
A key the README left as a placeholder (<YOUR_TOKEN>, "", ${input:…}) is "missing": the plugin asks for it.
Values are never returned to the page (only names).
"""

import json
import os
import pathlib
import re
import shlex

import lang

ID_RE = re.compile(r"^[a-z][a-z0-9]{1,30}$")
SECRET_NAME = re.compile(r"KEY|TOKEN|SECRET|PASS|PWD|AUTH|CREDENTIAL|COOKIE|BEARER", re.I)
PLACEHOLDER = re.compile(r"^\s*(|<[^>]*>|\$\{[^}]*\}|\[[^\]]*\]|.*your[_ -].*|.*_here|x{3,}|\.\.\.|changeme|\*+)\s*$",
                         re.I)
REF = re.compile(r"«secret:([\w.-]+)»")


def _home():
    return pathlib.Path.home()


def sources():
    """(app name, config file, how to read its servers) for the apps that keep MCP servers on this PC."""
    appdata = pathlib.Path(os.environ.get("APPDATA") or _home() / "AppData" / "Roaming")
    return [("Claude Desktop", appdata / "Claude" / "claude_desktop_config.json"),
            ("Cursor", _home() / ".cursor" / "mcp.json"),
            ("VS Code", appdata / "Code" / "User" / "mcp.json"),
            ("VS Code", appdata / "Code" / "User" / "settings.json"),
            ("Windsurf", _home() / ".codeium" / "windsurf" / "mcp_config.json"),
            ("Claude Code", _home() / ".claude.json")]


def slug(name, taken=()):
    """A plugin id from a server's name: lower-case letters and digits, not one already used."""
    base = re.sub(r"[^a-z0-9]", "", lang.L().fold(name))       # letters folded to ASCII, not dropped
    base = re.sub(r"^[0-9]+", "", base) or "mcp"
    base = base[:24] if len(base) > 1 else base + "mcp"
    out, n = base, 2
    while out in taken:
        out, n = f"{base}{n}", n + 1
    return out


def _servers(d):
    """The {name: spec} map inside any of the known shapes."""
    if not isinstance(d, dict):
        return {}
    for key in ("mcpServers", "servers"):
        if isinstance(d.get(key), dict) and all(isinstance(v, dict) for v in d[key].values()):
            return d[key]
    if isinstance(d.get("mcp"), dict) and isinstance(d["mcp"].get("servers"), dict):
        return d["mcp"]["servers"]
    if "command" in d or "url" in d or "serverUrl" in d:
        return {"mcp": d}
    if d and all(isinstance(v, dict) and ("command" in v or "url" in v or "serverUrl" in v) for v in d.values()):
        return d
    return {}


def _entry(name, spec, source=""):
    spec = spec if isinstance(spec, dict) else {}
    cmd, args = spec.get("command"), spec.get("args") or []
    if isinstance(cmd, str) and not args and " " in cmd.strip():
        parts = shlex.split(cmd, posix=False)
        cmd, args = parts[0], parts[1:]
    env = {str(k): str(v) for k, v in (spec.get("env") or {}).items()} if isinstance(spec.get("env"), dict) else {}
    url = spec.get("url") or spec.get("serverUrl")          # Windsurf calls it serverUrl
    headers = spec.get("headers") if isinstance(spec.get("headers"), dict) else {}
    kind = str(spec.get("type") or spec.get("transport") or "").lower()
    e = {"name": str(name)[:60], "command": cmd if isinstance(cmd, str) else None,
         "args": [str(a) for a in args] if isinstance(args, list) else [], "env": env,
         "url": url if isinstance(url, str) else None, "source": source,
         "headers": {str(k): str(v) for k, v in headers.items()},
         "headers_helper": spec.get("headersHelper") if isinstance(spec.get("headersHelper"), str) else None,
         # the old HTTP+SSE transport says so; "http", "streamable-http" or nothing is the current one
         "transport": "sse" if kind == "sse" or (not kind and str(url or "").rstrip("/").endswith("/sse")) else "http"}
    e["remote"] = bool(e["url"] and not e["command"])
    return e


def parse(text):
    """What the user pasted -> [entry]. Raises ValueError with a message for the user."""
    text = (text or "").strip()
    if not text:
        raise ValueError("Empty")
    if text[0] in "{[\"":
        try:
            d = json.loads(text)
        except ValueError:
            # A README snippet is often only the inside: "name": {...}
            try:
                d = json.loads("{" + text.rstrip(",") + "}")
            except ValueError as e:
                raise ValueError(f"The JSON could not be read: {e}") from None
        servers = _servers(d)
        if not servers:
            raise ValueError("No MCP server found in this JSON (expected mcpServers, servers or command)")
        return [_entry(n, s, "pasted") for n, s in servers.items()]
    parts = shlex.split(text, posix=False)
    name = next((p for p in reversed(parts) if p.startswith("@") or "server" in p or "mcp" in p.lower()), parts[0])
    name = re.sub(r"^@[^/]+/", "", name).replace("server-", "").replace("-mcp", "").replace("mcp-", "")
    return [_entry(name, {"command": parts[0], "args": parts[1:]}, "pasted")]


def found():
    """[entry] from the other apps' configs on this PC (Claude Code's per-project servers too), each server once."""
    out, seen = [], set()
    for app, path in sources():
        try:
            d = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        groups = [(app, d)]
        if app == "Claude Code" and isinstance(d.get("projects"), dict):
            groups += [(f"{app} · {pathlib.PureWindowsPath(k).name or k}", v) for k, v in d["projects"].items()
                       if isinstance(v, dict)]
        for label, g in groups:
            for n, s in _servers(g).items():
                e = _entry(n, s, label)
                if _key(e) not in seen:
                    seen.add(_key(e))
                    out.append(e)
    return out


def _key(e):
    return (e.get("command"), tuple(e.get("args") or ()), e.get("url"))


def same(entry, manifest):
    """Whether a plugin already runs this server (the same command and arguments, or the same address)."""
    srv = manifest.get("server") or {}
    return (srv.get("command"), tuple(srv.get("args") or ()), srv.get("url")) == _key(entry)


def public(entry):
    """For the page: everything but the key values."""
    return {**{k: v for k, v in entry.items() if k not in ("env", "headers", "headers_helper")},
            "env": sorted(entry.get("env") or {}), "headers": sorted(entry.get("headers") or {}),
            "headers_helper": bool(entry.get("headers_helper"))}


def secret_name(pid, key):
    """The vault name of a plugin's key: <plugin>_<key>, lower-case."""
    return re.sub(r"[^\w.-]+", "_", f"{pid}_{key}".lower())[:40]


def is_secret(key, value):
    """A key (API key, token, password) rather than a plain setting (a path, a URL, a switch)."""
    if SECRET_NAME.search(key):
        return True
    v = str(value)
    return (len(v) >= 24 and " " not in v and not re.match(r"^[a-z]+://|^[A-Za-z]:[\\/]|^/", v)
            and len(set(v)) >= 12)


def split_secrets(entry, pid):
    """entry -> (entry with «secret:…» in place of its keys, {vault name: value} to store, [missing key names]).
    Every header is a key; an env value is one when is_secret() says so or the README left a placeholder."""
    store, missing = {}, []
    out = {**entry, "env": dict(entry.get("env") or {}), "headers": dict(entry.get("headers") or {})}
    for where in ("env", "headers"):
        for k, v in out[where].items():
            if REF.search(v) or (where == "env" and not is_secret(k, v) and not PLACEHOLDER.match(v)):
                continue
            name = secret_name(pid, k)
            m = re.match(r"^(Bearer|Basic|Token)\s+(.*)$", v, re.I) if where == "headers" else None
            prefix, value = (m.group(1) + " ", m.group(2)) if m else ("", v)
            if PLACEHOLDER.match(value):
                missing.append(k)
            else:
                store[name] = value
            out[where][k] = f"{prefix}«secret:{name}»"
    return out, store, missing


# Servers that need more than their MCP says, matched on import: {"match": fn(entry), "offer": [tools to offer
# the assistant, for a server with dozens], "read_only": [tools that only read, for a server that sets no
# readOnlyHint, so every tool would ask first; adplink.mcp_risk], "description": a word for the assistant}.
# Empty in Aurora itself; a plugin that wraps such a server sets these in its own plugin.json instead.
KNOWN = []


def known(entry):
    """The KNOWN entry for an imported server, or {}."""
    return next((k for k in KNOWN if k["match"](entry)), {})


def manifest(entry, pid):
    m = {"id": pid, "name": entry["name"], "version": "1.0.0",
         "summary": f"MCP server ({entry.get('source') or 'added'})", "description": "",
         "expose": "skill", "capabilities": [], "imported": {"from": entry.get("source") or ""}}
    k = known(entry)
    for field in ("offer", "read_only", "description"):
        if k.get(field):
            m[field] = list(k[field]) if isinstance(k[field], list) else k[field]
    if entry.get("remote"):
        m["server"] = {"url": entry["url"], "transport": entry.get("transport") or "http"}
        if entry.get("headers"):
            m["server"]["headers"] = entry["headers"]
        if entry.get("headers_helper"):
            m["server"]["headers_helper"] = entry["headers_helper"]
    else:
        m["server"] = {"command": entry["command"], "args": entry.get("args") or []}
        if entry.get("env"):
            m["server"]["env"] = entry["env"]
    return m


def keys(m):
    """A plugin's keys from its manifest: [{"key", "where", "secret"}] (the vault names it uses)."""
    srv = m.get("server") or {}
    return [{"key": k, "where": where, "secret": REF.search(str(v)).group(1)}
            for where in ("env", "headers") for k, v in (srv.get(where) or {}).items() if REF.search(str(v))]
