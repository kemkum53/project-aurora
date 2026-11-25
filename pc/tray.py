"""Aurora PC in the notification area (docs/adp-v1-level2.md §6): its state at a glance and the few switches a
person wants without opening the page.

    Status           connected / connecting / pairing (with the code) / not paired / offline
    Open Aurora PC   the local page (also a double click on the icon)
    Microphone       this PC's microphone capability
    Pause for 1 hour no listening and no speaking here for an hour (Aurora still uses the PC's tools)
    Quit             stops the app and its plugins, after a yes

The icon is Aurora's logo with a dot for the state: green connected, amber connecting or
pairing, grey not paired or offline.
"""

import logging
import os
import threading
import time
import webbrowser

log = logging.getLogger("tray")
PAUSE_S = 3600
DOT = {"connected": (52, 211, 153), "connecting": (251, 191, 36), "pairing": (251, 191, 36)}
GREY = (120, 130, 140)


def _logo():
    """Aurora's logo: the installed page's (app/web) or, in the repository, web/public's."""
    import pathlib
    here = pathlib.Path(__file__).resolve().parent
    return next((p for p in (here / "web" / "logo.png", here.parent / "web" / "public" / "logo.png") if p.exists()), None)


def _image(state):
    from PIL import Image, ImageDraw
    s = 64
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    logo = _logo()
    if logo:
        img.alpha_composite(Image.open(logo).convert("RGBA").resize((s, s), Image.LANCZOS))
    else:                                   # no logo file: a plain ring
        d.ellipse([4, 4, s - 5, s - 5], outline=(181, 124, 255, 255), width=6)
    dot = DOT.get(state, GREY)
    d.ellipse([s - 24, s - 24, s - 2, s - 2], fill=dot + (255,), outline=(13, 7, 22, 255), width=3)
    return img


class Tray:
    def __init__(self, agent):
        self.a = agent
        self.icon = None
        self.state = None
        self.paused_until = 0.0

    # what the menu shows -----------------------------------------------------------------------

    def status(self):
        st = self.a.ADP.dev.status() if self.a.ADP is not None else {"state": "connecting"}
        hub = st.get("hub") or "Aurora"
        text = {"connected": f"Connected to {hub}", "connecting": f"Connecting to {hub}",
                "offline": f"Cannot reach {hub}",
                "pairing": f"Pairing code: {st.get('code') or '…'}",
                "unpaired": "Not connected to Aurora"}.get(st["state"], st["state"])
        if self.paused():
            text += f" · paused for {max(1, int((self.paused_until - time.time()) / 60))} min"
        return st["state"], text

    def paused(self):
        return time.time() < self.paused_until

    # actions -----------------------------------------------------------------------------------

    def open_page(self, *_):
        webbrowser.open(f"http://127.0.0.1:{self.a.CFG['port']}/")

    def toggle_mic(self, *_):
        self.a.set_capability({"id": "mic", "on": not self.a.can("mic")})
        self.refresh()

    def toggle_pause(self, *_):
        self.paused_until = 0.0 if self.paused() else time.time() + PAUSE_S
        log.info("paused for an hour" if self.paused() else "pause ended")
        self.refresh()

    def quit(self, *_):
        import system
        yes = system.ask_yes_no("Aurora PC", "Quit Aurora PC? Running desktop tasks stop too; Aurora cannot reach this PC.")
        if yes is False:                                  # None: no dialog on this desktop, the menu choice stands
            return
        log.info("quit from the tray")
        for p in list(self.a.PLUGINS.procs.values()):
            try:
                p.stop()
            except Exception:       # noqa: BLE001
                pass
        if self.icon is not None:
            self.icon.stop()
        os._exit(0)

    # running -----------------------------------------------------------------------------------

    def refresh(self):
        if self.icon is None:
            return
        state, text = self.status()
        if state != self.state:
            self.state = state
            self.icon.icon = _image(state)
        self.icon.title = f"Aurora PC · {text}"[:120]
        self.icon.update_menu()

    def _watch(self):
        was_paused = False
        while True:
            time.sleep(2)
            if was_paused and not self.paused():
                log.info("pause ended")
            was_paused = self.paused()
            try:
                self.refresh()
            except Exception as e:      # noqa: BLE001
                log.debug("tray refresh: %s", e)

    def run(self):
        """Blocks (the main thread): the icon's message loop."""
        import pystray
        item, menu = pystray.MenuItem, pystray.Menu
        self.icon = pystray.Icon("aurora-pc", _image("connecting"), "Aurora PC", menu=menu(
            item(lambda _: self.status()[1], None, enabled=False),
            menu.SEPARATOR,
            item("Open Aurora PC", self.open_page, default=True),
            item("Microphone", self.toggle_mic, checked=lambda _: self.a.can("mic")),
            item("Pause for 1 hour", self.toggle_pause, checked=lambda _: self.paused()),
            menu.SEPARATOR,
            item("Quit", self.quit)))
        threading.Thread(target=self._watch, name="tray-watch", daemon=True).start()
        self.icon.run(setup=lambda icon: (setattr(icon, "visible", True), self.refresh()))


def available():
    try:
        import pystray  # noqa: F401
        return True
    except Exception:       # noqa: BLE001 - not installed, or no desktop
        return False
