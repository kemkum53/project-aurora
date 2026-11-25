"""Skills: what Aurora knows about doing something, one markdown file each.

    skills/<name>/SKILL.md          shipped with Aurora, for any home
    /state/skills/<name>/SKILL.md   this home's own (same name replaces a shipped one)

The file starts with a small header:

    ---
    name: web-search
    description: one line the model reads every request to decide when it needs this skill
    mcp: web                        MCP servers whose tools the skill uses (comma separated)
    ---
    How to do it, read only when the skill is loaded.

A PC's plugins ship skills too (aurora://skills of the PC's MCP server, see pc/PLUGINS.md):
LIBRARY.remote returns them, bound to that PC and plugin.

Only names and descriptions go into every prompt. Loading a skill gives the model its text and
the tools of its servers, for this request and the next few minutes of the conversation.
"""

import os
import pathlib
import re
import threading
import time
import paths

HERE = pathlib.Path(__file__).resolve().parent
DIRS = [HERE / "skills", pathlib.Path(os.environ.get("SKILLS_DIR") or paths.STATE / "skills")]
ACTIVE_S = 600          # a loaded skill stays loaded this long after its last use
RELOAD_S = 30


class Skill:
    def __init__(self, name, description, mcp, body, path):
        self.name, self.description, self.mcp, self.body, self.path = name, description, mcp, body, path
        self.plugin = None      # a PC plugin's skill: its tools are shown while it is loaded
        self.title = ""         # for people (frontmatter "title"), in the user's language


def parse(text, path=None):
    m = re.match(r"^---\s*\n(.*?)\n---\s*\n?(.*)$", text, re.S)
    if not m:
        return None
    meta = {}
    for line in m.group(1).splitlines():
        key, sep, value = line.partition(":")
        if sep:
            meta[key.strip().lower()] = value.strip()
    name = meta.get("name") or (path.parent.name if path else "")
    if not name:
        return None
    mcp = [s.strip() for s in re.split(r"[,\s]+", meta.get("mcp", "").strip("[]")) if s.strip()]
    sk = Skill(name, meta.get("description", ""), mcp, m.group(2).strip(), path)
    sk.title = meta.get("title", "")
    return sk


class Library:
    def __init__(self, dirs=DIRS):
        self.dirs = dirs
        self.skills = {}
        self.loaded_at = 0.0
        self.active = {}                    # name -> last used
        self.remote = None                  # () -> [Skill] from the PCs
        self.lock = threading.Lock()

    def all(self):
        if time.time() - self.loaded_at > RELOAD_S:
            found = {}
            for d in self.dirs:
                for f in sorted(pathlib.Path(d).glob("*/SKILL.md")) if pathlib.Path(d).is_dir() else []:
                    try:
                        s = parse(f.read_text(encoding="utf-8"), f)
                    except OSError:
                        s = None
                    if s:
                        found[s.name] = s
            self.skills, self.loaded_at = found, time.time()
        if not self.remote:
            return self.skills
        merged = dict(self.skills)
        try:
            remote = self.remote()
        except Exception:           # a PC that is off must not break the catalog
            remote = []
        for sk in remote:
            if sk.name in merged:
                sk.name = f"{sk.mcp[0]}-{sk.name}"
            merged[sk.name] = sk
        return merged

    def usable(self, available):
        """Skills whose servers are all connected; available(server) -> bool."""
        return [s for s in self.all().values() if all(available(m) for m in s.mcp)]

    def catalog(self, available):
        return "; ".join(f"{s.name}: {s.description}" for s in self.usable(available)) or "none"

    def load(self, name):
        s = self.all().get((name or "").strip())
        if s:
            with self.lock:
                self.active[s.name] = time.time()
        return s

    def touch(self, server):
        """A tool of this server was used: its skills stay loaded."""
        with self.lock:
            for s in self.all().values():
                if server in s.mcp and s.name in self.active:
                    self.active[s.name] = time.time()

    def loaded(self):
        now = time.time()
        with self.lock:
            every = self.all()
            self.active = {n: t for n, t in self.active.items() if now - t < ACTIVE_S and n in every}
            return [every[n] for n in self.active]


LIBRARY = Library()
