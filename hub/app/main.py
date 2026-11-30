"""Aurora hub: the brain and everything around it, with no device of its own.

Starts the settings first (config.py puts them into the environment the other modules read), then
the hub (conversation, satellites, announcements), schedules, presence, the registry of
arms, the MCP servers and the web interface.
"""

import logging
import os
import sys
import threading

if os.name == "nt" and os.environ.get("AURORA_MODE") == "service" and not os.environ.get("AURORA_CHILD"):
    # The Windows service: the hub runs under a small keeper that starts it again (supervise.py says why)
    import supervise
    sys.exit(supervise.run())

import config  # noqa: E402

config.load()

import arms  # noqa: E402  (after the settings are in the environment)
import brain  # noqa: E402
import hub  # noqa: E402
import mcphost  # noqa: E402
import presence  # noqa: E402
import schedule  # noqa: E402
import vault  # noqa: E402
from ha import HomeAssistant  # noqa: E402
from web import serve  # noqa: E402
import paths  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("main")


def _log_file():
    """The hub's own log in state/logs/hub.log (1 MB x 4), whatever runs it (service, systemd, Docker, a terminal):
    Settings > Problems > Download diagnostics reads it."""
    from logging.handlers import RotatingFileHandler
    try:
        d = paths.STATE / "logs"
        d.mkdir(parents=True, exist_ok=True)
        h = RotatingFileHandler(d / "hub.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    except OSError as e:
        log.warning("no log file: %s", e)
        return
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logging.getLogger().addHandler(h)


_log_file()
# a model download (faster-whisper from Hugging Face) logs every file request at INFO: dozens of lines per start
for _noisy in ("httpx", "httpx2", "huggingface_hub"):
    logging.getLogger(_noisy).setLevel(logging.WARNING)


class _Redact(logging.Filter):
    """Every log line goes through the vault's masking first: logs carry what was heard and said, and a
    password spoken or typed must not end up in `docker compose logs`. Only known secrets and secret-shaped
    values are masked (keep=True: nothing is added to the vault from here)."""

    _busy = threading.local()

    def filter(self, record):
        if getattr(self._busy, "on", False):  # the vault's own log lines while masking
            return True
        self._busy.on = True
        try:
            msg = record.getMessage()
            masked = vault.redact(msg, keep=True)[0]
            if masked != msg:
                record.msg, record.args = masked, None
        except Exception:                      # logging must never fail because of masking
            pass
        finally:
            self._busy.on = False
        return True


for _h in logging.getLogger().handlers:
    _h.addFilter(_Redact())

STATE_DIR = str(paths.STATE)
HTTP_PORT = int(os.environ.get("HTTP_PORT", "8090"))


def _port():
    """The port the hub's web answers on: with a certificate one port for HTTPS and plain HTTP (web.Server), the
    plain HTTP port only when HTTP_PORT is set; without one, plain HTTP on HTTP_PORT."""
    import web
    if web.TLS_DIR.joinpath("server.crt").exists() and not os.environ.get("HTTP_PORT"):
        return web.HTTPS_PORT
    return HTTP_PORT


def hub_url():
    """The address arms use to reach the hub (plain HTTP: they need not trust the home CA)."""
    url = (os.environ.get("HUB_URL") or "").rstrip("/")
    port = _port()
    if url:
        if port != HTTP_PORT and url.endswith(f":{HTTP_PORT}"):
            # an older .env (HUB_URL=http://<hub>:8090): that port is closed now
            log.warning("HUB_URL %s: port %d is not served any more, using %d", url, HTTP_PORT, port)
            url = url[: -len(str(HTTP_PORT))] + str(port)
        return url
    try:
        return f"http://{arms.local_ip()}:{port}"
    except OSError:
        return f"http://127.0.0.1:{port}"


def main():
    import firstrun
    import problems
    import services
    try:
        import aurora_stt
        aurora_stt.REPORT = problems.report     # speech recognition's problems get their codes (AUR-2xx)
    except ImportError:
        pass
    try:
        firstrun.vault_key()                # a new install's vault key (Docker: generate_config.sh made it already)
    except OSError as e:                    # Docker mounts tls/ read-only
        log.warning("vault key: %s", e)
    services.start()                        # without Docker: memory and voice as child processes
    state = lambda name: os.path.join(STATE_DIR, name)  # noqa: E731
    # The camera worker's hub kept its PCs in pcs.json: the arms registry starts from it once.
    if not os.path.exists(state("arms.json")) and os.path.exists(state("pcs.json")):
        os.replace(state("pcs.json"), state("arms.json"))
        log.info("pcs.json became arms.json")
    h = hub.HUB = hub.Hub(lambda: brain.BRAIN, history_file=state("hub_history.json"),
                          settings_file=state("hub_settings.json"), journal_file=state("hub_journal.jsonl"))
    hub.HUB_TOKEN = config.get("hub_token")
    import screens
    screens.start(STATE_DIR)                # browsers added with a code (Devices > Screens), each its own key
    threading.Thread(target=h._nightly, args=(state("memory_consolidated.json"),), name="memory-nightly",
                     daemon=True).start()
    h.scheduler = schedule.Scheduler(h, state("schedules.json"))
    threading.Thread(target=h.scheduler.loop, name="schedules", daemon=True).start()
    h.presence = presence.Presence(h, HomeAssistant(), state("presence.json"))
    h.load_phone_held(state("phone_held.json"))
    try:
        import webpush
        h.push = webpush.Push(state("webpush.json"))
    except Exception as e:                  # no cryptography: notifications stay with Home Assistant
        logging.getLogger("main").warning("web push off: %s", e)
    threading.Thread(target=h.presence.loop, name="presence", daemon=True).start()
    h.arms = arms.Registry(h, state("arms.json"), hub.HUB_TOKEN, hub_url())
    threading.Thread(target=mcphost.host().start, name="mcp", daemon=True).start()
    # ADP devices (docs/adp-v1.md): paired with a code, over mutual TLS, next to the old arms for now.
    import adpbridge
    import socket
    adpbridge.start(h, STATE_DIR, config.get("assistant_name", "Aurora"),
                    (arms.local_ip(), socket.gethostname(), "aurora.local"))
    # Speech recognition in the hub (aurora_stt); the camera on this machine asks through the loopback relay.
    import speech
    if config.get("use_stt") is not False:
        speech.start_engine(h.live.settings.get("stt_device") or "auto", h.live.settings.get("stt_model") or "auto",
                            cache=state("models"), engine=h.live.settings.get("stt_engine") or "auto")
    import speechlog
    speechlog.init(state("speech"))
    # The loopback relay's only caller is the camera on this machine.
    speech.relay(lambda pcm: h.transcribe(pcm, h.arms.primary("camera") or "local"))
    log.info("%s is up at %s (setup %s)", config.get("assistant_name", "Aurora"), hub_url(),
             "done" if config.get("setup_done") else "not done: open /setup")
    serve(HTTP_PORT)


if __name__ == "__main__":
    main()
