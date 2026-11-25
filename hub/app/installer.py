"""Adding plugins to the hub (Settings > Plugins > Add), the same standard as Aurora PC's
(docs/PLUGINS.md): a zip, a GitHub repository (downloaded as an archive, no git needed), an MCP server
(by address, or by a command that exists in the hub's container), or a new plugin from a template.
A plugin someone else wrote arrives switched off: it is their code running on the hub.
"""

import io
import json
import logging
import pathlib
import re
import shlex
import shutil
import tempfile
import urllib.request
import zipfile

import mcphost

log = logging.getLogger("installer")
USER_DIR = mcphost.PLUGIN_DIRS[1]
PLUGIN_ID = mcphost.PLUGIN_ID

TEMPLATE_SERVER = '''"""{name}: an Aurora hub plugin. Guide: tutorials/plugins in the Aurora repository; reference: docs/PLUGINS.md."""
from aurora_plugin import Plugin

p = Plugin()


@p.tool("Say hello to someone. Replace this with what your plugin does.",
        {{"name": {{"type": "string", "description": "who to greet"}}}}, required=["name"])
def hello(name):
    return {{"say": f"Hello {{name}}!"}}


p.run()
'''


class InstallError(Exception):
    pass


class Exists(InstallError):
    pass


def _manifest_in(folder):
    for cand in [folder, *[d for d in folder.iterdir() if d.is_dir()]]:
        if (cand / "plugin.json").exists():
            return cand
    raise InstallError("plugin.json not found")


def _place(src, replace=False):
    root = _manifest_in(src)
    try:
        m = json.loads((root / "plugin.json").read_text(encoding="utf-8"))
    except ValueError as e:
        raise InstallError(f"plugin.json could not be read: {e}")
    pid = str(m.get("id") or "")
    if not PLUGIN_ID.match(pid):
        raise InstallError("A plugin id may only have lower-case letters and digits")
    srv = m.get("server") or {}
    if not (srv.get("command") or srv.get("url")):
        raise InstallError("plugin.json has no server.command or server.url")
    if "hub" not in mcphost.runs_on(m):
        raise InstallError(f"{m.get('name') or m.get('id')} is a plugin for Aurora PC, not the hub: add it on the PC "
                           "(Plugins > Add plugin)")
    builtin = mcphost.PLUGIN_DIRS[0] / pid
    if builtin.exists():
        raise InstallError(f"'{pid}' is the id of a built-in plugin")
    dest = USER_DIR / pid
    if dest.exists():
        if not replace:
            raise Exists(pid)
        shutil.rmtree(dest)
    USER_DIR.mkdir(parents=True, exist_ok=True)
    shutil.move(str(root), str(dest))
    state = mcphost.plugin_state()
    state.setdefault(pid, {})["enabled"] = False
    mcphost.save_plugin_state(state)
    log.info("plugin %s installed into %s", pid, dest)
    return pid


