"""The home screen's layout per screen (docs/SCREEN.md, widgets): a grid, a background theme and the widgets on it.

Every screen (a browser with its own key, screens.py) keeps its own layout, so the TV and the phone can differ;
"default" is for screens that have none (and for the hub's own key). A widget sits on the grid at (x, y) in one of
six sizes, like a phone's home screen: xs 2x1, s 2x2, w 4x1 (a strip), m 4x2, l 4x4, xl 6x4 cells. Aurora's own widgets (clock, today,
jobs, devices, camera, chat) are drawn by the page from the live state; a "panel" widget is a plugin's or a
device's panel marked "widget" (panels.py), drawn with the blocks it lists for that size.
"""

import json
import logging
import os
import re
import threading

log = logging.getLogger("home")

GRIDS = {"4x6": (4, 6), "8x5": (8, 5), "12x6": (12, 6)}
SIZES = {"xs": (2, 1), "s": (2, 2), "w": (4, 1), "m": (4, 2), "l": (4, 4), "xl": (6, 4)}
THEMES = ("lava", "aurora", "stars", "mist", "dusk", "plain")
WIDGETS = ("clock", "today", "jobs", "devices", "camera", "chat", "panel")
MAX_ITEMS = 24


def check(layout):
    """(the layout as kept, errors). Items that do not fit the grid or overlap an earlier one are left out."""
    errors = []
    if not isinstance(layout, dict):
        return None, ["a layout is an object"]
    grid = layout.get("grid") if layout.get("grid") in GRIDS else "8x5"
    theme = layout.get("theme") if layout.get("theme") in THEMES else "lava"
    cols, rows = GRIDS[grid]
    taken, items = set(), []
    for i, it in enumerate((layout.get("items") or [])[:MAX_ITEMS]):
        if not isinstance(it, dict):
            errors.append(f"items[{i}]: an object")
            continue
        kind, size = it.get("widget"), it.get("size")
        if kind not in WIDGETS or size not in SIZES:
            errors.append(f"items[{i}]: widget one of {', '.join(WIDGETS)}, size one of {', '.join(SIZES)}")
            continue
        try:
            x, y = int(it.get("x", 0)), int(it.get("y", 0))
        except (TypeError, ValueError):
            errors.append(f"items[{i}]: x and y are cells")
            continue
        w, h = SIZES[size]
        if x < 0 or y < 0 or x + w > cols or y + h > rows:
            errors.append(f"items[{i}]: does not fit a {grid} grid at {x},{y}")
            continue
        cells = {(cx, cy) for cx in range(x, x + w) for cy in range(y, y + h)}
        if cells & taken:
            errors.append(f"items[{i}]: overlaps another widget")
            continue
        taken |= cells
        item = {"id": re.sub(r"[^\w.-]", "", str(it.get("id") or f"w{i}"))[:40] or f"w{i}", "widget": kind,
                "size": size, "x": x, "y": y}
        if kind == "panel":
            item["panel"] = str(it.get("panel") or "")[:120]
        if kind == "camera":
            item["camera"] = str(it.get("camera") or "")[:60]
        # the parts of it the user hid on this screen (its content menu): a part's id, a block "2" or a tile "0.3"
        hide = it.get("hide")
        if isinstance(hide, list):
            hide = [str(h)[:40] for h in hide if isinstance(h, (str, int)) and not isinstance(h, bool)][:24]
            if hide:
                item["hide"] = hide
        items.append(item)
    return {"grid": grid, "theme": theme, "items": items}, errors


class Layouts:
    def __init__(self, path):
        self.path = path
        self.lock = threading.Lock()
        try:
            with open(path, encoding="utf-8") as f:
                self.data = json.load(f)
        except (OSError, ValueError):
            self.data = {}

    def _save(self):
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.data, f, ensure_ascii=False)
        os.replace(tmp, self.path)

    def get(self, screen):
        """This screen's layout, else the default one, else None (the page starts from its own default)."""
        with self.lock:
            return self.data.get(screen or "default") or self.data.get("default")

    def put(self, screen, layout, everywhere=False):
        """{ok, layout, errors}. everywhere: this becomes the default and the screens' own layouts go."""
        kept, errors = check(layout)
        if kept is None:
            return {"ok": False, "errors": errors}
        with self.lock:
            if everywhere:
                self.data = {"default": kept}
            else:
                self.data[screen or "default"] = kept
            try:
                self._save()
            except OSError as e:
                return {"ok": False, "errors": [f"not saved: {e}"]}
        log.info("home layout for %s: %s, %s, %d widgets%s", "every screen" if everywhere else screen or "default",
                 kept["grid"], kept["theme"], len(kept["items"]), f"; {errors}" if errors else "")
        return {"ok": True, "layout": kept, "errors": errors}

    def forget(self, screen):
        with self.lock:
            if self.data.pop(screen, None) is not None:
                self._save()


LAYOUTS = None
