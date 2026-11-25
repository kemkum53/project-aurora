"""What every MCP server offers, told for people: cards with feature groups the user can switch off
(the HUD's Capabilities page; the market will read the same description).

A feature is a group of a server's tools with a title, a few example uses and a switch: switched off, the
model does not get those tools. Where the description comes from, first found wins:

  1. the server's entry: "features" in a hub plugin's plugin.json, in mcp.json, or what the hub writes for
     a server it knows (Home Assistant);
  2. the server itself: the MCP resource aurora://features (Aurora PC for its plugins, the camera arm);
  3. nothing: one feature per server (or per PC plugin) listing its tools by their MCP titles.

    {"id": "move", "title": "Camera movement", "tools": ["turn", "preset"], "examples": ["Turn left, right"],
     "card": "windows", "card_title": "Windows", "icon": "camera", "available": true, "note": "",
     "domains": ["light"]}

"tools" are the server's own tool names. "card"/"card_title" split one server into several cards (a PC's
plugins). "domains": examples are the device names of these domains in the server's live context (Home
Assistant's exposed devices). Tools no feature names fall into one more feature, "Other".
"""
import json
import logging
import re
import time

import mcphost
import skills

log = logging.getLogger("features")

FEATURES_URI = "aurora://features"
MAP_TTL_S = 30
_map = {"at": 0.0, "keys": {}}


def _title(tool):
    return tool.get("title") or (tool.get("annotations") or {}).get("title") or tool["name"]


def _declared(h, server):
    cfg = h.config.get(server, {})
    if cfg.get("features"):
        return cfg["features"]
    if not h.available(server):
        return []
    try:
        return json.loads(h.resource(server, FEATURES_URI) or "null") or []
    except ValueError:
        return []


def _context_names(h, server, domains):
    """Device names of these domains in a Home Assistant style live context ("- names: X\\n  domain: light")."""
    out = []
    for block in re.split(r"\n(?=- names:)", h.context(server) or ""):
        name, domain = re.search(r"- names: ([^\n]+)", block), re.search(r"\n\s+domain: (\w+)", block)
        if name and domain and domain.group(1) in domains:
            out.append(name.group(1).split(",")[0].strip())
    return out


def _tools(h, server):
    try:
        return h.list_tools(server)
    except mcphost.MCPError:
        return []


def _server_cards(h, server, enabled, arm_name=None):
    """[card] for one server: {"id", "server", "title", "icon", "features": [...]}; every tool in one feature."""
    cfg = h.config.get(server, {})
    tools = {t["name"]: t for t in _tools(h, server)}
    title = cfg.get("title") or arm_name or server
    cards, used = {}, set()

    def card(cid, ctitle=None, icon=None):
        if cid not in cards:
            full = title if cid == server else f"{title} · {ctitle or cid}" if arm_name else (ctitle or cid)
            cards[cid] = {"id": f"{server}/{cid}", "server": server, "title": full,
                          "icon": icon or cfg.get("icon"), "features": []}
        return cards[cid]

    for f in _declared(h, server):
        names = [n for n in f.get("tools") or [] if n in tools]
        if f.get("tools") and not names and f.get("available", True):
            continue                        # its tools are not offered now (a capability off on the PC)
        used |= set(names)
        key = f"{server}:{f['id']}"
        chips = f.get("examples") or (_context_names(h, server, f["domains"]) if f.get("domains") else None) \
            or [_title(tools[n]) for n in names]
        card(f.get("card") or server, f.get("card_title"), f.get("icon"))["features"].append(
            {"key": key, "title": f.get("title") or f["id"], "chips": chips, "on": enabled(key),
             "available": f.get("available", True), "note": f.get("note") or "", "tools": names})
    rest = {}
    for n, t in tools.items():
        if n not in used:
            rest.setdefault((t.get("_meta") or {}).get("aurora/plugin") or "", []).append(n)
    for plugin, names in rest.items():
        key = f"{server}:{plugin or 'other'}"
        c = card(plugin or server, plugin)
        c["features"].append({"key": key, "title": "Other" if c["features"] else (plugin or title),
                              "chips": [_title(tools[n]) for n in names], "on": enabled(key), "available": True,
                              "note": "", "tools": names})
    return list(cards.values())


def catalog(hub):
    """Every server's cards with their state, for the HUD."""
    import brain
    h = mcphost.host()
    enabled = hub.live.enabled if hub else (lambda k: True)
    arms = hub.arms if hub else None
    camera = brain.camera_server()
    out = []
    for server in h.names():
        arm = arms.info.get(server) if arms else None
        for c in _server_cards(h, server, enabled, (arm or {}).get("name") or ("Camera" if server == camera else None)):
            if arm is not None and not arms.online(server):
                state = "off"
            elif not h.available(server):
                state = "unreachable"
            else:
                state = "connected"
                if server == camera and hub:
                    st = hub.camera_state() or {}
                    state = "privacy mode" if st.get("privacy") else "no picture" if st.get("image") is False else state
            c["state"] = state
            c["on"] = enabled(server)
            plugin = c["id"].split("/", 1)[1]
            c["guides"] = sorted({sk.title or sk.name for sk in skills.LIBRARY.all().values()
                                  if server in sk.mcp and (sk.plugin is None or sk.plugin == plugin)})
            out.append(c)
    _remember(out)
    return out


def _remember(cards):
    keys = {}
    for c in cards:
        for f in c["features"]:
            for n in f["tools"]:
                keys[f"{c['server']}{mcphost.SEP}{n}"] = f["key"]
    _map.update(at=time.time(), keys=keys)


def key_for(tool_name):
    """The feature switch of a tool ("camera__turn" -> "camera:move"), or None."""
    if time.time() - _map["at"] > MAP_TTL_S:
        h = mcphost.host()
        cards = []
        for server in h.names():
            try:
                cards += _server_cards(h, server, lambda k: True)
            except Exception as e:              # one broken server must not hide the others' switches
                log.info("features of %s: %s", server, e)
        _remember(cards)
    return _map["keys"].get(tool_name)