def from_zip(data, replace=False):
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="aurora-plugin-"))
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for n in z.namelist():
                if n.startswith(("/", "\\")) or ".." in pathlib.PurePosixPath(n).parts:
                    raise InstallError("invalid path in the zip")
            z.extractall(tmp)
        return _place(tmp, replace)
    except zipfile.BadZipFile:
        raise InstallError("Not a valid zip")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def from_github(url, replace=False):
    """A repository (https://github.com/user/repo) or one folder of it, as GitHub shows it
    (https://github.com/user/repo/tree/main/store/hub/mail): several plugins can live in one repository."""
    url = (url or "").strip()
    m = re.match(r"^https://github\.com/([\w.-]+)/([\w.-]+?)(?:\.git)?/?$", url)
    sub = None
    if not m:
        m = re.match(r"^https://github\.com/([\w.-]+)/([\w.-]+)/tree/([\w.-]+)/([\w./-]+?)/?$", url)
        if not m or ".." in m.group(4).split("/"):
            raise InstallError("A GitHub address is expected: https://github.com/user/repo or a folder of it (…/tree/main/folder)")
        sub = m.group(4)
    ref = m.group(3) if sub else "HEAD"
    archive = f"https://codeload.github.com/{m.group(1)}/{m.group(2)}/zip/{ref}"
    try:
        with urllib.request.urlopen(archive, timeout=60) as r:
            data = r.read(50_000_000)
    except OSError as e:
        raise InstallError(f"Could not download: {e}")
    if sub is None:
        return from_zip(data, replace)
    # only that folder: the archive holds <repo>-<ref>/<path>/...
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="aurora-plugin-"))
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            names = z.namelist()
            top = names[0].split("/", 1)[0] if names else ""
            want = f"{top}/{sub.strip('/')}/"
            picked = [n for n in names if n.startswith(want) and not n.endswith("/")]
            if not picked:
                raise InstallError(f"'{sub}' was not found in the repository")
            for n in picked:
                rel = pathlib.PurePosixPath(n[len(want):])
                if ".." in rel.parts:
                    raise InstallError("invalid path in the archive")
                dest = tmp / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(z.read(n))
        return _place(tmp, replace)
    except zipfile.BadZipFile:
        raise InstallError("Not a valid archive")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def mcp_server(b):
    """An existing MCP server: by its address (streamable HTTP) or by a command line."""
    pid = str(b.get("id") or "")
    url, command = str(b.get("url") or "").strip(), str(b.get("command") or "").strip()
    if url:
        if not re.match(r"^https?://", url):
            raise InstallError("The address must start with http:// or https://")
        server = {"url": url}
        if b.get("token"):
            server["headers"] = {"Authorization": "Bearer {token}"}
        settings = {"type": "object", "properties": {"token": {"type": "string", "title": "Key", "default": ""}}} \
            if b.get("token") else {"type": "object", "properties": {}}
    elif command:
        cmd = shlex.split(command)
        server = {"command": cmd[0], "args": cmd[1:]}
        settings = {"type": "object", "properties": {}}
    else:
        raise InstallError("An address or a command is needed")
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="aurora-plugin-"))
    m = {"id": pid, "name": b.get("name") or pid, "version": "1.0.0", "summary": b.get("summary") or "",
         "description": b.get("summary") or "", "category": b.get("category") or "", "server": server,
         "expose": b.get("expose") or "skill", "settings": settings}
    (tmp / "plugin.json").write_text(json.dumps(m, indent=2, ensure_ascii=False), encoding="utf-8")
    pid = _place(tmp)
    if b.get("token"):
        state = mcphost.plugin_state()
        state[pid]["settings"] = {"token": str(b["token"])}
        mcphost.save_plugin_state(state)
    return pid


def new(b):
    pid, name = str(b.get("id") or ""), str(b.get("name") or b.get("id") or "")
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="aurora-plugin-"))
    m = {"id": pid, "name": name, "version": "0.1.0", "summary": b.get("summary") or "", "description": b.get("summary") or "",
         "server": {"command": "python", "args": ["server.py"]}, "expose": "always",
         "settings": {"type": "object", "properties": {}}}
    (tmp / "plugin.json").write_text(json.dumps(m, indent=2, ensure_ascii=False), encoding="utf-8")
    (tmp / "server.py").write_text(TEMPLATE_SERVER.format(name=name), encoding="utf-8")
    return _place(tmp)


def remove(pid):
    folder = USER_DIR / pid
    if not folder.is_dir():
        raise InstallError("A built-in plugin cannot be removed, only switched off")
    state = mcphost.plugin_state()
    state.pop(pid, None)
    mcphost.save_plugin_state(state)
    mcphost.host().reload_plugins()
    shutil.rmtree(folder, ignore_errors=True)
    gone = mcphost.forget_plugin_secrets(pid)
    import panels
    if panels.BOARD:
        panels.BOARD.forget(f"plugin:{pid}")
    log.info("plugin %s removed%s", pid, f" with {len(gone)} secret(s)" if gone else "")
