"""Aurora's long-term memory: a client for Basic Memory (Obsidian-style markdown notes with
[[links]], served as MCP over streamable HTTP on the Pi's loopback, see docker-compose.yml).

The MCP client is mcphost.HttpServer (standard library only).
"""

import logging
import os
import pathlib
import re
import time

import mcphost
import paths

log = logging.getLogger("memory")

URL = os.environ.get("MEMORY_URL", "http://127.0.0.1:8095/mcp")


MemoryError_ = mcphost.MCPError


class Memory(mcphost.HttpServer):
    def __init__(self, url=URL):
        super().__init__(url)

    def tools(self):
        return (self.request("tools/list") or {}).get("tools", [])

    def call(self, name, timeout=30, **args):
        """A tool's text output (Basic Memory tools answer in text unless asked for JSON)."""
        r = self.request("tools/call", {"name": name, "arguments": {k: v for k, v in args.items() if v is not None}},
                         timeout) or {}
        text = "\n".join(c.get("text", "") for c in r.get("content", []) if c.get("type") == "text")
        if r.get("isError"):
            raise MemoryError_(text[:300] or "tool error")
        return text


MEMORY = Memory()


# The vault on disk (mounted read-only into the worker): fast listing and reading for the HUD and
# the prompt; every change still goes through Basic Memory so its index stays right.

VAULT = pathlib.Path(os.environ.get("MEMORY_DIR") or paths.MEMORY / "basic-memory")
PROJECT = "main"


def user_name():
    """The user's name from the settings: their profile note is "<name>.md", their other documents (how they
    write, their accounts, ...) are the notes in the folder "<name>/". Both are edited on the hub's memory page."""
    import config
    return (config.get("user_name") or os.environ.get("USER_NAME") or "User").strip().strip("/") or "User"


def profile_path():
    return f"{user_name()}.md"
_cache = {"at": 0.0, "notes": []}


def split_frontmatter(text):
    m = re.match(r"^---\n(.*?)\n---\n?", text, re.S)
    if not m:
        return {}, text
    meta = dict(re.findall(r"^(\w+):\s*(.+)$", m.group(1), re.M))
    return meta, text[m.end():]


def notes(max_age_s=10):
    """[{path, title, folder, modified}] newest first."""
    if time.time() - _cache["at"] < max_age_s:
        return _cache["notes"]
    out = []
    for f in VAULT.rglob("*.md") if VAULT.exists() else []:
        rel = f.relative_to(VAULT)
        if any(part.startswith(".") for part in rel.parts):
            continue
        try:
            meta, _ = split_frontmatter(f.read_text(encoding="utf-8", errors="replace")[:600])
            folder = rel.parent.as_posix() if rel.parent.as_posix() != "." else ""
            out.append({"path": rel.as_posix(), "title": meta.get("title", f.stem).strip("'\""),
                        "folder": folder, "modified": f.stat().st_mtime})
        except OSError:
            continue
    out.sort(key=lambda n: -n["modified"])
    _cache.update(at=time.time(), notes=out)
    return out


def read_file(rel):
    path = (VAULT / rel).resolve()
    if VAULT.resolve() not in path.parents or path.suffix != ".md":
        raise MemoryError_("not a note")
    return path.read_text(encoding="utf-8", errors="replace")


def index_text(limit=80):
    """Note titles for the prompt, grouped by folder."""
    groups = {}
    for n in notes()[:limit]:
        groups.setdefault(n["folder"] or "/", []).append(n["title"])
    return "; ".join(f"{folder}: {', '.join(titles)}" for folder, titles in sorted(groups.items())) or "empty"


def is_user_doc(n, name=None):
    name = name or user_name()
    return n["path"] == f"{name}.md" or n["folder"] == name or n["folder"].startswith(name + "/")


def user_docs():
    """The documents about the user (the profile note first): the assistant knows exactly these and does not go
    looking for others (2026-11-18)."""
    name = user_name()
    docs = [n for n in notes() if is_user_doc(n, name)]
    return sorted(docs, key=lambda n: (n["path"] != f"{name}.md", n["title"].lower()))


def profile(limit=1800):
    try:
        return split_frontmatter(read_file(profile_path()))[1].strip()[:limit]
    except (MemoryError_, OSError):
        return "none yet"


def user_note():
    """For the prompt: the profile, and the titles of the other documents about the user."""
    others = [n["title"] for n in user_docs() if n["path"] != profile_path()]
    text = f"What you know about the user: {profile()}"
    if others:
        text += (f"\nOther documents about the user (memory notes in the folder '{user_name()}'; read one with the "
                 f"notes tool, op=read, when the request needs it; these are all of them): {', '.join(others)}")
    return text


def tool(op, query=None, note=None, title=None, folder=None, content=None):
    """The LLM's memory tool."""
    if op == "search":
        return MEMORY.call("bm_search", project=PROJECT, query=query or "", page_size=8)
    if op == "read":
        return MEMORY.call("bm_read", project=PROJECT, identifier=note or title or "")
    if op == "write":
        return MEMORY.call("bm_write", project=PROJECT, title=title or note or "Note", directory=folder or "",
                           content=content or "")
    if op == "rewrite":
        # The whole note replaced (same title and folder): a saved task's steps rewritten after optimizing,
        # instead of analysis sections piling up at the end. bm_write refuses an existing note without this.
        return MEMORY.call("bm_write", project=PROJECT, title=title or note or "Note", directory=folder or "",
                           content=content or "", overwrite=True)
    if op == "append":
        return MEMORY.call("bm_edit", project=PROJECT, identifier=note or title or "", command="append",
                           content=content or "")
    raise MemoryError_(f"unknown op {op}")
